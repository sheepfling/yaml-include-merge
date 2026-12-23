"""Validate inert, tag-specific include options before resolving a source.

Validation deliberately starts from YAML nodes, not constructed dictionaries.
This preserves duplicate options, source marks, and tags long enough to reject
invalid requests without executing custom constructors or opening includes.
A model validator over constructed values would not replace this boundary;
the dataclasses below represent its already-validated normalized output.
"""

from __future__ import annotations

import codecs
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from io import BytesIO, StringIO, TextIOWrapper
from typing import Literal, TypeAlias, get_args

from yaml import MappingNode, Node, ScalarNode, SequenceNode
from yaml.constructor import SafeConstructor
from yaml.resolver import BaseResolver

from ._selectors import validate_json_pointer
from .tags import INCLUDE_RAW_TAG, INCLUDE_TAG, INCLUDE_TEXT_TAG

_OptionName: TypeAlias = Literal[
    "path",
    "sources",
    "glob",
    "documents",
    "json_pointer",
    "json_path",
    "encoding",
    "lines",
    "start",
    "end",
    "offset",
    "length",
]
_DocumentMode: TypeAlias = Literal["single", "all"]
_DOCUMENT_MODES: tuple[str, ...] = get_args(_DocumentMode)
_SELECTOR_OPTIONS: frozenset[_OptionName] = frozenset(("json_pointer", "json_path"))


@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class LineRange(Mapping[str, int]):
    """One-based inclusive text range. Omit either bound to read to that edge."""

    start: int | None = None
    end: int | None = None

    def __post_init__(self) -> None:
        """Reject invalid bounds before reading or writing a manifest."""
        for name, bound in (("start", self.start), ("end", self.end)):
            if bound is not None and (type(bound) is not int or bound < 1):
                raise ValueError(f"lines.{name} must be a positive integer")
        if self.end is not None and self.start is not None and self.end < self.start:
            raise ValueError("lines.end must be greater than or equal to lines.start")

    def __iter__(self) -> Iterator[str]:
        """Preserve the supplied keys for mapping consumers and YAML output."""
        if self.start is not None:
            yield "start"
        if self.end is not None:
            yield "end"

    def __len__(self) -> int:
        """Count explicit bounds."""
        return int(self.start is not None) + int(self.end is not None)

    def __getitem__(self, key: str) -> int:
        """Return an explicitly supplied bound."""
        if key == "start" and self.start is not None:
            return self.start
        if key == "end" and self.end is not None:
            return self.end
        raise KeyError(key)

    def select(self, text: str) -> str:
        """Select physical lines while retaining CR, LF and CRLF terminators."""
        with StringIO(text, newline="") as stream:
            return "".join(stream.readlines()[(self.start or 1) - 1 : self.end])


def validate_text_encoding(encoding: object) -> None:
    """Require a text codec without running a binary transform."""
    if not isinstance(encoding, str) or not encoding:
        raise ValueError("encoding must be a non-empty string")
    try:
        # TextIOWrapper alone accepts "locale", which bytes.decode cannot resolve.
        codecs.lookup(encoding)
        with TextIOWrapper(BytesIO(), encoding=encoding):
            pass
    except (LookupError, TypeError, ValueError) as exc:
        raise ValueError(f"encoding {encoding!r} is not a supported text encoding") from exc


@dataclass(frozen=True, slots=True)
class IncludeSpec:
    """Normalized options for one literal source path and explicit selection."""

    path: str
    json_pointer: str | None = None
    json_path: str | None = None
    encoding: str = "utf-8"
    lines: LineRange | None = None
    offset: int = 0
    length: int | None = None
    all_documents: bool = False


def _mapping(
    node: Node, *, name: str, allowed: frozenset[_OptionName], tagged: bool = False
) -> dict[_OptionName, Node]:
    """Read option nodes without evaluating YAML tags, merges, or expressions."""
    if not isinstance(node, MappingNode) or (not tagged and node.tag != BaseResolver.DEFAULT_MAPPING_TAG):
        raise ValueError(f"{name} must be a mapping")
    result: dict[_OptionName, Node] = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or key.tag != BaseResolver.DEFAULT_SCALAR_TAG:
            raise ValueError(f"{name} option names must be plain strings; YAML merges are not supported")
        if key.value in result:
            raise ValueError(f"duplicate {name} option {key.value!r}")
        if key.value not in allowed:
            raise ValueError(f"unknown {name} option {key.value!r}")
        result[key.value] = value
    return result


def _string(node: Node, *, name: str, empty: bool = False) -> str:
    """Accept string scalar values without constructing custom YAML tags."""
    if not isinstance(node, ScalarNode) or node.tag != BaseResolver.DEFAULT_SCALAR_TAG:
        raise ValueError(f"{name} must be a string")
    if not empty and not node.value:
        raise ValueError(f"{name} must be a non-empty string")
    return node.value


def _integer(node: Node, *, name: str) -> int:
    """Decode a YAML integer without coercing strings or booleans."""
    if not isinstance(node, ScalarNode) or node.tag != "tag:yaml.org,2002:int":
        raise ValueError(f"{name} must be an integer")
    try:
        return SafeConstructor().construct_yaml_int(node)
    except (ValueError, IndexError) as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _byte_count(node: Node, *, name: str) -> int:
    """Read a non-negative byte offset or length."""
    value = _integer(node, name=name)
    validate_byte_count(value, name=name)
    return value


def validate_byte_count(value: object, *, name: str) -> None:
    """Reject booleans and negative byte bounds."""
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _all_documents(options: Mapping[_OptionName, Node]) -> bool:
    """Validate the shared, explicit YAML stream mode without constructing tags."""
    documents = _string(options["documents"], name="documents") if "documents" in options else "single"
    validate_documents(documents)
    return documents == "all"


def validate_documents(documents: str) -> None:
    if documents not in _DOCUMENT_MODES:
        raise ValueError("documents must be 'single' or 'all'")


@dataclass(frozen=True, slots=True)
class _JsonSelectors:
    json_pointer: str | None
    json_path: str | None


def _json_selectors(options: Mapping[_OptionName, Node]) -> _JsonSelectors:
    """Validate the same selector contract for single and collected sources."""
    pointer = _string(options["json_pointer"], name="json_pointer", empty=True) if "json_pointer" in options else None
    query = _string(options["json_path"], name="json_path") if "json_path" in options else None
    validate_selectors(pointer, query)
    return _JsonSelectors(json_pointer=pointer, json_path=query)


def validate_selectors(pointer: object, query: object) -> None:
    """Validate selector options without evaluating a query."""
    if pointer is not None and query is not None:
        raise ValueError("json_pointer and json_path are mutually exclusive")
    if pointer is not None:
        if not isinstance(pointer, str):
            raise ValueError("json_pointer must be a string")
        validate_json_pointer(pointer)
    if query is not None and (not isinstance(query, str) or not query):
        raise ValueError("json_path must be a non-empty string")


def parse_include_spec(node: Node, *, tag: str) -> IncludeSpec:
    """Validate inert mapping fields that are meaningful to the given include tag."""
    allowed: set[_OptionName] = {"path"}
    if tag == INCLUDE_TEXT_TAG:
        allowed.update(("encoding", "lines"))
    elif tag == INCLUDE_RAW_TAG:
        allowed.update(("offset", "length"))
    elif tag == INCLUDE_TAG:
        allowed.update(_SELECTOR_OPTIONS)
        allowed.add("documents")
    if not isinstance(node, MappingNode):
        raise ValueError(f"{tag} expects a scalar path or an options mapping")
    options = _mapping(node, name=tag, allowed=frozenset(allowed), tagged=True)
    if "path" not in options:
        raise ValueError(f"{tag} requires a path option")
    path = _string(options["path"], name=f"{tag} path")
    all_documents = _all_documents(options) if tag == INCLUDE_TAG else False

    if tag == INCLUDE_RAW_TAG:
        offset = _byte_count(options["offset"], name="offset") if "offset" in options else 0
        length = _byte_count(options["length"], name="length") if "length" in options else None
        return IncludeSpec(path, offset=offset, length=length)

    if tag == INCLUDE_TEXT_TAG:
        encoding = _string(options["encoding"], name="encoding") if "encoding" in options else "utf-8"
        validate_text_encoding(encoding)
        bounds = None
        if "lines" in options:
            lines = _mapping(options["lines"], name="lines", allowed=frozenset(("start", "end")))
            bounds = LineRange(
                start=_integer(lines["start"], name="lines.start") if "start" in lines else None,
                end=_integer(lines["end"], name="lines.end") if "end" in lines else None,
            )
        return IncludeSpec(path, encoding=encoding, lines=bounds)

    selectors = _json_selectors(options)
    return IncludeSpec(
        path,
        json_pointer=selectors.json_pointer,
        json_path=selectors.json_path,
        all_documents=all_documents,
    )


@dataclass(frozen=True, slots=True)
class ManySource:
    """One inert literal path or explicit filesystem pattern and its source mark."""

    path: str
    glob: bool
    node: Node


@dataclass(frozen=True, slots=True)
class ManyIncludeSpec:
    """Shared selection options applied once to each completed source result."""

    sources: tuple[ManySource, ...]
    all_documents: bool = False
    json_pointer: str | None = None
    json_path: str | None = None


def parse_many_include_spec(node: Node) -> ManyIncludeSpec:
    """Validate an object-only source collection without constructing custom tags."""
    options = _mapping(
        node,
        name=INCLUDE_TAG,
        allowed=frozenset[_OptionName](("path", "sources", "documents")) | _SELECTOR_OPTIONS,
        tagged=True,
    )
    if "path" in options or "sources" not in options:
        raise ValueError("!include requires exactly one of path or sources")
    paths = options["sources"]
    if not isinstance(paths, SequenceNode) or paths.tag != BaseResolver.DEFAULT_SEQUENCE_TAG:
        raise ValueError("sources must be a sequence of literal paths or explicit glob mappings")
    if not paths.value:
        raise ValueError("sources must be a non-empty sequence")
    sources: list[ManySource] = []
    for entry in paths.value:
        if isinstance(entry, MappingNode):
            source = _mapping(entry, name="source", allowed=frozenset(("path", "glob")))
            if len(source) != 1:
                raise ValueError("each source mapping must contain exactly one path or glob")
            key = next(iter(source))
            sources.append(ManySource(_string(source[key], name=key), key == "glob", source[key]))
        else:
            sources.append(ManySource(_string(entry, name="path"), False, entry))
    all_documents = _all_documents(options)
    selectors = _json_selectors(options)
    return ManyIncludeSpec(
        tuple(sources),
        all_documents,
        json_pointer=selectors.json_pointer,
        json_path=selectors.json_path,
    )
