# Exercise private snapshot helpers.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, replace
from datetime import date
from typing import cast

import pytest

from yaml_compose import _jsonpath
from yaml_compose._jsonpath import DEFAULT_JSONPATH_LIMITS, JsonPathLimits, select_jsonpath


@pytest.mark.parametrize(
    "field",
    ["max_query_bytes", "max_input_bytes", "max_input_nodes", "max_input_depth", "max_matches", "max_output_bytes"],
)
@pytest.mark.parametrize("value", [None, True, False, 0, -1, 1.5, "3", float("inf"), float("nan")])
def test_integer_limits_require_positive_exact_integers(field: str, value: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        JsonPathLimits(**cast(dict[str, int], {field: value}))


def test_defaults_are_immutable_and_explicitly_bounded() -> None:
    assert JsonPathLimits() == DEFAULT_JSONPATH_LIMITS
    assert replace(DEFAULT_JSONPATH_LIMITS, max_matches=2).max_matches == 2
    with pytest.raises(FrozenInstanceError):
        DEFAULT_JSONPATH_LIMITS.max_matches = 2  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.parametrize("value", [None, {}, object()])
def test_profile_type_is_checked(value: object) -> None:
    with pytest.raises(TypeError, match="JsonPathLimits instance"):
        select_jsonpath({}, "$", cast(JsonPathLimits, value))


@pytest.mark.parametrize("query", [None, True, 1, "", "\ud800"])
def test_invalid_query_values_are_rejected_before_evaluation(query: object) -> None:
    with pytest.raises(ValueError, match="JSONPath query"):
        select_jsonpath({}, cast(str, query), DEFAULT_JSONPATH_LIMITS)


@pytest.mark.parametrize("query", ["$['abcdefgh']", "$['éé']"])
def test_query_limit_counts_utf8_bytes(query: str) -> None:
    with pytest.raises(ValueError, match="maximum query bytes"):
        select_jsonpath({}, query, JsonPathLimits(max_query_bytes=8))


class _StringSubclass(str):
    pass


class _ListSubclass(list[object]):
    pass


@pytest.mark.parametrize(
    "value",
    [
        (),
        {1, 2},
        b"value",
        date(2026, 1, 1),
        object(),
        _StringSubclass("value"),
        _ListSubclass(),
        {1: "value"},
        {None: "value"},
        {_StringSubclass("value"): 1},
        float("inf"),
        float("nan"),
        "\ud800",
    ],
)
def test_non_json_types_are_rejected_before_evaluation(value: object) -> None:
    with pytest.raises(ValueError, match="JSONPath input"):
        select_jsonpath(value, "$", DEFAULT_JSONPATH_LIMITS)


def test_snapshot_preserves_json_scalars_and_escapes() -> None:
    value = {"é": [None, True, False, 17, -4, 1.5, "null", '\n\\"']}
    encoded = _jsonpath._snapshot(value, DEFAULT_JSONPATH_LIMITS)
    assert encoded == json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def test_repeated_aliases_are_expanded_and_counted() -> None:
    shared: list[object] = [1]
    value = [shared, shared]
    assert _jsonpath._snapshot(value, JsonPathLimits(max_input_nodes=5)) == b"[[1],[1]]"
    with pytest.raises(ValueError, match="maximum input nodes"):
        _jsonpath._snapshot(value, JsonPathLimits(max_input_nodes=4))


def test_cycles_are_rejected_but_shared_empty_containers_are_allowed() -> None:
    value: list[object] = []
    assert _jsonpath._snapshot([value, value], DEFAULT_JSONPATH_LIMITS) == b"[[],[]]"
    value.append(value)
    with pytest.raises(ValueError, match="cyclic aliases"):
        select_jsonpath(value, "$", DEFAULT_JSONPATH_LIMITS)
    mapping: dict[str, object] = {}
    mapping["self"] = mapping
    with pytest.raises(ValueError, match="cyclic aliases"):
        select_jsonpath(mapping, "$", DEFAULT_JSONPATH_LIMITS)


def test_input_depth_boundary_and_iterative_validation() -> None:
    assert _jsonpath._snapshot([[0]], JsonPathLimits(max_input_depth=2)) == b"[[0]]"
    with pytest.raises(ValueError, match="maximum input depth"):
        _jsonpath._snapshot([[0]], JsonPathLimits(max_input_depth=1))
    nested: object = 0
    for _ in range(1100):
        nested = [nested]
    assert len(_jsonpath._snapshot(nested, JsonPathLimits(max_input_depth=1100))) == 2201


@pytest.mark.parametrize("value", ["abcdef", "é", {"abcdefgh": 0}, 10**30, [0, 0, 0]])
def test_serialized_input_bytes_are_bounded(value: object) -> None:
    with pytest.raises(ValueError, match="maximum input bytes"):
        _jsonpath._snapshot(value, JsonPathLimits(max_input_bytes=4))


def test_input_byte_boundary_is_inclusive() -> None:
    assert _jsonpath._snapshot([1], JsonPathLimits(max_input_bytes=3)) == b"[1]"
    with pytest.raises(ValueError, match="maximum input bytes"):
        _jsonpath._snapshot([1], JsonPathLimits(max_input_bytes=2))


def test_jsonpath_needs_no_child_process(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("unexpected subprocess")

    monkeypatch.setattr(subprocess, "Popen", fail)
    assert select_jsonpath({"a": 1}, "$.a", DEFAULT_JSONPATH_LIMITS) == [1]


@pytest.mark.parametrize("missing", ["jsonpath", "regex"])
def test_incomplete_installation_is_reported(missing: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", f"import sys; sys.modules[{missing!r}] = None; import yaml_compose"],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr and missing in result.stderr


def test_duplicate_matches_are_independent() -> None:
    values = select_jsonpath({"a": [1]}, "$['a','a']", DEFAULT_JSONPATH_LIMITS)
    assert values == [[1], [1]]
    assert values[0] is not values[1]


@pytest.mark.parametrize(
    ("value", "query", "expected"),
    [
        ({"a": [1, 2, 3]}, "$.a[*]", [1, 2, 3]),
        ({"a": 1}, "$['a','a']", [1, 1]),
        ({"a": 1}, "$.missing", []),
        ([1, 2, 3], "$[-1]", [3]),
        ([1, 2, 3], "$[::-1]", [3, 2, 1]),
        ([{"a": 1}, {"nested": {"a": 2}}], "$..a", [1, 2]),
        ([{"n": 1}, {"n": 3}], "$[?@.n >= 2]", [{"n": 3}]),
        ([{"n": True}, {"n": 1}], "$[?@.n == true]", [{"n": True}]),
        ([{"a": [1]}, {"a": [1, 2]}], "$[?length(@.a) == 2]", [{"a": [1, 2]}]),
        ([{"a": [1]}, {"a": [1, 2]}], "$[?count(@.a[*]) == 1]", [{"a": [1]}]),
        ([{"a": [1]}, {"a": [1, 2]}], "$[?value(@.a[*]) == 1]", [{"a": [1]}]),
        (["abc", "zabc"], '$[?match(@, "a.*")]', ["abc"]),
        (["abc", "zabc", "xyz"], '$[?search(@, "ab")]', ["abc", "zabc"]),
        ({"é": {"a b": 2}}, "$['é']['a b']", [2]),
        (None, "$", [None]),
        (True, "$", [True]),
        (17, "$", [17]),
        ("null", "$", ["null"]),
        ('{"a":1}', "$", ['{"a":1}']),
    ],
)
def test_real_rfc9535_engine(value: object, query: str, expected: list[object]) -> None:
    assert select_jsonpath(value, query, DEFAULT_JSONPATH_LIMITS) == expected


@pytest.mark.parametrize("query", ["a", "$.a + 1", "$[?@.a =~ /x/]", "$[?unknown(@)]", "$["])
def test_real_engine_rejects_invalid_or_nonstandard_queries(query: str) -> None:
    with pytest.raises(ValueError, match="JSONPath evaluation failed"):
        select_jsonpath({"a": 1}, query, DEFAULT_JSONPATH_LIMITS)


def test_real_engine_returns_independent_snapshot() -> None:
    original: dict[str, object] = {"a": [1]}
    result = select_jsonpath(original, "$", DEFAULT_JSONPATH_LIMITS)
    assert result == [original]
    assert result[0] is not original
    original["a"] = [2]
    assert result == [{"a": [1]}]


def test_real_engine_applies_result_limits() -> None:
    with pytest.raises(ValueError, match="maximum matches"):
        select_jsonpath([1, 2], "$[*]", JsonPathLimits(max_matches=1))
    with pytest.raises(ValueError, match="maximum output bytes"):
        select_jsonpath("abcdef", "$", JsonPathLimits(max_output_bytes=5))


def test_output_budget_includes_empty_result_list() -> None:
    assert select_jsonpath({}, "$.missing", JsonPathLimits(max_output_bytes=2)) == []
    with pytest.raises(ValueError, match="maximum output bytes"):
        select_jsonpath({}, "$.missing", JsonPathLimits(max_output_bytes=1))


def test_output_budget_includes_separators_and_escapes() -> None:
    size = len(json.dumps(["é", "é"], separators=(",", ":")))
    assert select_jsonpath(["é"], "$[0,0]", JsonPathLimits(max_output_bytes=size)) == ["é", "é"]
    with pytest.raises(ValueError, match="maximum output bytes"):
        select_jsonpath(["é"], "$[0,0]", JsonPathLimits(max_output_bytes=size - 1))
