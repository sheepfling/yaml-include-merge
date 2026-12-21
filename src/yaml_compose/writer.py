"""Write YAML documents with explicit yaml-compose includes."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from os import PathLike
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

from yaml import MappingNode, Node, SafeDumper, ScalarNode
from yaml import dump as _yaml_dump

from ._include_specs import parse_include_spec, parse_many_include_spec
from .resolver import validate_include_name
from .tags import (
    COMPOSE_LOADER_TAG,
    DEEP_MERGE_KEY,
    INCLUDE_RAW_TAG,
    INCLUDE_TABLE_TAG,
    INCLUDE_TAG,
    INCLUDE_TEXT_TAG,
    LOADER_DIRECTIVE,
)

__all__ = ("Include", "IncludeRaw", "IncludeTable", "IncludeText", "dump", "dump_all")


def _require_relative_path(path: str, marker: str) -> None:
    if not path or PurePosixPath(path).is_absolute() or PureWindowsPath(path).anchor:
        raise ValueError(f"{marker} requires a nonempty relative path")
    validate_include_name(path)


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
            _require_relative_path(self.path, "Include")
        if isinstance(self.sources, str):
            raise ValueError("sources must be a sequence of entries, not a string")


@dataclass(frozen=True, slots=True)
class IncludeTable:
    """Mark a literal relative path to emit as a scalar `!include-table`."""

    path: str

    def __post_init__(self) -> None:
        """Reject empty paths, absolute paths, and Windows drive-relative paths."""
        _require_relative_path(self.path, "IncludeTable")


@dataclass(frozen=True, slots=True)
class IncludeText:
    """Include decoded text with optional one-based inclusive line bounds."""

    path: str
    _: KW_ONLY
    encoding: str | None = None
    lines: Mapping[str, int] | None = None

    def __post_init__(self) -> None:
        """Require a relative source."""
        _require_relative_path(self.path, "IncludeText")


@dataclass(frozen=True, slots=True)
class IncludeRaw:
    """Include bytes with an optional zero-based offset and byte count."""

    path: str
    _: KW_ONLY
    offset: int | None = None
    length: int | None = None

    def __post_init__(self) -> None:
        """Require a relative source."""
        _require_relative_path(self.path, "IncludeRaw")


class _ComposeDumper(SafeDumper):
    """Keep the include representers local to the compose writer."""


def _represent_options(dumper: SafeDumper, tag: str, path: str | None, **options: object) -> Node:
    fields: dict[str, object] = {}
    if path is not None:
        fields["path"] = path
    fields.update((key, value) for key, value in options.items() if value is not None)
    if path is not None and len(fields) == 1:
        return ScalarNode(tag, path)

    # Validate the exact nodes that will be emitted with the reader's inert grammar.
    node: MappingNode = dumper.represent_mapping(tag, fields)
    if "sources" in fields:
        for source in parse_many_include_spec(node).sources:
            _require_relative_path(source.path, "Include")
    else:
        parse_include_spec(node, tag=tag)
    return node


def _represent_include(dumper: SafeDumper, value: Include) -> Node:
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


def _represent_include_table(_dumper: SafeDumper, value: IncludeTable) -> ScalarNode:
    return ScalarNode(INCLUDE_TABLE_TAG, value.path)


def _represent_text(dumper: SafeDumper, value: IncludeText) -> Node:
    lines = None if value.lines is None else dict(value.lines)
    return _represent_options(dumper, INCLUDE_TEXT_TAG, value.path, encoding=value.encoding, lines=lines)


def _represent_raw(dumper: SafeDumper, value: IncludeRaw) -> Node:
    return _represent_options(dumper, INCLUDE_RAW_TAG, value.path, offset=value.offset, length=value.length)


def _represent_literal_string(dumper: SafeDumper, value: str) -> ScalarNode:
    node = dumper.represent_str(value)
    if value == DEEP_MERGE_KEY:
        node.style = "'"
    return node


_ComposeDumper.add_representer(str, _represent_literal_string)
_ComposeDumper.add_representer(Include, _represent_include)
_ComposeDumper.add_representer(IncludeTable, _represent_include_table)
_ComposeDumper.add_representer(IncludeText, _represent_text)
_ComposeDumper.add_representer(IncludeRaw, _represent_raw)


def dump(document: object, path: str | PathLike[str]) -> None:
    """Write one UTF-8 compose document, preserving literal include references."""
    dump_all((document,), path)


def dump_all(documents: Iterable[object], path: str | PathLike[str]) -> None:
    """Write one header and an explicit start per document, with independent anchors."""
    # Finish serialization before opening the destination, even for a failing iterator.
    parts: list[str] = []
    for document in documents:
        parts.append("---\n")
        parts.append(_yaml_dump(document, Dumper=_ComposeDumper, sort_keys=False, allow_unicode=True))
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        if parts:
            stream.write(f"%{LOADER_DIRECTIVE} {COMPOSE_LOADER_TAG}\n")
        stream.writelines(parts)
