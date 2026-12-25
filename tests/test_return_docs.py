"""Check the mechanical part of the structured return documentation policy."""

import ast
from pathlib import Path


def test_structured_returns_have_docstrings() -> None:
    root = Path(__file__).resolve().parents[1]
    collections = {"dict", "Mapping", "MutableMapping", "list", "Sequence", "tuple", "set", "frozenset", "YamlDict"}
    missing: list[str] = []
    for directory in ("src", "scripts", "examples"):
        for path in sorted((root / directory).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.returns is None:
                    continue
                if (ast.get_docstring(node) or "").strip():
                    continue
                for part in ast.walk(node.returns):
                    match part:
                        case ast.Name(id=name) | ast.Attribute(attr=name) if name in collections:
                            missing.append(f"{path.relative_to(root)}:{node.lineno} {node.name}")
                            break
                        case _:
                            pass
    assert not missing, "Document the meaning of each structured return in a docstring:\n" + "\n".join(missing)
