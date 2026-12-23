"""Safe YAML construction with bounded includes and local mapping overlays.

Use ``load_yaml_file`` or ``YamlConfigLoader`` for ordinary application code.
``load_yaml_dispatch`` accepts a text stream and enables the package's include
tags when its header selects ``%LOADER YamlCompose``. The constructors retain PyYAML source
marks so include and mapping errors identify the relevant YAML location.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Generic, NamedTuple, TextIO, cast, overload

import yaml
from yaml import MappingNode, Node, SafeLoader, ScalarNode, SequenceNode
from yaml.constructor import ConstructorError
from yaml.resolver import BaseResolver

from ._bundle_tree import BundleTree
from ._compat import TypeVar
from ._glob import expand_include_glob
from ._include_errors import IncludeRouteFrame, attach_include_route, get_include_route, include_error
from ._include_specs import IncludeSpec, parse_include_spec, parse_many_include_spec
from ._jsonpath import DEFAULT_JSONPATH_LIMITS, JsonPathLimitError, JsonPathLimits, select_jsonpath
from ._overlays import (
    DELETE,
    ReplaceMarker,
    SpreadMarker,
    YamlDict,
    YamlIncludeError,
    YamlType,
    assert_no_markers,
    merge_mappings,
)
from ._search import DEFAULT_INCLUDE_SEARCH, IncludeSearch, validate_include_search
from ._selectors import select_json_pointer
from ._streams import read_bounded
from ._unset import UNSET, UnsetType
from ._yaml_loader import configured_include_loader, ordinary_loader, validate_yaml_loader
from .formats import (
    FormatAdapter,
    FormatDependencyError,
    FormatInput,
    FormatParseError,
    FormatRegistry,
    RecordFormatAdapter,
    UnknownFormatError,
)
from .limits import DEFAULT_INCLUDE_LIMITS, IncludeLimits, resolve_include_limits
from .resolver import (
    FileRoot,
    FileSource,
    FileSystemIncludeResolver,
    IncludeRequest,
    IncludeResolver,
    IncludeRoot,
    IncludeSource,
    MemoryRoot,
    MemorySource,
    ResolvedInclude,
    validate_include_name,
)
from .tags import (
    COMPOSE_LOADER_TAG,
    DEEP_MERGE_KEY,
    DEEP_MERGE_TAG,
    DELETE_TAG,
    INCLUDE_RAW_TAG,
    INCLUDE_TABLE_TAG,
    INCLUDE_TAG,
    INCLUDE_TEXT_TAG,
    LOADER_DIRECTIVE,
    MERGE_KEY,
    MERGE_TAG,
    REPLACE_TAG,
    SPREAD_TAG,
)

__all__ = (
    "DEFAULT_INCLUDE_LIMITS",
    "DEFAULT_JSONPATH_LIMITS",
    "IncludeLimits",
    "IncludeLoader",
    "IncludeRouteFrame",
    "JsonPathLimitError",
    "JsonPathLimits",
    "YamlConfigLoader",
    "YamlDirective",
    "YamlIncludeError",
    "get_include_route",
    "get_yaml_directives",
    "load_yaml_all",
    "load_yaml_compose",
    "load_yaml_dispatch",
    "load_yaml_file",
    "load_yaml_file_all",
)

_directive_regex = re.compile(r"^%(?P<directive>[^ \t]+)(?:[ \t]+(?P<value>.*))?$")
_LoaderValue_co = TypeVar("_LoaderValue_co", covariant=True, bound=object, default=YamlType)


@dataclass(frozen=True, slots=True)
class YamlDirective:
    """One header directive with its name and unparsed value text."""

    directive: str
    value: str


class _HeaderDirectives(NamedTuple):
    directives: list[YamlDirective]
    line_numbers: list[int]


class _StrippedLoaderDirective(NamedTuple):
    text: str
    loader_tag: str | None


class _StreamIdentity(NamedTuple):
    path: Path | None
    display_name: str


@dataclass(slots=True)
class _IncludeBudget(IncludeLimits):
    """Per-load counters shared only by the documents and nested reads of one load."""

    glob_steps: int = 0
    include_files: int = 0
    include_bytes: int = 0
    current_depth: int = 0
    capture: BundleTree | None = None

    @classmethod
    def start(cls, limits: IncludeLimits, depth: int, capture: BundleTree | None = None) -> _IncludeBudget:
        """Snapshot the public settings before counting reads."""
        return cls(
            max_include_depth=limits.max_include_depth,
            max_include_files=limits.max_include_files,
            max_file_bytes=limits.max_file_bytes,
            max_total_include_bytes=limits.max_total_include_bytes,
            max_glob_steps=limits.max_glob_steps,
            current_depth=max(0, depth),
            capture=capture,
        )


class _NamedStringIO(StringIO):
    def __init__(self, text: str, name: str) -> None:
        super().__init__(text)
        self.name = name


def _read_text_input(stream: TextIO) -> object:
    """Keep the runtime result opaque until its text type has been checked."""
    return stream.read()


def _stream_identity(stream: TextIO) -> _StreamIdentity:
    """Read a stream name once as a normalized file path or a display label."""
    name = getattr(stream, "name", None)
    if not isinstance(name, (str, os.PathLike)):
        return _StreamIdentity(None, "<yaml stream>")
    value = cast(str | bytes, os.fspath(name))
    if not isinstance(value, str) or (value and value.startswith("<") and value.endswith(">")):
        return _StreamIdentity(None, "<yaml stream>")
    path = Path(value).resolve(strict=True)
    return _StreamIdentity(path, str(path))


def _source_ref(
    source_path: Path | None,
    source: IncludeSource | None,
) -> IncludeSource | None:
    if source is not None and source_path is not None:
        raise ValueError("pass either source or source_path, not both")
    if source is not None:
        return _canonical_source(source)
    return FileSource(source_path) if source_path is not None else None


def _header_directives(text: str) -> _HeaderDirectives:
    directives: list[YamlDirective] = []
    directive_lines: list[int] = []
    in_header = True
    document_started = False
    for index, line in enumerate(text.splitlines(keepends=True)):
        content = line.rstrip("\r\n")
        if not in_header:
            break
        if not content.strip() or content.lstrip().startswith("#"):
            continue
        if re.fullmatch(r"---(?:[ \t].*)?", content.strip()):
            document_started = True
            break
        match = _directive_regex.match(content)
        if match is not None:
            directives.append(
                YamlDirective(
                    directive=match.group("directive"),
                    value=match.group("value") or "",
                )
            )
            if match.group("directive") == LOADER_DIRECTIVE:
                directive_lines.append(index)
            continue
        in_header = False
    if directive_lines and not document_started:
        raise YamlIncludeError(f"%{LOADER_DIRECTIVE} directives must be followed by a YAML document marker (---)")
    if len(directive_lines) > 1:
        raise YamlIncludeError(f"only one %{LOADER_DIRECTIVE} directive is allowed")
    return _HeaderDirectives(directives, directive_lines)


def _strip_loader_directive(text: str) -> _StrippedLoaderDirective:
    directives, directive_lines = _header_directives(text)
    loader_tags = [item.value for item in directives if item.directive == LOADER_DIRECTIVE]
    if not loader_tags:
        return _StrippedLoaderDirective(text, None)
    if loader_tags[0] != COMPOSE_LOADER_TAG:
        raise YamlIncludeError(
            f"unsupported %{LOADER_DIRECTIVE} value {loader_tags[0]!r}; expected {COMPOSE_LOADER_TAG!r}"
        )

    lines = text.splitlines(keepends=True)
    line_index = directive_lines[0]
    original = lines[line_index]
    if original.endswith("\r\n"):
        lines[line_index] = "\r\n"
    elif original.endswith("\n"):
        lines[line_index] = "\n"
    elif original.endswith("\r"):
        lines[line_index] = "\r"
    else:
        lines[line_index] = ""
    return _StrippedLoaderDirective("".join(lines), loader_tags[0])


def get_yaml_directives(path_or_file: str | os.PathLike[str] | TextIO) -> list[YamlDirective]:
    """Read directives preceding the first YAML document marker.

    ``path_or_file`` may be a filesystem path, a path-like object, or an open
    text stream. Seekable
    streams are restored to their starting position. A non-seekable stream is
    consumed. Duplicate or unterminated ``%LOADER`` directives raise
    ``YamlIncludeError``.
    """
    if isinstance(path_or_file, (str, os.PathLike)):
        with Path(path_or_file).open("r", encoding="utf-8") as stream:
            text = stream.read()
    else:
        stream = path_or_file
        try:
            initial_pos = stream.tell()
        except (AttributeError, OSError):
            initial_pos = None
        text = stream.read()
        if initial_pos is not None:
            stream.seek(initial_pos)
    directives, _ = _header_directives(text)
    return directives


def _normalize_roots(
    paths: Iterable[Path | IncludeRoot],
) -> tuple[IncludeRoot, ...]:
    normalized: list[IncludeRoot] = []
    for value in paths:
        if isinstance(value, MemoryRoot):
            root: IncludeRoot = value
        elif isinstance(value, FileRoot):
            path = value.path.resolve(strict=True)
            if not path.is_dir():
                raise ValueError(f"include root is not a directory: {path}")
            root = FileRoot(path)
        else:
            path = value.resolve(strict=True)
            if not path.is_dir():
                raise ValueError(f"include root is not a directory: {path}")
            root = FileRoot(path)
        if root not in normalized:
            normalized.append(root)
    return tuple(normalized)


def _source_is_within_roots(source: IncludeSource, roots: Iterable[IncludeRoot]) -> bool:
    if isinstance(source, FileSource):
        return source.path.is_file() and any(
            isinstance(root, FileRoot) and source.path.is_relative_to(root.path) for root in roots
        )
    return any(isinstance(root, MemoryRoot) and source.root == root for root in roots)


def _include_source_label(source: IncludeSource) -> str:
    if isinstance(source, FileSource):
        return str(source.path)
    return f"memory:{source.root.namespace}/{source.path.as_posix()}"


def _construct_object(loader: SafeLoader, node: Node, *, deep: bool = True) -> object:
    """Confine PyYAML's dynamically typed constructor to one boundary."""
    construct = cast(
        Callable[[Node, bool], object],
        loader.construct_object,  # pyright: ignore[reportUnknownMemberType]
    )
    return construct(node, deep)


class IncludeLoader(SafeLoader):
    """Construct bounded includes, shallow or deep mapping merges, and list spreads.

    Supply normalized roots and source identities. Pass ``budget=IncludeLimits(...)``
    or omit it for the active defaults. Nested files share the same counters.
    Most applications can use ``load_yaml_dispatch`` or ``YamlConfigLoader`` directly.
    ``yaml_loader`` selects a PyYAML loader class
    whose custom constructors and resolvers are also used for nested files.
    """

    current_file: Path | None
    search_paths: tuple[IncludeRoot, ...]
    allowed_roots: tuple[IncludeRoot, ...]
    load_stack: tuple[IncludeSource, ...]
    include_route: tuple[IncludeRouteFrame, ...]
    include_resolver: IncludeResolver
    source: IncludeSource | None
    yaml_loader: type[object]
    jsonpath_limits: JsonPathLimits
    format_registry: FormatRegistry
    allow_absolute_includes: bool
    recursive_dispatch: bool

    def __init__(
        self,
        stream: TextIO,
        *,
        current_file: Path | None,
        search_paths: Iterable[IncludeRoot],
        allowed_roots: Iterable[IncludeRoot],
        recursive_dispatch: bool,
        load_stack: Iterable[IncludeSource],
        budget: IncludeLimits | UnsetType = UNSET,
        include_resolver: IncludeResolver | None = None,
        source: IncludeSource | None = None,
        yaml_loader: type[object] = SafeLoader,
        format_registry: FormatRegistry | None = None,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        include_route: tuple[IncludeRouteFrame, ...] = (),
    ) -> None:
        """Initialize one parse with its source, resolver, YAML loader, and budget."""
        super().__init__(stream)
        self.current_file = current_file
        self.search_paths = tuple(search_paths)
        self.allowed_roots = tuple(allowed_roots)
        self.recursive_dispatch = recursive_dispatch
        self.load_stack = tuple(load_stack)
        self.yaml_loader = yaml_loader
        # IncludeLimits is the shared source-read/traversal budget. JSONPath
        # additionally bounds each query over the completed value and its output.
        if type(jsonpath_limits) is not JsonPathLimits:
            raise TypeError("jsonpath_limits must be a JsonPathLimits profile")
        self.jsonpath_limits = jsonpath_limits
        self.format_registry = (format_registry if format_registry is not None else FormatRegistry()).snapshot()
        self.include_search: IncludeSearch = validate_include_search(include_search)
        self.allow_absolute_includes = bool(allow_absolute_includes)
        self.include_route = include_route
        self._include_routes_by_node: dict[Node, tuple[IncludeRouteFrame, ...]] = {}
        self.include_resolver = include_resolver or FileSystemIncludeResolver()
        self.source = source or (FileSource(current_file) if current_file is not None else None)

        if isinstance(budget, _IncludeBudget):
            self._budget = budget
        else:
            limits = resolve_include_limits(UNSET, UNSET, UNSET, UNSET, include_limits=budget)
            depth = len(self.load_stack) - int(self.source in self.load_stack)
            self._budget = _IncludeBudget.start(limits, depth)

    @property
    def budget(self) -> IncludeLimits:
        """Return a snapshot of the active limits without sharing the counters."""
        return resolve_include_limits(UNSET, UNSET, UNSET, UNSET, include_limits=self._budget)

    def construct_document(self, node: Node) -> object:
        """Retain document syntax for a portable copy only when requested."""
        if self._budget.capture is not None and self.current_file is not None:
            self._budget.capture.document(self.current_file, node)
        construct = cast(Callable[[Node], object], super().construct_document)  # pyright: ignore[reportUnknownMemberType]
        return construct(node)

    @staticmethod
    def _construct_include(loader: IncludeLoader, node: Node) -> object:
        if isinstance(node, MappingNode) and any(
            isinstance(key, ScalarNode) and key.value == "sources" for key, _ in node.value
        ):
            return loader._include_many(node)
        return loader._include(node)

    def _include_many(self, node: MappingNode) -> list[object]:
        """Return one completed selected value per source in deterministic order."""
        frame = self._route_frame(node, tag=INCLUDE_TAG)
        route = (*self.include_route, frame)
        try:
            spec = parse_many_include_spec(node)
            # Validate all names and resolver capabilities before any source is opened.
            for source in spec.sources:
                frame = self._route_frame(source.node, tag=INCLUDE_TAG)
                route = (*self.include_route, frame)
                validate_include_name(source.path, allow_absolute=self.allow_absolute_includes)
                if source.glob and type(self.include_resolver) is not FileSystemIncludeResolver:
                    raise ValueError("include globs require the standard filesystem resolver; no fallback is performed")

            def step() -> None:
                self._budget.glob_steps += 1
                maximum = self._budget.max_glob_steps
                if maximum is not None and self._budget.glob_steps > maximum:
                    raise ValueError(
                        "maximum glob traversal steps exceeded; "
                        f"max_glob_steps={maximum}, observed={self._budget.glob_steps}, "
                        "cumulative across all globs in this top-level load; "
                        "raise include_limits.max_glob_steps for trusted inputs"
                    )

            results: list[object] = []
            for source in spec.sources:
                frame = self._route_frame(source.node, tag=INCLUDE_TAG)
                route = (*self.include_route, frame)
                resolved_sources: tuple[ResolvedInclude | None, ...]
                if source.glob:
                    remaining = (
                        None
                        if self._budget.max_include_files is None
                        else max(0, self._budget.max_include_files - self._budget.include_files)
                    )
                    matches = expand_include_glob(
                        IncludeRequest(
                            name=source.path,
                            including=self.source,
                            search_paths=self.search_paths,
                            allowed_roots=self.allowed_roots,
                            include_search=self.include_search,
                        ),
                        step=step,
                        max_matches=remaining,
                    )
                    files: list[ResolvedInclude] = []
                    for path in matches:
                        canonical = path.resolve(strict=True)
                        files.append(ResolvedInclude(FileSource(canonical), lambda path=canonical: path.open("rb")))
                    resolved_sources = tuple(files)
                else:
                    resolved_sources = (None,)
                for resolved in resolved_sources:
                    value = self._include(
                        source.node,
                        tag_override=INCLUDE_TAG,
                        provided_spec=IncludeSpec(
                            source.path,
                            json_pointer=spec.json_pointer,
                            json_path=spec.json_path,
                            all_documents=spec.all_documents,
                        ),
                        resolved_override=resolved,
                        collection=node,
                    )
                    results.append(value)
            frame = self._route_frame(node, tag=INCLUDE_TAG)
            self._include_routes_by_node[node] = (
                *self.include_route,
                frame._replace(requested_path="<multiple sources>"),
            )
            return results
        except yaml.YAMLError:
            # Each individual include already has its exact source route.
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            try:
                include_error(node, str(exc), exc, tag=INCLUDE_TAG)
            except yaml.YAMLError as error:
                attach_include_route(error, route)
                raise

    @staticmethod
    def _construct_include_table(loader: IncludeLoader, node: Node) -> object:
        return loader._include(node, table=True)

    @staticmethod
    def _construct_include_raw(loader: IncludeLoader, node: Node) -> bytes:
        return loader._include_raw(node)

    @staticmethod
    def _construct_include_text(loader: IncludeLoader, node: Node) -> str:
        return loader._include_text(node)

    @staticmethod
    def _construct_delete(loader: IncludeLoader, node: Node) -> object:
        if not isinstance(node, ScalarNode) or node.value != "" or node.style is not None:
            raise ConstructorError(
                f"while constructing {DELETE_TAG}",
                node.start_mark,
                f"{DELETE_TAG} does not accept a value",
                node.start_mark,
            )
        return DELETE

    @staticmethod
    def _construct_spread(loader: IncludeLoader, node: Node) -> SpreadMarker:
        if not isinstance(node, SequenceNode) or len(node.value) != 1:
            raise ConstructorError(
                f"while constructing {SPREAD_TAG}",
                None,
                f"{SPREAD_TAG} expects exactly one sequence source in brackets",
                node.start_mark,
            )
        source_node = node.value[0]
        source = _construct_object(loader, source_node)
        include_route = loader._include_routes_by_node.get(source_node)
        if include_route is not None:
            loader._include_routes_by_node[node] = include_route
        if not isinstance(source, list):
            error = ConstructorError(
                f"while constructing {SPREAD_TAG}",
                None,
                f"{SPREAD_TAG} source must be a sequence",
                node.value[0].start_mark,
            )
            loader._attach_node_include_route(error, node.value[0])
            raise error
        return SpreadMarker(cast(list[object], source))

    def _construct_replace(self, node: Node) -> ReplaceMarker:
        if isinstance(node, MappingNode):
            source = self.construct_mapping(node, deep=True)
        elif isinstance(node, SequenceNode) and len(node.value) == 1:
            source = _construct_object(self, node.value[0])
        else:
            raise ConstructorError(
                f"while constructing {REPLACE_TAG}",
                None,
                f"{REPLACE_TAG} expects a mapping or one mapping source in brackets",
                node.start_mark,
            )
        if not isinstance(source, dict):
            raise ConstructorError(
                f"while constructing {REPLACE_TAG}",
                None,
                f"{REPLACE_TAG} source must be a mapping",
                node.start_mark,
            )
        mapping_source = cast(YamlDict, source)
        assert_no_markers(mapping_source)
        return ReplaceMarker(mapping_source, node.start_mark)

    def construct_sequence(self, node: SequenceNode, deep: bool = False) -> list[object]:
        """Construct completed list values and expand explicitly sourced spreads."""
        values = super().construct_sequence(node, deep=deep)
        result: list[object] = []
        for value in values:
            if isinstance(value, SpreadMarker):
                assert_no_markers(value.source)
                result.extend(value.source)
            else:
                assert_no_markers(value)
                result.append(value)
        return result

    def _route_frame(self, node: Node, *, tag: str) -> IncludeRouteFrame:
        """Describe an include site using the current YAML source and mark."""
        if self.source is not None:
            including_source = _include_source_label(self.source)
        elif self.current_file is not None:
            including_source = str(self.current_file)
        else:
            stream_name = getattr(self, "name", None)
            including_source = stream_name if isinstance(stream_name, str) else "<yaml stream>"
        requested_path = node.value if isinstance(node, ScalarNode) else None
        if isinstance(node, MappingNode):
            for key, value in node.value:
                if isinstance(key, ScalarNode) and key.value == "path" and isinstance(value, ScalarNode):
                    requested_path = value.value
                    break
        return IncludeRouteFrame(
            including_source=including_source,
            line=node.start_mark.line + 1,
            column=node.start_mark.column + 1,
            tag=tag,
            requested_path=requested_path,
            resolved_source=None,
        )

    def _remember_include_result(
        self,
        node: Node,
        value: object,
        route: tuple[IncludeRouteFrame, ...],
        *,
        spec: IncludeSpec,
    ) -> object:
        """Select a value before composition and keep its originating include route."""
        if spec.json_pointer is not None or spec.json_path is not None:
            frame = route[-1]
            selector = spec.json_pointer if spec.json_pointer is not None else spec.json_path
            try:
                if spec.json_pointer is not None:
                    value = select_json_pointer(value, spec.json_pointer)
                elif spec.json_path is not None:
                    value = select_jsonpath(value, spec.json_path, self.jsonpath_limits)
            except (ValueError, TypeError, RuntimeError) as exc:
                detail = str(exc)
                if isinstance(exc, JsonPathLimitError):
                    detail += (
                        "; for larger trusted inputs configure jsonpath_limits=JsonPathLimits.generous(); "
                        "see docs/jsonpath.md"
                    )
                include_error(
                    node,
                    f"cannot select {selector!r} from include {frame.requested_path!r}: {detail}",
                    exc,
                    tag=frame.tag,
                )
        self._include_routes_by_node[node] = route
        return value

    def _attach_node_include_route(self, error: yaml.YAMLError, node: Node) -> None:
        route = self._include_routes_by_node.get(node)
        if route is not None:
            attach_include_route(error, route)

    def _include_routes_in_node_tree(self, node: Node) -> tuple[tuple[IncludeRouteFrame, ...], ...]:
        """Collect distinct completed include routes inside one YAML node tree."""
        routes: list[tuple[IncludeRouteFrame, ...]] = []
        seen_nodes: set[int] = set()

        def visit(current: Node) -> None:
            if id(current) in seen_nodes:
                return
            seen_nodes.add(id(current))
            route = self._include_routes_by_node.get(current)
            if route is not None and route not in routes:
                routes.append(route)
            if isinstance(current, SequenceNode):
                for child in current.value:
                    visit(child)
            elif isinstance(current, MappingNode):
                for key_node, value_node in current.value:
                    visit(key_node)
                    visit(value_node)

        visit(node)
        return tuple(routes)

    def _resolve_include_source(
        self,
        node: Node,
        *,
        tag: str,
        provided_spec: IncludeSpec | None = None,
        resolved_override: ResolvedInclude | None = None,
    ) -> tuple[ResolvedInclude, IncludeSource, str, IncludeRouteFrame, IncludeSpec]:
        """Resolve and validate one include source under the current loader context."""
        frame = self._route_frame(node, tag=tag)
        route = (*self.include_route, frame)
        try:
            try:
                if provided_spec is not None:
                    spec = provided_spec
                elif isinstance(node, ScalarNode):
                    name = self.construct_scalar(node)
                    if not name:
                        raise ValueError(f"{tag} expects a non-empty path")
                    spec = IncludeSpec(name)
                else:
                    spec = parse_include_spec(node, tag=tag)
                name = spec.path
                validate_include_name(name, allow_absolute=self.allow_absolute_includes)
            except ValueError as exc:
                include_error(node, str(exc), exc, tag=tag)
            if not self.allowed_roots:
                include_error(node, f"{tag} requires at least one allowed root", tag=tag)
            try:
                resolved = resolved_override or self.include_resolver.resolve(
                    IncludeRequest(
                        name=name,
                        including=self.source,
                        include_search=self.include_search,
                        search_paths=self.search_paths,
                        allowed_roots=self.allowed_roots,
                    )
                )
            except (OSError, ValueError) as exc:
                include_error(node, str(exc), exc, tag=tag)

            try:
                include_source = _canonical_source(resolved.source)
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                include_error(node, f"resolver returned an invalid source: {exc}", exc, tag=tag)
            source_label = _include_source_label(include_source)
            frame = frame._replace(resolved_source=source_label)
            route = (*self.include_route, frame)
            if not _source_is_within_roots(include_source, self.allowed_roots):
                include_error(
                    node,
                    f"include source {source_label!r} is outside the allowed roots",
                    tag=tag,
                )
            if (
                self._budget.max_include_depth is not None
                and self._budget.current_depth >= self._budget.max_include_depth
            ):
                include_error(
                    node,
                    f"maximum include depth ({self._budget.max_include_depth}) exceeded",
                    tag=tag,
                )

            if (
                self._budget.max_include_files is not None
                and self._budget.include_files + 1 > self._budget.max_include_files
            ):
                include_error(
                    node,
                    f"maximum include count ({self._budget.max_include_files}) exceeded",
                    tag=tag,
                )

            return resolved, include_source, source_label, frame, spec
        except yaml.YAMLError as exc:
            attach_include_route(exc, route)
            raise

    def _check_recursive_yaml_cycle(self, node: Node, include_source: IncludeSource, *, tag: str) -> None:
        """Reject a source already active on the recursive YAML parse stack."""
        if include_source in self.load_stack:
            include_error(
                node,
                "include cycle detected: "
                + " -> ".join(_include_source_label(item) for item in (*self.load_stack, include_source)),
                tag=tag,
            )

    def _read_include_source(
        self,
        node: Node,
        resolved: ResolvedInclude,
        source_label: str,
        *,
        tag: str,
        collection: MappingNode | None = None,
    ) -> bytes:
        """Read and charge one source against the shared byte/file budgets."""
        remaining_bytes = (
            None
            if self._budget.max_total_include_bytes is None
            else self._budget.max_total_include_bytes - self._budget.include_bytes
        )
        if remaining_bytes is not None and remaining_bytes < 0:
            include_error(
                node,
                f"maximum total included bytes ({self._budget.max_total_include_bytes}) exceeded",
                tag=tag,
            )
        active_byte_limits = tuple(
            limit for limit in (self._budget.max_file_bytes, remaining_bytes) if limit is not None
        )
        read_limit = min(active_byte_limits) if active_byte_limits else None
        try:
            with resolved.open_binary() as stream:
                content = read_bounded(stream, None if read_limit is None else read_limit + 1)
            if self._budget.max_file_bytes is not None and len(content) > self._budget.max_file_bytes:
                include_error(
                    node,
                    f"include source {source_label} exceeds the per-file size limit "
                    f"({self._budget.max_file_bytes} bytes)",
                    tag=tag,
                )
            if remaining_bytes is not None and len(content) > remaining_bytes:
                include_error(
                    node,
                    f"maximum total included bytes ({self._budget.max_total_include_bytes}) exceeded",
                    tag=tag,
                )
            self._budget.include_files += 1
            self._budget.include_bytes += len(content)
            if (
                self._budget.capture is not None
                and self.current_file is not None
                and isinstance(resolved.source, FileSource)
            ):
                self._budget.capture.read(self.current_file, collection or node, resolved.source.path, tag, content)
            return content
        except yaml.YAMLError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            include_error(node, f"cannot read include source {source_label}: {exc}", exc, tag=tag)

    def _include_text(self, node: Node) -> str:
        """Include bounded, strictly decoded text with an optional physical line range."""
        encoding = "utf-8"
        frame = self._route_frame(node, tag=INCLUDE_TEXT_TAG)
        route = (*self.include_route, frame)
        try:
            resolved, _include_source, source_label, frame, spec = self._resolve_include_source(
                node,
                tag=INCLUDE_TEXT_TAG,
            )
            route = (*self.include_route, frame)
            content = self._read_include_source(node, resolved, source_label, tag=INCLUDE_TEXT_TAG)
            encoding = spec.encoding
            text = content.decode(encoding)
            if spec.lines is not None:
                text = spec.lines.select(text)
            return cast(str, self._remember_include_result(node, text, route, spec=spec))
        except (UnicodeError, LookupError, TypeError) as exc:
            try:
                include_error(
                    node,
                    f"include source {frame.resolved_source or frame.requested_path or '<unknown>'} is not "
                    f"{('UTF-8' if encoding == 'utf-8' else encoding)} text",
                    exc,
                    tag=INCLUDE_TEXT_TAG,
                )
            except yaml.YAMLError as yaml_error:
                attach_include_route(yaml_error, route)
                raise
        except yaml.YAMLError as exc:
            attach_include_route(exc, route)
            raise

    def _include_raw(self, node: Node) -> bytes:
        """Include a bounded source as its exact original bytes."""
        frame = self._route_frame(node, tag=INCLUDE_RAW_TAG)
        route = (*self.include_route, frame)
        try:
            resolved, _include_source, source_label, frame, spec = self._resolve_include_source(
                node, tag=INCLUDE_RAW_TAG
            )
            route = (*self.include_route, frame)
            content = self._read_include_source(node, resolved, source_label, tag=INCLUDE_RAW_TAG)
            end = None if spec.length is None else spec.offset + spec.length
            content = content[spec.offset : end]
            return cast(bytes, self._remember_include_result(node, content, route, spec=spec))
        except yaml.YAMLError as exc:
            attach_include_route(exc, route)
            raise

    def _include(
        self,
        node: Node,
        *,
        table: bool = False,
        tag_override: str | None = None,
        provided_spec: IncludeSpec | None = None,
        resolved_override: ResolvedInclude | None = None,
        collection: MappingNode | None = None,
    ) -> object:
        """Load a structured value, all YAML documents, or an explicit table."""
        tag = tag_override or (INCLUDE_TABLE_TAG if table else INCLUDE_TAG)
        frame = self._route_frame(node, tag=tag)
        route = (*self.include_route, frame)
        try:
            resolved, include_source, source_label, frame, spec = self._resolve_include_source(
                node,
                tag=tag,
                provided_spec=provided_spec,
                resolved_override=resolved_override,
            )
            route = (*self.include_route, frame)
            all_documents = spec.all_documents
            try:
                selection = self.format_registry.select_format(include_source, format_id=resolved.format_id)
            except UnknownFormatError as exc:
                include_error(node, str(exc), exc, tag=tag)
            descriptor = selection.descriptor
            adapter = selection.adapter
            if all_documents and adapter is not None:
                include_error(
                    node,
                    f"documents: all requires a YAML source; resolved as {descriptor.format_id!r}",
                    tag=tag,
                )
            if table:
                if descriptor.capability != "table" or adapter is None:
                    include_error(
                        node,
                        f"{INCLUDE_TABLE_TAG} requires a registered table source; resolved as {descriptor.format_id!r}",
                        tag=tag,
                    )
            elif descriptor.capability == "table":
                include_error(
                    node,
                    f"table sources require {INCLUDE_TABLE_TAG}; {INCLUDE_TAG} is for structured document includes",
                    tag=tag,
                )
            if adapter is None and self.recursive_dispatch:
                self._check_recursive_yaml_cycle(node, include_source, tag=tag)
            content = self._read_include_source(node, resolved, source_label, tag=tag, collection=collection)
            if adapter is not None:
                format_input = FormatInput(include_source, source_label, content)
                if descriptor.capability in ("records", "table"):
                    return self._remember_include_result(
                        node,
                        self._collect_records(
                            node,
                            descriptor.format_id,
                            source_label,
                            cast(RecordFormatAdapter, adapter),
                            format_input,
                            tag=tag,
                        ),
                        route,
                        spec=spec,
                    )
                try:
                    return self._remember_include_result(
                        node,
                        cast(FormatAdapter, adapter).parse(format_input),
                        route,
                        spec=spec,
                    )
                except FormatDependencyError as exc:
                    include_error(
                        node,
                        f"cannot parse {descriptor.format_id.upper()} include source {source_label}: {exc}",
                        exc,
                        tag=tag,
                    )
                except FormatParseError as exc:
                    include_error(
                        node,
                        f"invalid {descriptor.format_id.upper()} include source {source_label}: {exc}",
                        exc,
                        tag=tag,
                    )
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError as exc:
                include_error(
                    node,
                    f"include source {_include_source_label(include_source)} is not UTF-8 text",
                    exc,
                    tag=tag,
                )
            if self.recursive_dispatch:
                self._budget.current_depth += 1
                try:
                    included_text, _ = _strip_loader_directive(text)
                    return self._remember_include_result(
                        node,
                        _load_composed_text(
                            included_text,
                            source_label,
                            include_source,
                            self.search_paths,
                            self.allowed_roots,
                            recursive_dispatch=self.recursive_dispatch,
                            load_stack=(*self.load_stack, include_source),
                            budget=self._budget,
                            include_resolver=self.include_resolver,
                            yaml_loader=self.yaml_loader,
                            format_registry=self.format_registry,
                            jsonpath_limits=self.jsonpath_limits,
                            include_search=self.include_search,
                            allow_absolute_includes=self.allow_absolute_includes,
                            include_route=route,
                            all_documents=all_documents,
                        ),
                        route,
                        spec=spec,
                    )
                finally:
                    self._budget.current_depth -= 1
            ordinary_text, _ = _strip_loader_directive(text)
            if all_documents:
                return self._remember_include_result(
                    node,
                    list(
                        yaml.load_all(
                            _NamedStringIO(ordinary_text, source_label),
                            Loader=cast(type[SafeLoader], ordinary_loader(self.yaml_loader)),
                        )
                    ),
                    route,
                    spec=spec,
                )
            return self._remember_include_result(
                node,
                yaml.load(
                    _NamedStringIO(ordinary_text, source_label),
                    Loader=cast(type[SafeLoader], ordinary_loader(self.yaml_loader)),
                ),
                route,
                spec=spec,
            )
        except yaml.YAMLError as exc:
            attach_include_route(exc, route)
            raise
        except (OSError, TypeError, ValueError) as exc:
            try:
                include_error(
                    node,
                    f"cannot read include source {frame.resolved_source or frame.requested_path}: {exc}",
                    exc,
                    tag=tag,
                )
            except yaml.YAMLError as yaml_error:
                attach_include_route(yaml_error, route)
                raise

    @staticmethod
    def _collect_records(
        node: Node,
        format_id: str,
        source_label: str,
        adapter: RecordFormatAdapter,
        format_input: FormatInput,
        *,
        tag: str = INCLUDE_TAG,
    ) -> list[object]:
        """Eagerly consume and close one bounded record iterator under include context."""
        try:
            iterator = iter(adapter.iter_records(format_input))
        except Exception as exc:
            include_error(
                node,
                f"record adapter for {format_id.upper()} failed for include source {source_label}: {exc}",
                exc,
                tag=tag,
            )

        records: list[object] = []
        failure: Exception | None = None
        try:
            for record in iterator:
                records.append(record)
        except Exception as exc:
            failure = exc
        finally:
            close = getattr(iterator, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as exc:
                    if failure is None:
                        failure = exc

        if failure is not None:
            adapter_kind = "table" if tag == INCLUDE_TABLE_TAG else "record"
            if isinstance(failure, FormatDependencyError):
                message = f"cannot parse {format_id.upper()} include source {source_label}: {failure}"
            elif isinstance(failure, FormatParseError):
                message = f"invalid {format_id.upper()} include source {source_label}: {failure}"
            else:
                message = (
                    f"{adapter_kind} adapter for {format_id.upper()} failed for "
                    f"include source {source_label}: {failure}"
                )
            include_error(node, message, failure, tag=tag)
        return records

    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[Hashable, object]:
        """Apply one shallow ``<<`` or deep ``<<<`` mapping underlay.

        Explicit values override the underlay. Under ``<<<``, two mapping values
        merge recursively unless the local value has ``!replace``. Under ``<<``,
        every local value replaces its source value. In either mode, earlier
        sources in a sequence have higher priority, and explicit local keys win
        regardless of where the merge key appears in the mapping.
        """
        explicit: YamlDict = {}
        seen: set[Hashable] = set()
        # opaque-boundary: Included mappings originate from PyYAML constructors.
        merge_sources: list[YamlDict] | None = None
        merge_source_nodes: list[Node] = []
        merge_deep = False

        for key_node, value_node in node.value:
            is_shallow = self.is_scalar_merge_node(key_node)
            is_deep = self.is_deep_merge_node(key_node)
            if is_shallow or is_deep:
                if merge_sources is not None:
                    raise ConstructorError(
                        "while constructing a mapping overlay",
                        node.start_mark,
                        f"only one {MERGE_KEY} or {DEEP_MERGE_KEY} key is allowed per mapping",
                        key_node.start_mark,
                    )
                merge_deep = is_deep
                source_mappings: list[YamlDict] = []
                # A source list is unpacked structurally, bypassing normal tag construction.
                if isinstance(value_node, SequenceNode) and value_node.tag != BaseResolver.DEFAULT_SEQUENCE_TAG:
                    raise ConstructorError(
                        "while constructing a mapping overlay",
                        node.start_mark,
                        f"unexpected tag {value_node.tag!r} on a merge source list",
                        value_node.start_mark,
                    )
                source_nodes = value_node.value if isinstance(value_node, SequenceNode) else [value_node]
                merge_source_nodes = list(source_nodes)
                for source_node in source_nodes:
                    value = _construct_object(self, source_node)
                    if not isinstance(value, dict):
                        error = ConstructorError(
                            "while constructing a mapping overlay",
                            node.start_mark,
                            f"each source for {DEEP_MERGE_KEY if is_deep else MERGE_KEY} must be a mapping",
                            source_node.start_mark,
                        )
                        self._attach_node_include_route(error, source_node)
                        raise error
                    source_mappings.append(cast(YamlDict, value))
                merge_sources = source_mappings
                continue

            key = _construct_object(self, key_node)
            if key is DELETE or isinstance(key, (SpreadMarker, ReplaceMarker)):
                error = ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"{DELETE_TAG}, {REPLACE_TAG}, and {SPREAD_TAG} cannot be used as mapping keys",
                    key_node.start_mark,
                )
                self._attach_node_include_route(error, key_node)
                raise error
            try:
                hash(key)
            except TypeError as exc:
                error = ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key {key!r}",
                    key_node.start_mark,
                )
                self._attach_node_include_route(error, key_node)
                raise error from exc
            if key in seen:
                error = ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
                self._attach_node_include_route(error, key_node)
                raise error
            seen.add(key)
            value = _construct_object(self, value_node)
            if isinstance(value, SpreadMarker):
                error = YamlIncludeError(f"{SPREAD_TAG} is only valid as a list item")
                self._attach_node_include_route(error, value_node)
                raise error
            explicit[key] = value

        if merge_sources is None:
            return explicit
        base: YamlDict = {}
        # YAML merge sources are a priority list: earlier sources win.
        for source_node, source in reversed(tuple(zip(merge_source_nodes, merge_sources, strict=True))):
            try:
                base = merge_mappings(base, source, deep=merge_deep)
            except yaml.YAMLError as exc:
                self._attach_node_include_route(exc, source_node)
                raise
        try:
            return merge_mappings(base, explicit, deep=merge_deep)
        except yaml.YAMLError as exc:
            routes = self._include_routes_in_node_tree(node)
            if len(routes) == 1:
                attach_include_route(exc, routes[0])
            raise

    @staticmethod
    def is_scalar_merge_node(node: Node) -> bool:
        """Recognize PyYAML's scalar ``<<`` merge key node."""
        return isinstance(node, ScalarNode) and node.tag == MERGE_TAG and node.value == MERGE_KEY

    @staticmethod
    def is_deep_merge_node(node: Node) -> bool:
        """Recognize plain <<< or the explicitly tagged scalar, including quoted text."""
        if not isinstance(node, ScalarNode) or node.value != DEEP_MERGE_KEY:
            return False
        return node.tag == DEEP_MERGE_TAG or (node.tag == BaseResolver.DEFAULT_SCALAR_TAG and node.style is None)

    @staticmethod
    def _reject_deep_merge(_loader: IncludeLoader, node: Node) -> None:
        # Valid keys are consumed by construct_mapping before constructor dispatch.
        raise ConstructorError(
            None, None, f"{DEEP_MERGE_TAG} requires the mapping key {DEEP_MERGE_KEY!r}", node.start_mark
        )


for _tag, _constructor in (
    (DEEP_MERGE_TAG, IncludeLoader._reject_deep_merge),  # pyright: ignore[reportPrivateUsage]
    (INCLUDE_TAG, IncludeLoader._construct_include),  # pyright: ignore[reportPrivateUsage]
    (INCLUDE_TABLE_TAG, IncludeLoader._construct_include_table),  # pyright: ignore[reportPrivateUsage]
    (INCLUDE_RAW_TAG, IncludeLoader._construct_include_raw),  # pyright: ignore[reportPrivateUsage]
    (INCLUDE_TEXT_TAG, IncludeLoader._construct_include_text),  # pyright: ignore[reportPrivateUsage]
    (DELETE_TAG, IncludeLoader._construct_delete),  # pyright: ignore[reportPrivateUsage]
    (SPREAD_TAG, IncludeLoader._construct_spread),  # pyright: ignore[reportPrivateUsage]
    (REPLACE_TAG, IncludeLoader._construct_replace),  # pyright: ignore[reportPrivateUsage]
):
    IncludeLoader.add_constructor(_tag, _constructor)


def _canonical_source(source: IncludeSource) -> IncludeSource:
    source_value: object = source
    if isinstance(source_value, FileSource):
        return FileSource(source_value.path.resolve(strict=True))
    if isinstance(source_value, MemorySource):  # pyright: ignore[reportUnnecessaryIsInstance]
        return source_value
    raise TypeError("include resolvers must return a FileSource or MemorySource")


def _load_composed_text(
    text: str,
    source_name: str,
    source: IncludeSource | None,
    search_paths: Iterable[IncludeRoot],
    allowed_roots: Iterable[IncludeRoot],
    *,
    recursive_dispatch: bool,
    load_stack: Iterable[IncludeSource],
    budget: _IncludeBudget,
    include_resolver: IncludeResolver,
    yaml_loader: type[object],
    format_registry: FormatRegistry,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch,
    allow_absolute_includes: bool,
    include_route: tuple[IncludeRouteFrame, ...] = (),
    all_documents: bool = False,
) -> object:
    """Parse text with include behavior using already normalized filesystem state."""
    loader = configured_include_loader(yaml_loader, IncludeLoader)(
        _NamedStringIO(text, source_name),
        current_file=source.path if isinstance(source, FileSource) else None,
        source=source,
        search_paths=search_paths,
        allowed_roots=allowed_roots,
        recursive_dispatch=recursive_dispatch,
        load_stack=load_stack,
        budget=budget,
        include_resolver=include_resolver,
        yaml_loader=yaml_loader,
        format_registry=format_registry,
        jsonpath_limits=jsonpath_limits,
        include_search=include_search,
        allow_absolute_includes=allow_absolute_includes,
        include_route=include_route,
    )
    try:
        if all_documents:
            documents: list[object] = []
            get_data = cast(Callable[[], object], loader.get_data)  # pyright: ignore[reportUnknownMemberType]
            while loader.check_data():  # pyright: ignore[reportUnknownMemberType]
                documents.append(get_data())
            result = documents
        else:
            result = loader.get_single_data()
    except yaml.YAMLError as exc:
        attach_include_route(exc, include_route)
        raise
    finally:
        loader.dispose()  # pyright: ignore[reportUnknownMemberType]
    assert_no_markers(result)
    return result


@overload
def load_yaml_dispatch(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    loader_tag: str | UnsetType | None = UNSET,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    format_registry: None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> YamlType: ...


@overload
def load_yaml_dispatch(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    loader_tag: str | UnsetType | None = UNSET,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object: ...


def load_yaml_dispatch(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    loader_tag: str | UnsetType | None = UNSET,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object:
    """Load YAML with a selected PyYAML loader or dispatch to bounded includes.

    ``stream`` must return text. An omitted ``loader_tag`` follows the header;
    ``COMPOSE_LOADER_TAG`` enables includes explicitly, while ``None`` selects
    ordinary YAML even when a header is present. Unknown tags raise
    ``YamlIncludeError``. ``yaml_loader`` may be ``yaml.SafeLoader``,
    ``yaml.FullLoader``, ``yaml.Loader``, or ``yaml.UnsafeLoader``, or a
    subclass of one; it defaults to ``yaml.SafeLoader``. The selected class
    applies to ordinary documents and every included document. Both paths
    reject duplicate explicit mapping keys; package tags are available only
    when include behavior is selected.
    Caller-supplied constructors are trusted code; select a loader appropriate
    for the trust level of the YAML input.

    ``source_path`` identifies a filesystem stream; ``source`` identifies a
    ``FileSource`` or ``MemorySource``. Pass at most one. The source directory
    and ``search_paths`` form the default allowed roots; explicit
    ``allowed_roots`` replace that default. A stream with includes needs at
    least one allowed root. The root requirement is checked at every include tag
    before calling its resolver; a missing root raises a marked YAML error.
    Streams using only anchors, mapping overlays, and list spreads need no roots
    or search paths. ``load_stack`` seeds cycle and depth tracking.
    Set ``recursive_dispatch=False`` to parse included YAML files as ordinary
    YAML with ``yaml_loader`` and without resolving their own include tags.
    JSON and TOML are still selected from each resolver-returned source suffix.

    ``include_search`` controls bare-name lookup: ``local-first`` (the default)
    tries the containing file's directory before the configured search paths;
    ``search-first`` reverses those groups; ``local-only`` and ``search-only``
    restrict lookup to one group. Search paths keep their supplied order. The
    policy is forwarded to every nested include and custom resolver request.
    Explicit ``./`` or ``../`` names require a source and resolve only relative
    to that source, without fallback. Absolute names identify an exact file.
    Search order never changes allowed roots or mapping merge precedence.
    Unknown search policies raise ``ValueError``.
    Set ``allow_absolute_includes=False`` to reject absolute include names,
    including in nested documents. Allowed roots still constrain every include.

    A custom ``include_resolver`` is trusted code and must avoid network access.
    Returned source identities are checked against the allowed roots before
    their streams are opened. The loader closes those streams on every path.
    ``include_limits`` supplies a reusable profile; omitted profiles use the
    active process-wide defaults. Explicit ``max_*`` values override
    only their matching profile fields, and ``None`` disables that bound. Each
    top-level call gets a fresh byte/count budget. Included YAML errors retain
    source marks. ``jsonpath_limits`` bounds each explicit ``json_path`` selection
    separately and is inherited by nested includes.
    """
    return _dispatch_stream(
        stream,
        all_documents=False,
        search_paths=search_paths,
        loader_tag=loader_tag,
        recursive_dispatch=recursive_dispatch,
        load_stack=load_stack,
        source_path=source_path,
        source=source,
        allowed_roots=allowed_roots,
        include_resolver=include_resolver,
        yaml_loader=yaml_loader,
        format_registry=format_registry,
        jsonpath_limits=jsonpath_limits,
        include_search=include_search,
        allow_absolute_includes=allow_absolute_includes,
        include_limits=include_limits,
        max_include_depth=max_include_depth,
        max_include_files=max_include_files,
        max_file_bytes=max_file_bytes,
        max_total_include_bytes=max_total_include_bytes,
    )


def load_yaml_all(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    loader_tag: str | UnsetType | None = UNSET,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> list[object]:
    """Read every document eagerly, sharing one header and include budget across the stream."""
    return cast(
        list[object],
        _dispatch_stream(
            stream,
            all_documents=True,
            search_paths=search_paths,
            loader_tag=loader_tag,
            recursive_dispatch=recursive_dispatch,
            load_stack=load_stack,
            source_path=source_path,
            source=source,
            allowed_roots=allowed_roots,
            include_resolver=include_resolver,
            yaml_loader=yaml_loader,
            format_registry=format_registry,
            jsonpath_limits=jsonpath_limits,
            include_search=include_search,
            allow_absolute_includes=allow_absolute_includes,
            include_limits=include_limits,
            max_include_depth=max_include_depth,
            max_include_files=max_include_files,
            max_file_bytes=max_file_bytes,
            max_total_include_bytes=max_total_include_bytes,
        ),
    )


def _dispatch_stream(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    loader_tag: str | UnsetType | None = UNSET,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    all_documents: bool,
    capture: BundleTree | None = None,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object:
    validate_yaml_loader(yaml_loader)
    validate_include_search(include_search)
    if type(jsonpath_limits) is not JsonPathLimits:
        raise TypeError("jsonpath_limits must be a JsonPathLimits profile")
    limits = resolve_include_limits(
        max_include_depth,
        max_include_files,
        max_file_bytes,
        max_total_include_bytes,
        include_limits=include_limits,
    )
    if source is not None and source_path is not None:
        raise ValueError("pass either source or source_path, not both")
    fallback_source_name = "<yaml stream>"
    if source_path is not None:
        normalized_source_path = Path(source_path).resolve(strict=True)
    elif source is None:
        stream_identity = _stream_identity(stream)
        normalized_source_path = stream_identity.path
        fallback_source_name = stream_identity.display_name
    else:
        normalized_source_path = None
    source_ref = _source_ref(normalized_source_path, source)
    text = _read_text_input(stream)
    if not isinstance(text, str):
        raise TypeError("YAML input streams must return text")
    cleaned, header_tag = _strip_loader_directive(text)

    effective_tag = header_tag if loader_tag is UNSET else loader_tag
    if isinstance(source_ref, FileSource):
        source_name = str(source_ref.path)
    elif source_ref is not None:
        source_name = _include_source_label(source_ref)
    else:
        source_name = fallback_source_name
    if effective_tag != COMPOSE_LOADER_TAG:
        if effective_tag is not None:
            raise YamlIncludeError(f"unsupported loader_tag {effective_tag!r}; expected {COMPOSE_LOADER_TAG!r} or None")
        ordinary_stream = _NamedStringIO(cleaned, source_name)
        loader = cast(type[SafeLoader], ordinary_loader(yaml_loader))
        if all_documents:
            return list(yaml.load_all(ordinary_stream, Loader=loader))
        return yaml.load(ordinary_stream, Loader=loader)

    search_path_inputs: tuple[Path | IncludeRoot, ...] = tuple(
        item if isinstance(item, (FileRoot, MemoryRoot)) else Path(item) for item in (search_paths or ())
    )
    paths = _normalize_roots(search_path_inputs)
    if allowed_roots is None:
        roots = paths
        if isinstance(source_ref, FileSource):
            source_root = FileRoot(source_ref.path.parent)
            roots = (source_root, *(root for root in paths if root != source_root))
        elif isinstance(source_ref, MemorySource):
            roots = (source_ref.root, *(root for root in paths if root != source_ref.root))
    else:
        allowed_root_inputs: tuple[Path | IncludeRoot, ...] = tuple(
            item if isinstance(item, (FileRoot, MemoryRoot)) else Path(item) for item in allowed_roots
        )
        roots = _normalize_roots(allowed_root_inputs)
    stack: list[IncludeSource] = []
    load_stack_inputs: tuple[Path | IncludeSource, ...] = tuple(
        item if isinstance(item, (FileSource, MemorySource)) else Path(item) for item in (load_stack or ())
    )
    for item in load_stack_inputs:
        if isinstance(item, (FileSource, MemorySource)):
            stack.append(_canonical_source(item))
        else:
            stack.append(FileSource(item.resolve(strict=True)))
    if source_ref is not None and source_ref not in stack:
        stack.append(source_ref)
    seeded_depth = len(stack) - int(source_ref is not None)
    budget = _IncludeBudget.start(limits, seeded_depth, capture)
    resolver = include_resolver or FileSystemIncludeResolver()
    formats = (format_registry if format_registry is not None else FormatRegistry()).snapshot()
    result = _load_composed_text(
        cleaned,
        source_name,
        source_ref,
        paths,
        roots,
        recursive_dispatch=recursive_dispatch,
        load_stack=stack,
        budget=budget,
        include_resolver=resolver,
        yaml_loader=yaml_loader,
        format_registry=formats,
        jsonpath_limits=jsonpath_limits,
        include_search=include_search,
        allow_absolute_includes=allow_absolute_includes,
        all_documents=all_documents,
    )
    return result


@overload
def load_yaml_compose(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    format_registry: None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> YamlType: ...


@overload
def load_yaml_compose(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object: ...


def load_yaml_compose(
    stream: TextIO,
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    recursive_dispatch: bool = True,
    load_stack: Iterable[str | os.PathLike[str] | IncludeSource] | None = None,
    *,
    source_path: str | os.PathLike[str] | None = None,
    source: IncludeSource | None = None,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object:
    """Load a text stream using include and overlay syntax without a header.

    The stream, roots, resolver, and limits have the same meaning as in
    ``load_yaml_dispatch``. This function selects ``COMPOSE_LOADER_TAG`` even if the
    document has no ``%LOADER`` directive. Roots and search paths are unnecessary
    for local mapping overlays and list spreads; include tags require an allowed root.
    """
    return load_yaml_dispatch(
        stream,
        search_paths=search_paths,
        loader_tag=COMPOSE_LOADER_TAG,
        recursive_dispatch=recursive_dispatch,
        load_stack=load_stack,
        source_path=source_path,
        source=source,
        allowed_roots=allowed_roots,
        include_resolver=include_resolver,
        yaml_loader=yaml_loader,
        format_registry=format_registry,
        jsonpath_limits=jsonpath_limits,
        include_search=include_search,
        allow_absolute_includes=allow_absolute_includes,
        include_limits=include_limits,
        max_include_depth=max_include_depth,
        max_include_files=max_include_files,
        max_file_bytes=max_file_bytes,
        max_total_include_bytes=max_total_include_bytes,
    )


@overload
def load_yaml_file(
    path: str | os.PathLike[str],
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    *,
    loader_tag: str | UnsetType | None = UNSET,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    format_registry: None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    recursive_dispatch: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> YamlType: ...


@overload
def load_yaml_file(
    path: str | os.PathLike[str],
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    *,
    loader_tag: str | UnsetType | None = UNSET,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    recursive_dispatch: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object: ...


def load_yaml_file(
    path: str | os.PathLike[str],
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    *,
    loader_tag: str | UnsetType | None = UNSET,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    recursive_dispatch: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> object:
    """Read one UTF-8 YAML file and dispatch according to its header.

    Composition documents support shallow ``<<`` and recursive ``<<<``
    underlays, with explicit local values winning over inherited values.
    ``include_search`` selects local-first, search-first, local-only, or
    search-only lookup for bare names, and is inherited by nested includes.
    Explicit relative paths resolve only beside their containing file.

    The string or path-like object must name an existing file. Its parent is an allowed
    include root unless ``allowed_roots`` is supplied. ``search_paths`` add
    lookup locations and default allowed roots. An ``include_limits`` profile
    provides reusable bounds; the ``max_*`` values override its matching
    fields and omitted profiles use the active process-wide defaults.
    ``yaml_loader`` accepts
    ``yaml.SafeLoader``, ``yaml.FullLoader``, ``yaml.Loader``, or
    ``yaml.UnsafeLoader`` and applies it to this file and all includes; the
    default is ``yaml.SafeLoader``. File lookup failures raise
    ``OSError``; invalid policies raise ``ValueError``; YAML failures raise
    ``yaml.YAMLError``.
    """
    with open(path, encoding="utf-8") as stream:
        return load_yaml_dispatch(
            stream,
            search_paths=search_paths,
            loader_tag=loader_tag,
            recursive_dispatch=recursive_dispatch,
            allowed_roots=allowed_roots,
            include_resolver=include_resolver,
            yaml_loader=yaml_loader,
            format_registry=format_registry,
            jsonpath_limits=jsonpath_limits,
            include_search=include_search,
            allow_absolute_includes=allow_absolute_includes,
            include_limits=include_limits,
            max_include_depth=max_include_depth,
            max_include_files=max_include_files,
            max_file_bytes=max_file_bytes,
            max_total_include_bytes=max_total_include_bytes,
        )


def load_yaml_file_all(
    path: str | os.PathLike[str],
    search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    *,
    loader_tag: str | UnsetType | None = UNSET,
    allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
    include_resolver: IncludeResolver | None = None,
    yaml_loader: type[object] = SafeLoader,
    format_registry: FormatRegistry | None = None,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    recursive_dispatch: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    max_include_depth: int | UnsetType | None = UNSET,
    max_include_files: int | UnsetType | None = UNSET,
    max_file_bytes: int | UnsetType | None = UNSET,
    max_total_include_bytes: int | UnsetType | None = UNSET,
) -> list[object]:
    """Read all documents from one UTF-8 file using the same policy as load_yaml_all."""
    with open(path, encoding="utf-8") as stream:
        return load_yaml_all(
            stream,
            search_paths=search_paths,
            loader_tag=loader_tag,
            recursive_dispatch=recursive_dispatch,
            allowed_roots=allowed_roots,
            include_resolver=include_resolver,
            yaml_loader=yaml_loader,
            format_registry=format_registry,
            jsonpath_limits=jsonpath_limits,
            include_search=include_search,
            allow_absolute_includes=allow_absolute_includes,
            include_limits=include_limits,
            max_include_depth=max_include_depth,
            max_include_files=max_include_files,
            max_file_bytes=max_file_bytes,
            max_total_include_bytes=max_total_include_bytes,
        )


class YamlConfigLoader(Generic[_LoaderValue_co]):
    """Reusable loader policy with a fresh include budget for every call.

    Construction captures the active process-wide include limits. Later calls
    to ``set_default_include_limits`` do not change this instance. All methods
    share its resolver, roots, ``include_search``, ``yaml_loader``, and
    per-instance ``max_*`` overrides.
    """

    include_resolver: IncludeResolver | None
    search_paths: tuple[str | os.PathLike[str] | IncludeRoot, ...]
    allowed_roots: tuple[str | os.PathLike[str] | IncludeRoot, ...] | None
    yaml_loader: type[object]
    jsonpath_limits: JsonPathLimits
    format_registry: FormatRegistry
    allow_absolute_includes: bool
    recursive_dispatch: bool

    @overload
    def __new__(
        cls,
        *,
        include_resolver: IncludeResolver | None = None,
        format_registry: None = None,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        recursive_dispatch: bool = True,
        include_limits: IncludeLimits | UnsetType = UNSET,
        max_include_depth: int | UnsetType | None = UNSET,
        max_include_files: int | UnsetType | None = UNSET,
        max_file_bytes: int | UnsetType | None = UNSET,
        max_total_include_bytes: int | UnsetType | None = UNSET,
    ) -> YamlConfigLoader[YamlType]: ...

    @overload
    def __new__(
        cls,
        *,
        include_resolver: IncludeResolver | None = None,
        yaml_loader: type[object],
        format_registry: FormatRegistry | None = None,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        recursive_dispatch: bool = True,
        include_limits: IncludeLimits | UnsetType = UNSET,
        max_include_depth: int | UnsetType | None = UNSET,
        max_include_files: int | UnsetType | None = UNSET,
        max_file_bytes: int | UnsetType | None = UNSET,
        max_total_include_bytes: int | UnsetType | None = UNSET,
    ) -> YamlConfigLoader[object]: ...

    @overload
    def __new__(
        cls,
        *,
        include_resolver: IncludeResolver | None = None,
        yaml_loader: type[object] = SafeLoader,
        format_registry: FormatRegistry,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        recursive_dispatch: bool = True,
        include_limits: IncludeLimits | UnsetType = UNSET,
        max_include_depth: int | UnsetType | None = UNSET,
        max_include_files: int | UnsetType | None = UNSET,
        max_file_bytes: int | UnsetType | None = UNSET,
        max_total_include_bytes: int | UnsetType | None = UNSET,
    ) -> YamlConfigLoader[object]: ...

    def __new__(
        cls,
        *,
        include_resolver: IncludeResolver | None = None,
        yaml_loader: type[object] = SafeLoader,
        format_registry: FormatRegistry | None = None,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        recursive_dispatch: bool = True,
        include_limits: IncludeLimits | UnsetType = UNSET,
        max_include_depth: int | UnsetType | None = UNSET,
        max_include_files: int | UnsetType | None = UNSET,
        max_file_bytes: int | UnsetType | None = UNSET,
        max_total_include_bytes: int | UnsetType | None = UNSET,
    ) -> YamlConfigLoader[object]:
        """Allocate the loader instance; overloads refine its result type."""
        return super().__new__(cls)

    def __init__(
        self,
        *,
        include_resolver: IncludeResolver | None = None,
        yaml_loader: type[object] = SafeLoader,
        format_registry: FormatRegistry | None = None,
        jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
        include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
        allow_absolute_includes: bool = True,
        search_paths: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        allowed_roots: Iterable[str | os.PathLike[str] | IncludeRoot] | None = None,
        recursive_dispatch: bool = True,
        include_limits: IncludeLimits | UnsetType = UNSET,
        max_include_depth: int | UnsetType | None = UNSET,
        max_include_files: int | UnsetType | None = UNSET,
        max_file_bytes: int | UnsetType | None = UNSET,
        max_total_include_bytes: int | UnsetType | None = UNSET,
    ) -> None:
        """Capture the resolver, format registry, lookup roots, and include limits.

        ``search_paths`` supply additional lookup locations. Explicit
        ``allowed_roots`` replace the default root set derived from the source
        and search paths. ``include_resolver`` must implement the trusted local
        ``IncludeResolver`` protocol. ``yaml_loader`` may be one of PyYAML's
        ``SafeLoader``, ``FullLoader``, ``Loader``, or ``UnsafeLoader`` classes
        (or a subclass); custom constructors and resolvers apply to all
        documents loaded by this instance. ``include_limits`` supplies a reusable
        profile, and explicit ``max_*`` values override its matching fields.
        Omitted profiles capture the active process-wide defaults. Explicit
        ``None`` leaves one limit unbounded; invalid limits raise ``ValueError``.
        ``include_search`` accepts ``local-first`` (default), ``search-first``,
        ``local-only``, or ``search-only`` and is passed to every include request.
        It affects bare names only: explicit ``./`` and ``../`` paths require
        a source and never fall back to search paths. Allowed roots still apply
        to every resolved file. An unsupported policy raises ``ValueError``.
        ``allow_absolute_includes=False`` rejects absolute include names.
        ``format_registry`` is copied into a read-only snapshot. Its adapters
        are shared by reference and must be stateless and safe for concurrent
        calls. The default registry contains YAML, JSON-family, TOML, CSV, INI,
        and dotenv adapters. CSV is selected with ``!include-table``. The
        ``!include-text`` and ``!include-raw`` tags use the same resolver and
        budgets without parsing the selected source format. ``jsonpath_limits`` supplies
        an immutable per-selection policy for ``!include`` JSONPath selection.
        """
        validate_yaml_loader(yaml_loader)
        self.include_resolver = include_resolver
        self.yaml_loader = yaml_loader
        if type(jsonpath_limits) is not JsonPathLimits:
            raise TypeError("jsonpath_limits must be a JsonPathLimits profile")
        self.jsonpath_limits = jsonpath_limits
        self.format_registry = (format_registry if format_registry is not None else FormatRegistry()).snapshot()
        self.include_search: IncludeSearch = validate_include_search(include_search)
        self.allow_absolute_includes = bool(allow_absolute_includes)
        self.search_paths = tuple(search_paths or ())
        self.allowed_roots = tuple(allowed_roots) if allowed_roots is not None else None
        self.recursive_dispatch = recursive_dispatch
        self._include_limits = resolve_include_limits(
            max_include_depth,
            max_include_files,
            max_file_bytes,
            max_total_include_bytes,
            include_limits=include_limits,
        )

    @property
    def include_limits(self) -> IncludeLimits:
        """Return this loader's effective limits profile."""
        return self._include_limits

    @property
    def max_include_depth(self) -> int | None:
        """Return this loader's effective depth limit."""
        return self._include_limits.max_include_depth

    @property
    def max_include_files(self) -> int | None:
        """Return this loader's effective include count limit."""
        return self._include_limits.max_include_files

    @property
    def max_file_bytes(self) -> int | None:
        """Return this loader's effective per-file byte limit."""
        return self._include_limits.max_file_bytes

    @property
    def max_total_include_bytes(self) -> int | None:
        """Return this loader's effective total byte limit."""
        return self._include_limits.max_total_include_bytes

    @overload
    def load_file(
        self: YamlConfigLoader[YamlType],
        path: str | os.PathLike[str],
        *,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> YamlType: ...

    @overload
    def load_file(
        self: YamlConfigLoader[object],
        path: str | os.PathLike[str],
        *,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> object: ...

    def load_file(self, path: str | os.PathLike[str], *, loader_tag: str | UnsetType | None = UNSET) -> object:
        """Load a UTF-8 file, following its header unless ``loader_tag`` overrides it."""
        return load_yaml_file(
            path,
            search_paths=self.search_paths,
            loader_tag=loader_tag,
            allowed_roots=self.allowed_roots,
            include_resolver=self.include_resolver,
            yaml_loader=self.yaml_loader,
            format_registry=self.format_registry,
            jsonpath_limits=self.jsonpath_limits,
            include_search=self.include_search,
            allow_absolute_includes=self.allow_absolute_includes,
            recursive_dispatch=self.recursive_dispatch,
            include_limits=self.include_limits,
        )

    def load_file_all(
        self, path: str | os.PathLike[str], *, loader_tag: str | UnsetType | None = UNSET
    ) -> list[object]:
        """Read all documents using this instance's policy."""
        with open(path, encoding="utf-8") as stream:
            return self.load_stream_all(stream, loader_tag=loader_tag)

    def load_stream_all(
        self,
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> list[object]:
        """Read all documents with one shared include budget."""
        return load_yaml_all(
            stream,
            search_paths=self.search_paths,
            loader_tag=loader_tag,
            recursive_dispatch=self.recursive_dispatch,
            source_path=source_path,
            source=source,
            allowed_roots=self.allowed_roots,
            include_resolver=self.include_resolver,
            yaml_loader=self.yaml_loader,
            format_registry=self.format_registry,
            jsonpath_limits=self.jsonpath_limits,
            include_search=self.include_search,
            allow_absolute_includes=self.allow_absolute_includes,
            include_limits=self.include_limits,
        )

    @overload
    def load_stream(
        self: YamlConfigLoader[YamlType],
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> YamlType: ...

    @overload
    def load_stream(
        self: YamlConfigLoader[object],
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> object: ...

    def load_stream(
        self,
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
        loader_tag: str | UnsetType | None = UNSET,
    ) -> object:
        """Load a text stream with this instance's policy and header dispatch.

        Pass ``source_path`` for a filesystem stream or ``source`` for a
        resolver-defined identity. They cannot both be supplied.
        """
        return load_yaml_dispatch(
            stream,
            search_paths=self.search_paths,
            loader_tag=loader_tag,
            recursive_dispatch=self.recursive_dispatch,
            source_path=source_path,
            source=source,
            allowed_roots=self.allowed_roots,
            include_resolver=self.include_resolver,
            yaml_loader=self.yaml_loader,
            format_registry=self.format_registry,
            jsonpath_limits=self.jsonpath_limits,
            include_search=self.include_search,
            allow_absolute_includes=self.allow_absolute_includes,
            include_limits=self.include_limits,
        )

    @overload
    def load_include(
        self: YamlConfigLoader[YamlType],
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
    ) -> YamlType: ...

    @overload
    def load_include(
        self: YamlConfigLoader[object],
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
    ) -> object: ...

    def load_include(
        self,
        stream: TextIO,
        *,
        source_path: str | os.PathLike[str] | None = None,
        source: IncludeSource | None = None,
    ) -> object:
        """Load a text stream with include syntax enabled, even without a header.

        Pass ``source_path`` or ``source`` when relative includes need a base.
        """
        return load_yaml_compose(
            stream,
            search_paths=self.search_paths,
            recursive_dispatch=self.recursive_dispatch,
            source_path=source_path,
            source=source,
            allowed_roots=self.allowed_roots,
            include_resolver=self.include_resolver,
            yaml_loader=self.yaml_loader,
            format_registry=self.format_registry,
            jsonpath_limits=self.jsonpath_limits,
            include_search=self.include_search,
            allow_absolute_includes=self.allow_absolute_includes,
            include_limits=self.include_limits,
        )
