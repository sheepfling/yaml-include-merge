"""Shared include errors retain identity and actionable budget diagnostics."""

from __future__ import annotations

import pickle
from io import StringIO

import pytest
import yaml

from yaml_compose import (
    IncludeRouteFrame,
    JsonPathLimitError,
    JsonPathLimits,
    MemoryIncludeResolver,
    MemoryRoot,
    _include_errors,
    get_include_route,
    loader,
)


def test_public_route_identity_and_legacy_pickle_reference_survive_internal_extraction() -> None:
    assert IncludeRouteFrame is loader.IncludeRouteFrame is _include_errors.IncludeRouteFrame
    assert get_include_route is loader.get_include_route is _include_errors.get_include_route
    frame = IncludeRouteFrame("source", 1, 2, "!include", "data.yaml", None)
    assert frame.__class__.__module__ == _include_errors.__name__
    # Reading an older pickle still finds the class through the loader alias.
    assert pickle.loads(b"cyaml_compose.loader\nIncludeRouteFrame\n.") is IncludeRouteFrame
    assert pickle.loads(pickle.dumps(frame)) == frame


@pytest.mark.parametrize(
    ("cause", "hint"),
    [
        (loader.JsonPathLimitError("input bytes", 1), True),
        (loader.JsonPathLimitError("matches", 1), True),
        (ValueError("JSONPath maximum matches (1) exceeded"), False),
        (ValueError("JSONPath evaluation failed: JSONPathSyntaxError: invalid query '$.maximum'"), False),
        (ValueError("JSONPath input object member names must be strings"), False),
    ],
)
def test_budget_hint_is_actionable_without_mislabeling_invalid_queries(
    monkeypatch: pytest.MonkeyPatch, cause: ValueError, hint: bool
) -> None:
    def fail(value: object, query: str, limits: JsonPathLimits) -> list[object]:
        raise cause

    monkeypatch.setattr(loader, "select_jsonpath", fail)
    root = MemoryRoot("budget-hints")
    with pytest.raises(yaml.YAMLError) as caught:
        loader.load_yaml_compose(
            StringIO("!include {path: data.yaml, json_path: '$'}"),
            allowed_roots=[root],
            include_resolver=MemoryIncludeResolver(root, {"data.yaml": "{}"}),
        )
    assert ("jsonpath_limits=JsonPathLimits.generous()" in str(caught.value)) is hint
    assert str(cause) in str(caught.value)
    assert caught.value.__cause__ is cause
    assert get_include_route(caught.value)[-1].requested_path == "data.yaml"


def test_limit_cause_identifies_the_resource_and_preserves_exception_behavior() -> None:
    root = MemoryRoot("limits")
    with pytest.raises(yaml.YAMLError) as caught:
        loader.load_yaml_compose(
            StringIO("!include {path: data.yaml, json_path: '$[*]'}"),
            allowed_roots=[root],
            include_resolver=MemoryIncludeResolver(root, {"data.yaml": "[1, 2]"}),
            jsonpath_limits=JsonPathLimits(max_matches=1),
        )
    cause = caught.value.__cause__
    assert isinstance(cause, JsonPathLimitError)
    assert (cause.resource, cause.maximum) == ("matches", 1)
    assert get_include_route(caught.value)[-1].requested_path == "data.yaml"
    assert cause.__traceback__ is not None
    assert str(pickle.loads(pickle.dumps(cause))) == str(cause)
