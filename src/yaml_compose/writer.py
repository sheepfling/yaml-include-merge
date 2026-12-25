"""Write YAML documents with explicit yaml-compose includes."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field
from os import PathLike
from pathlib import Path
from typing import Literal, TypedDict, cast

import yaml
from yaml import MappingNode, Node, SafeDumper, ScalarNode, SequenceNode
from yaml.resolver import BaseResolver

from ._include_specs import (
    DocumentMode,
    LineRange,
    validate_byte_count,
    validate_documents,
    validate_selectors,
    validate_text_encoding,
)
from ._writer_paths import WriterPathMode, WriterPaths, validate_writer_path
from .tags import (
    COMPOSE_LOADER_TAG,
    DEEP_MERGE_KEY,
    DEEP_MERGE_TAG,
    INCLUDE_RAW_TAG,
    INCLUDE_TABLE_TAG,
    INCLUDE_TAG,
    INCLUDE_TEXT_TAG,
    LOADER_DIRECTIVE,
)

__all__ = (
    "DeepMerge",
    "DocumentMode",
    "Include",
    "IncludeRaw",
    "IncludeTable",
    "IncludeText",
    "LineRange",
    "WriterPathMode",
    "dump",
    "dump_all",
)


@dataclass(frozen=True, slots=True)
class DeepMerge:
    """Use as a mapping key to emit an explicit recursive merge directive."""


@dataclass(frozen=True, slots=True, eq=False)
class _Source(Mapping[str, str]):
    """Keep source lookup and equality compatible with the public mapping input."""

    kind: Literal["path", "glob"]
    value: str

    def __getitem__(self, key: str) -> str:
        if key != self.kind:
            raise KeyError(key)
        return self.value

    def __iter__(self) -> Iterator[str]:
        yield self.kind

    def __len__(self) -> int:
        return 1


def _source(entry: object) -> str | _Source:
    if isinstance(entry, str):
        return validate_writer_path(entry)
    if not isinstance(entry, Mapping):
        raise ValueError("each source must be a path or a mapping")
    options = cast(Mapping[object, object], entry)
    if len(options) != 1:
        raise ValueError("each source mapping must contain exactly one path or glob")
    kind, value = next(iter(options.items()))
    if kind not in ("path", "glob"):
        raise ValueError(f"unknown source option {kind!r}")
    return _Source(kind, validate_writer_path(value))


def _sources(entries: object) -> tuple[str | _Source, ...]:
    """Return validated source paths and source specifications in input order, preserving duplicates."""
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)) or not entries:
        raise ValueError("sources must be a non-empty sequence of entries")
    return tuple(_source(entry) for entry in cast(Sequence[object], entries))


@dataclass(frozen=True, slots=True)
class Include:
    """Emit a literal path or an ordered collection with optional selection."""

    path: str | None = None
    _: KW_ONLY
    sources: Sequence[str | Mapping[str, str]] | None = None
    documents: DocumentMode | None = None
    json_pointer: str | None = None
    json_path: str | None = None

    def __post_init__(self) -> None:
        """Snapshot sources and reject invalid options before writing."""
        if (self.path is None) == (self.sources is None):
            raise ValueError("Include requires exactly one of path or sources")
        if self.path is not None:
            validate_writer_path(self.path)
        if self.sources is not None:
            object.__setattr__(self, "sources", _sources(self.sources))
        if self.documents is not None:
            validate_documents(self.documents)
        validate_selectors(self.json_pointer, self.json_path)


@dataclass(frozen=True, slots=True)
class IncludeTable:
    """Mark a literal path to emit as a scalar `!include-table`."""

    path: str

    def __post_init__(self) -> None:
        """Require a local path."""
        validate_writer_path(self.path)


@dataclass(frozen=True, slots=True, init=False)
class IncludeText:
    """Include decoded text with optional one-based inclusive line bounds."""

    path: str
    encoding: str | None = field(default=None, kw_only=True)
    lines: LineRange | None = field(default=None, kw_only=True)

    # A generated initializer would require LineRange from callers or expose a weaker lines type.
    def __init__(
        self, path: str, *, encoding: str | None = None, lines: LineRange | Mapping[str, int] | None = None
    ) -> None:
        """Capture a validated range while accepting existing mapping inputs."""
        validate_writer_path(path)
        if encoding is not None:
            validate_text_encoding(encoding)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "encoding", encoding)
        object.__setattr__(self, "lines", _line_range(lines))


def _line_range(value: object) -> LineRange | None:
    """Snapshot the legacy mapping form without treating explicit nulls as omitted."""
    if value is None or isinstance(value, LineRange):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("lines must be a mapping")
    bounds = dict(cast(Mapping[str, int | None], value))
    for key, bound in bounds.items():
        if key not in ("start", "end"):
            raise ValueError(f"unknown lines option {key!r}")
        if bound is None:
            raise ValueError(f"lines.{key} must be a positive integer")
    return LineRange(start=bounds.get("start"), end=bounds.get("end"))


@dataclass(frozen=True, slots=True)
class IncludeRaw:
    """Include bytes with an optional zero-based offset and byte count."""

    path: str
    _: KW_ONLY
    offset: int | None = None
    length: int | None = None

    def __post_init__(self) -> None:
        """Require a local path."""
        validate_writer_path(self.path)
        if self.offset is not None:
            validate_byte_count(self.offset, name="offset")
        if self.length is not None:
            validate_byte_count(self.length, name="length")


class _ComposeDumper(SafeDumper):
    """Keep the include representers local to the compose writer."""

    paths: WriterPaths

    def serialize_node(self, node: Node, parent: Node | None, index: object) -> None:
        """Restrict DeepMerge to mapping keys before writing the destination."""
        if node.tag == DEEP_MERGE_TAG and (not isinstance(parent, MappingNode) or index is not None):
            raise ValueError("DeepMerge must be a mapping key")
        if isinstance(index, Node) and index.tag == DEEP_MERGE_TAG:
            sources = node.value if isinstance(node, SequenceNode) else [node]
            if not all(_can_supply_mapping(source) for source in sources):
                raise ValueError("DeepMerge requires mappings or includes capable of returning a mapping")
        super().serialize_node(node, parent, index)  # pyright: ignore[reportUnknownMemberType]


def _can_supply_mapping(node: Node) -> bool:
    """Reject known list results without opening any referenced file."""
    if node.tag != INCLUDE_TAG:
        return node.tag == BaseResolver.DEFAULT_MAPPING_TAG
    if isinstance(node, ScalarNode):
        return True
    if not isinstance(node, MappingNode) or any(key.value == "sources" for key, _ in node.value):
        return False
    options = {key.value: value.value for key, value in node.value}
    return "json_path" not in options and (options.get("documents") != "all" or bool(options.get("json_pointer")))


def _represent_deep_merge(_dumper: _ComposeDumper, _value: DeepMerge) -> ScalarNode:
    return ScalarNode(DEEP_MERGE_TAG, DEEP_MERGE_KEY, style="'")


def _represent_options(dumper: _ComposeDumper, tag: str, path: str | None, **options: object) -> Node:
    fields: dict[str, object] = {}
    if path is not None:
        path = dumper.paths.render(path)
        fields["path"] = path
    fields.update((key, value) for key, value in options.items() if value is not None)
    if path is not None and len(fields) == 1:
        return ScalarNode(tag, path)

    return dumper.represent_mapping(tag, fields)


def _represent_include(dumper: _ComposeDumper, value: Include) -> Node:
    sources: list[str | dict[str, str]] | None = None
    if value.sources is not None:
        sources = []
        for entry in value.sources:
            if isinstance(entry, str):
                sources.append(dumper.paths.render(entry))
            else:
                kind, path = next(iter(entry.items()))
                sources.append({kind: dumper.paths.render(path, glob=kind == "glob")})
    return _represent_options(
        dumper,
        INCLUDE_TAG,
        value.path,
        sources=sources,
        documents=value.documents,
        json_pointer=value.json_pointer,
        json_path=value.json_path,
    )


def _represent_include_table(dumper: _ComposeDumper, value: IncludeTable) -> ScalarNode:
    return ScalarNode(INCLUDE_TABLE_TAG, dumper.paths.render(value.path))


class _LineRangeData(TypedDict, total=False):
    start: int
    end: int


def _serialize_line_range(value: LineRange) -> _LineRangeData:
    data: _LineRangeData = {}
    if value.start is not None:
        data["start"] = value.start
    if value.end is not None:
        data["end"] = value.end
    return data


def _represent_text(dumper: _ComposeDumper, value: IncludeText) -> Node:
    lines = None if value.lines is None else _serialize_line_range(value.lines)
    return _represent_options(dumper, INCLUDE_TEXT_TAG, value.path, encoding=value.encoding, lines=lines)


def _represent_raw(dumper: _ComposeDumper, value: IncludeRaw) -> Node:
    return _represent_options(dumper, INCLUDE_RAW_TAG, value.path, offset=value.offset, length=value.length)


def _represent_literal_string(dumper: _ComposeDumper, value: str) -> ScalarNode:
    node = dumper.represent_str(value)
    if value == DEEP_MERGE_KEY:
        node.style = "'"
    return node


_ComposeDumper.add_representer(DeepMerge, _represent_deep_merge)
_ComposeDumper.add_representer(str, _represent_literal_string)
_ComposeDumper.add_representer(Include, _represent_include)
_ComposeDumper.add_representer(IncludeTable, _represent_include_table)
_ComposeDumper.add_representer(IncludeText, _represent_text)
_ComposeDumper.add_representer(IncludeRaw, _represent_raw)


def dump(
    document: object,
    path: str | PathLike[str],
    *,
    path_mode: WriterPathMode = "preserve",
    source_root: str | PathLike[str] | None = None,
) -> None:
    """Write one manifest using the include path policy described by dump_all."""
    dump_all((document,), path, path_mode=path_mode, source_root=source_root)


def dump_all(
    documents: Iterable[object],
    path: str | PathLike[str],
    *,
    path_mode: WriterPathMode = "preserve",
    source_root: str | PathLike[str] | None = None,
) -> None:
    """Preserve include spellings or emit relative or absolute filesystem paths.

    Conversion anchors relative inputs at source_root, defaulting to the output
    directory. No lookup, glob expansion or copying occurs.
    """
    destination = Path(path).absolute()

    class ManifestDumper(_ComposeDumper):
        paths = WriterPaths.for_output(path_mode, destination, source_root)

    # Finish serialization before opening the destination, even for a failing iterator.
    parts: list[str] = []
    for document in documents:
        parts.append("---\n")
        parts.append(yaml.dump(document, Dumper=ManifestDumper, sort_keys=False, allow_unicode=True))
    with destination.open("w", encoding="utf-8", newline="\n") as stream:
        if parts:
            stream.write(f"%{LOADER_DIRECTIVE} {COMPOSE_LOADER_TAG}\n")
        stream.writelines(parts)
