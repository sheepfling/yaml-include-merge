"""Write YAML documents with explicit yaml-compose includes."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field
from os import PathLike
from pathlib import Path
from typing import Literal, cast

import yaml
from yaml import MappingNode, Node, SafeDumper, ScalarNode, SequenceNode
from yaml.resolver import BaseResolver

from ._include_specs import LineRange, parse_include_spec, parse_many_include_spec, validate_text_encoding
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


@dataclass(frozen=True, slots=True)
class Include:
    """Emit a literal path or an ordered collection with optional selection."""

    path: str | None = None
    _: KW_ONLY
    sources: Sequence[str | Mapping[str, str]] | None = None
    documents: Literal["single", "all"] | None = None
    json_pointer: str | None = None
    json_path: str | None = None

    def __post_init__(self) -> None:
        """Require exactly one source form."""
        if (self.path is None) == (self.sources is None):
            raise ValueError("Include requires exactly one of path or sources")
        if self.path is not None:
            validate_writer_path(self.path)
        if isinstance(self.sources, str):
            raise ValueError("sources must be a sequence of entries, not a string")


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

    def __init__(self, path: str, *, encoding: str | None = None, lines: Mapping[str, int] | None = None) -> None:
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
    spec = parse_include_spec(node, tag=INCLUDE_TAG)
    return spec.json_path is None and (not spec.all_documents or bool(spec.json_pointer))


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

    # IncludeText already owns an immutable, validated range and encoding.
    node: MappingNode = dumper.represent_mapping(tag, fields)
    if "sources" in fields:
        for source in parse_many_include_spec(node).sources:
            source.node.value = dumper.paths.render(source.path, glob=source.glob)
    elif tag != INCLUDE_TEXT_TAG:
        parse_include_spec(node, tag=tag)
    return node


def _represent_include(dumper: _ComposeDumper, value: Include) -> Node:
    sources = None
    if value.sources is not None:
        sources = [entry if isinstance(entry, str) else dict(entry) for entry in value.sources]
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


def _represent_text(dumper: _ComposeDumper, value: IncludeText) -> Node:
    lines = None if value.lines is None else dict(value.lines)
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
