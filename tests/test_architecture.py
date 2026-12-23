"""Keep package dependencies visible and acyclic, including guarded imports."""

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


def _dependencies(source: Path) -> set[str]:
    dependencies: set[str] = set()
    tree = ast.parse(source.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            dependencies.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), "yaml_compose")
            if module == "yaml_compose":
                dependencies.update(f"{module}.{alias.name}" for alias in node.names)
            else:
                dependencies.add(module)
    return dependencies


def test_package_dependencies_are_acyclic(repo_root: Path) -> None:
    package = repo_root / "src" / "yaml_compose"
    modules = {
        "yaml_compose" if path.stem == "__init__" else f"yaml_compose.{path.stem}": path
        for path in package.glob("*.py")
    }
    graph: TopologicalSorter[str] = TopologicalSorter()
    for name, source in modules.items():
        imports = _dependencies(source)
        for dependency in imports:
            if dependency.startswith("yaml_compose.") and dependency not in modules:
                graph.add(name, "yaml_compose")
        graph.add(name, *imports.intersection(modules))
    graph.prepare()
