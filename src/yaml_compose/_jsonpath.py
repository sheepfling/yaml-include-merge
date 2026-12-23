"""Bounded JSON snapshots and in-process evaluation for JSONPath support."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, fields
from io import BytesIO
from typing import Final, Literal, cast

# Import for availability only. The engine accepts a missing strict-mode regex dependency at startup.
import regex  # noqa: F401  # pyright: ignore[reportUnusedImport]
from jsonpath import JSONPathEnvironment

from ._compat import Self


class JsonPathLimitError(ValueError):
    """A JSONPath selection exceeded the given resource maximum.

    Inspect the chained cause of the YAML error for resource and maximum.
    """

    def __init__(
        self,
        resource: Literal["query bytes", "input bytes", "input nodes", "input depth", "matches", "output bytes"],
        maximum: int,
    ) -> None:
        """Record which bound stopped evaluation."""
        super().__init__(resource, maximum)
        self.resource: Final = resource
        self.maximum: Final = maximum

    def __str__(self) -> str:
        return f"JSONPath maximum {self.resource} ({self.maximum}) exceeded"


@dataclass(frozen=True, slots=True)
class JsonPathLimits:
    """Positive, finite bounds for each JSONPath selection.

    Input nodes count values, including the root and each expanded alias,
    but not object member names. Root depth is zero. Byte limits count ASCII
    JSON serialization, including escaping and punctuation; the query limit
    counts UTF-8 bytes. Output bytes include the enclosing result array.

    IncludeLimits bounds source reads and include traversal. These separate
    limits bound the parsed query input and generated matches: a small source
    can expand aliases or produce many repeated matches. They do not replace
    the source limits.

    Queries run in the caller without a deadline. Use trusted queries.
    """

    max_query_bytes: int = 16_384
    max_input_bytes: int = 8_388_608
    max_input_nodes: int = 100_000
    max_input_depth: int = 128
    max_matches: int = 10_000
    max_output_bytes: int = 8_388_608

    @classmethod
    def generous(cls) -> Self:
        """Return finite enlarged query budgets for trusted, larger inputs.

        This changes neither defaults nor the absence of a memory sandbox.
        Inspect the returned profile for its effective bounds.
        """
        return cls(
            max_query_bytes=64 * 1024,
            max_input_bytes=64 * 1024 * 1024,
            max_input_nodes=1_000_000,
            max_input_depth=256,
            max_matches=100_000,
            max_output_bytes=64 * 1024 * 1024,
        )

    def __post_init__(self) -> None:
        """Reject disabled, non-finite, boolean, and incorrectly typed limits."""
        for field in fields(JsonPathLimits):
            value: object = getattr(self, field.name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"JSONPath {field.name} must be a positive integer")


DEFAULT_JSONPATH_LIMITS: Final[JsonPathLimits] = JsonPathLimits()


@dataclass(slots=True, kw_only=True)
class _Frame:
    """Track one container without copying its children onto a work stack."""

    children: Iterator[tuple[object, object]]
    identity: int
    depth: int
    closing: bytes
    first: bool = True


def _append(output: BytesIO, data: bytes, maximum: int) -> None:
    """Append only data that fits the serialized input budget."""
    if output.tell() + len(data) > maximum:
        raise JsonPathLimitError("input bytes", maximum)
    output.write(data)


def _scalar(value: object, maximum: int) -> bytes:
    """Encode an already type-checked scalar without coercing Python objects."""
    if type(value) is str:
        string = value
        if len(string) > maximum:
            raise JsonPathLimitError("input bytes", maximum)
        try:
            string.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError("JSONPath input strings must contain valid Unicode scalar values") from exc
    if type(value) is int and value.bit_length() > maximum * 4:
        raise JsonPathLimitError("input bytes", maximum)
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (ValueError, OverflowError) as exc:
        raise ValueError("JSONPath input contains a non-finite or unrepresentable JSON number") from exc


def _snapshot(value: object, limits: JsonPathLimits) -> bytes:
    """Validate and serialize a JSON tree iteratively, expanding bounded aliases."""
    output = BytesIO()
    stack: list[_Frame] = []
    active: set[int] = set()
    nodes = 0
    depth = 0
    current = value
    while True:
        nodes += 1
        if nodes > limits.max_input_nodes:
            raise JsonPathLimitError("input nodes", limits.max_input_nodes)
        if depth > limits.max_input_depth:
            raise JsonPathLimitError("input depth", limits.max_input_depth)
        kind = type(current)
        if kind in (dict, list):
            identity = id(current)
            if identity in active:
                raise ValueError("JSONPath input must not contain cyclic aliases")
            active.add(identity)
            if kind is dict:
                mapping = cast(dict[object, object], current)
                children: Iterator[tuple[object, object]] = iter(mapping.items())
                opening, closing = b"{", b"}"
            else:
                sequence = cast(list[object], current)
                children = ((None, item) for item in sequence)
                opening, closing = b"[", b"]"
            stack.append(_Frame(children=children, identity=identity, depth=depth, closing=closing))
            _append(output, opening, limits.max_input_bytes)
        elif current is None or kind in (str, bool, int, float):
            _append(output, _scalar(current, limits.max_input_bytes), limits.max_input_bytes)
        else:
            raise ValueError(f"JSONPath input must use JSON types; found {kind.__name__}")

        while stack:
            frame = stack[-1]
            try:
                key, current = next(frame.children)
            except StopIteration:
                stack.pop()
                active.remove(frame.identity)
                _append(output, frame.closing, limits.max_input_bytes)
                continue
            if not frame.first:
                _append(output, b",", limits.max_input_bytes)
            frame.first = False
            if frame.closing == b"}":
                if type(key) is not str:
                    raise ValueError("JSONPath input object member names must be strings")
                _append(output, _scalar(key, limits.max_input_bytes), limits.max_input_bytes)
                _append(output, b":", limits.max_input_bytes)
            depth = frame.depth + 1
            break
        else:
            return output.getvalue()


def _evaluate(query: str, document: str, max_matches: int, max_output_bytes: int) -> bytes:
    """Evaluate a query and serialize its complete, size-limited nodelist."""
    compiled = JSONPathEnvironment(strict=True).compile(query)
    output = BytesIO()
    encoder = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":"))

    def append(chunk: bytes) -> None:
        """Enforce the budget before retaining another output chunk."""
        if output.tell() + len(chunk) > max_output_bytes:
            raise JsonPathLimitError("output bytes", max_output_bytes)
        output.write(chunk)

    append(b"[")
    # Pass JSON text, not a decoded scalar string: the engine interprets str
    # input as JSON data and would otherwise decode scalar values a second time.
    for index, match in enumerate(compiled.finditer(document)):
        if index >= max_matches:
            raise JsonPathLimitError("matches", max_matches)
        if index:
            append(b",")
        for chunk in encoder.iterencode(match.obj):
            append(chunk.encode("ascii"))
    append(b"]")
    return output.getvalue()


def select_jsonpath(value: object, query: str, limits: JsonPathLimits) -> list[object]:
    """Return an RFC 9535 nodelist as an independent JSON snapshot.

    Duplicate matches and their order are preserved. Only exact builtin JSON
    types are accepted; tuples, YAML sets, timestamps, non-string object keys,
    non-finite numbers, custom subclasses, and cyclic aliases are rejected.
    The strict engine runs in-process without a timeout. Invalid queries
    and exceeded limits raise ``ValueError``.
    """
    if type(limits) is not JsonPathLimits:
        raise TypeError("jsonpath_limits must be a JsonPathLimits instance")
    if type(query) is not str or not query:
        raise ValueError("JSONPath query must be a non-empty string")
    if len(query) > limits.max_query_bytes:
        raise JsonPathLimitError("query bytes", limits.max_query_bytes)
    try:
        query_bytes = query.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("JSONPath query must be valid UTF-8") from exc
    if len(query_bytes) > limits.max_query_bytes:
        raise JsonPathLimitError("query bytes", limits.max_query_bytes)
    document = _snapshot(value, limits)
    try:
        encoded = _evaluate(query, document.decode("ascii"), limits.max_matches, limits.max_output_bytes)
        return cast(list[object], json.loads(encoded))
    except ValueError:
        raise
    except Exception as exc:
        # Normalize backend exceptions for the loader's include diagnostics.
        raise ValueError(f"JSONPath evaluation failed: {type(exc).__name__}: {str(exc)[:512]}") from exc
