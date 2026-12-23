"""Consumers can name the types in public APIs through supported imports."""

import ast
import importlib
import inspect
import sys
import typing
from collections.abc import Hashable, Iterator
from io import StringIO
from pathlib import Path
from typing import Any, cast, get_args, get_origin, get_type_hints

import pytest
from yaml.constructor import ConstructorError

import yaml_compose
from yaml_compose import (
    DocumentMode,
    Include,
    IncludeBudget,
    IncludeLimits,
    IncludeLoader,
    MemoryIncludeResolver,
    MemoryRoot,
    YamlDict,
    YamlType,
    load_yaml_dispatch,
)

_PACKAGE = Path(yaml_compose.__file__).parent
_PUBLIC = [*sorted(_PACKAGE.glob("[a-z]*.py")), _PACKAGE / "__init__.py"]


@pytest.mark.parametrize("source", _PUBLIC, ids=[p.stem for p in _PUBLIC])
def test_public_module_exports(source: Path) -> None:
    module = yaml_compose if source.stem == "__init__" else importlib.import_module(f"yaml_compose.{source.stem}")
    exports: tuple[str, ...] = module.__all__
    assert len(set(exports)) == len(exports)
    for name in exports:
        assert not name.startswith("_")
        assert hasattr(module, name)
    tree = ast.parse(source.read_text(encoding="utf-8"))
    assert ast.get_docstring(tree)
    imports = (ast.Import, ast.ImportFrom)
    declaration = next(
        node
        for node in tree.body[1:]
        if not isinstance(node, imports)
        and not (isinstance(node, ast.Try) and all(isinstance(item, imports) for item in node.body))
    )
    assert isinstance(declaration, ast.Assign)
    assert len(declaration.targets) == 1 and isinstance(declaration.targets[0], ast.Name)
    assert declaration.targets[0].id == "__all__"
    assert ast.literal_eval(declaration.value) == exports
    for name, annotation in get_type_hints(module).items():
        if annotation is typing.TypeAlias and not name.startswith("_"):
            assert name in exports
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            assert node.name in exports


def _public_annotations(value: object) -> Iterator[object]:
    if inspect.isclass(value):
        for field, hint in get_type_hints(value).items():
            if not field.startswith("_"):
                yield hint
        for name, member in vars(value).items():
            if name.startswith("_") and name not in {"__init__", "__new__"}:
                continue
            if isinstance(member, property):
                member = member.fget
            elif isinstance(member, (staticmethod, classmethod)):
                member = cast(Any, member).__func__
            if inspect.isfunction(member) and member.__module__ == value.__module__:
                yield from _public_annotations(member)
    elif inspect.isfunction(value):
        yield from get_type_hints(value).values()
        if sys.version_info >= (3, 11):
            for overload in typing.get_overloads(value):
                yield from get_type_hints(overload).values()
    else:
        yield value  # Includes aliases such as IncludeRoot and YamlType.


def _package_types(annotation: object) -> Iterator[type]:
    # Callable[[A, B], R] stores its parameter types in a list.
    if isinstance(annotation, list):
        for parameter in cast(list[object], annotation):
            yield from _package_types(parameter)
        return
    origin = get_origin(annotation) or annotation
    if inspect.isclass(origin) and origin.__module__.startswith("yaml_compose."):
        yield origin
    for arg in get_args(annotation):
        yield from _package_types(arg)


def test_public_types_have_supported_imports() -> None:
    exports: dict[int, object] = {}
    for path in _PUBLIC:
        module = yaml_compose if path.stem == "__init__" else importlib.import_module(f"yaml_compose.{path.stem}")
        for name in module.__all__:
            value = getattr(module, name)
            exports[id(value)] = value
    for value in exports.values():
        for annotation in _public_annotations(value):
            for cls in _package_types(annotation):
                assert id(cls) in exports, (value, cls)


def test_public_reexports_preserve_identity() -> None:
    for path in _PUBLIC:
        if path.stem == "__init__":
            continue
        module = importlib.import_module(f"yaml_compose.{path.stem}")
        for name in set(module.__all__).intersection(yaml_compose.__all__):
            assert getattr(module, name) is getattr(yaml_compose, name), (module, name)


def test_public_loader_signatures() -> None:
    assert "_budget" not in inspect.signature(load_yaml_dispatch).parameters
    assert inspect.get_annotations(IncludeLoader.construct_mapping, eval_str=True)["return"] is YamlDict
    assert YamlDict == dict[Hashable, object]
    assert YamlDict in get_args(YamlType)
    assert get_type_hints(IncludeLoader)["budget"] is IncludeBudget
    assert get_type_hints(IncludeLoader.__init__)["budget"] == IncludeBudget | None
    assert get_type_hints(Include)["documents"] == DocumentMode | None


def test_budget_identity_and_default_isolation() -> None:
    first = IncludeBudget()
    second = IncludeBudget()
    assert first is not second
    assert first.limits is second.limits
    first.include_files += 1
    assert second.include_files == 0


def test_include_loader_default_budget() -> None:
    loader = IncludeLoader(
        StringIO("key: 1"), current_file=None, search_paths=(), allowed_roots=(), recursive_dispatch=True, load_stack=()
    )
    try:
        assert loader.budget.limits is yaml_compose.get_default_include_limits()
        assert loader.get_single_data() == {"key": 1}
    finally:
        loader.dispose()  # pyright: ignore[reportUnknownMemberType]


def test_include_loader_reuses_limits_and_shares_nested_counts() -> None:
    root = MemoryRoot("public")
    resolver = MemoryIncludeResolver(root, {"a.yaml": "!include b.yaml", "b.yaml": "ok"})
    limits = IncludeLimits(max_include_files=1)
    budget = IncludeBudget(limits=limits)
    loader = IncludeLoader(
        StringIO("!include a.yaml"),
        current_file=None,
        search_paths=[root],
        allowed_roots=[root],
        recursive_dispatch=True,
        load_stack=(),
        include_resolver=resolver,
        budget=budget,
    )
    try:
        assert loader.budget is budget
        assert budget.limits is limits
        with pytest.raises(ConstructorError, match="maximum include count"):
            loader.get_single_data()
        assert budget.include_files == 1
        assert budget.include_bytes == len(b"!include b.yaml")
        assert budget.current_depth == 0
    finally:
        loader.dispose()  # pyright: ignore[reportUnknownMemberType]
