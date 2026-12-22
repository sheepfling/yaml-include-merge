"""Public modules declare exports and keep internal imports private."""

import ast
import importlib
from pathlib import Path

import pytest

import yaml_compose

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
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            assert node.name in exports


def test_private_imports_are_aliased_unless_publicly_exported() -> None:
    for source in _PACKAGE.glob("*.py"):
        for node in ast.parse(source.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ImportFrom) and node.level and (node.module or "").startswith("_"):
                for symbol in node.names:
                    name = symbol.asname or symbol.name
                    assert name.startswith("_") or name in yaml_compose.__all__, (source.name, name)
