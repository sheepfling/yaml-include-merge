"""Run this repository's CI checks locally and in GitHub Actions."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

from scripts import repository_root

PYTHON_PATHS = ("src", "examples", "scripts", "tests")
_Mode: TypeAlias = Literal["all", "python", "tests", "quality"]


def _rumdl_command() -> str:
    """Find rumdl in the active Python environment, including Windows Scripts."""
    environment_path = os.pathsep.join((str(Path(sys.executable).parent), os.environ.get("PATH", "")))
    executable = shutil.which("rumdl", path=environment_path)
    if executable is not None:
        return executable
    for name in ("rumdl.exe", "rumdl"):
        sibling = Path(sys.executable).with_name(name)
        if sibling.exists():
            return str(sibling)
    raise FileNotFoundError(
        'rumdl is not installed; install development dependencies with `python -m pip install -e ".[dev]"`'
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _Check:
    name: str
    command: tuple[str, ...]


def _commands(
    python: str,
    rumdl: str,
    *,
    mode: _Mode,
    fix: bool,
) -> list[_Check]:
    """Return the ordered CI commands selected for this run."""
    python_checks = [
        _Check(name="compile", command=(python, "-m", "compileall", "-q", *PYTHON_PATHS)),
        _Check(name="Ruff lint", command=(python, "-m", "ruff", "check", *PYTHON_PATHS)),
        _Check(name="Ruff format check", command=(python, "-m", "ruff", "format", "--check", *PYTHON_PATHS)),
        _Check(name="Pyright", command=(python, "-m", "scripts.check_pyright")),
    ]
    tests = [
        _Check(
            name="pytest coverage",
            command=(
                python,
                "-m",
                "pytest",
                "--cov=yaml_compose",
                "--cov-report=term-missing",
                "--cov-fail-under=80",
            ),
        )
    ]
    repository_checks = [
        _Check(name="rumdl", command=(rumdl, "check", ".")),
        _Check(name="mdrepo", command=(python, "-m", "mdrepo", "check", ".", "--format", "github")),
        _Check(
            name="pre-commit configuration",
            command=(python, "-m", "pre_commit", "validate-config", ".pre-commit-config.yaml"),
        ),
        _Check(name="pre-commit hooks", command=(python, "-m", "pre_commit", "run", "--all-files")),
        _Check(name="package build and validation", command=(python, "-m", "scripts.check_build")),
    ]
    fixes: list[_Check] = (
        [
            _Check(name="Ruff fixes", command=(python, "-m", "ruff", "check", "--fix", *PYTHON_PATHS)),
            _Check(name="Ruff format", command=(python, "-m", "ruff", "format", *PYTHON_PATHS)),
        ]
        if fix
        else []
    )
    if fix and mode in ("all", "quality"):
        fixes.extend(
            [
                _Check(name="Markdown fixes", command=(rumdl, "check", "--fix", ".")),
                _Check(name="Markdown repository fixes", command=(python, "-m", "mdrepo", "fix", ".")),
            ]
        )
    if mode == "tests":
        return tests
    if mode == "python":
        return [*fixes, *python_checks, *tests]
    if mode == "quality":
        return [*fixes, *python_checks, *repository_checks]
    return [*fixes, *python_checks, *tests, *repository_checks]


def _run(root: Path, command: tuple[str, ...], environment: dict[str, str]) -> int:
    """Run one command from the repository root and return its exit code."""
    print("$", " ".join(command), flush=True)
    try:
        result = subprocess.run(command, cwd=root, env=environment, check=False)
    except OSError as error:
        print(f"CI command could not start: {error}", file=sys.stderr)
        return 1
    if result.returncode:
        print(f"CI command failed with exit code {result.returncode}", file=sys.stderr)
    return result.returncode


def main(argv: Sequence[str] | None = None) -> int:
    """Run all checks locally, or one check group as selected by hosted CI."""
    parser = argparse.ArgumentParser(
        description="Run the same checks locally and in GitHub Actions.",
        epilog=(
            "By default this runs tests and quality checks. --fix applies Ruff, rumdl, "
            "and mdrepo safe fixes before checking."
        ),
    )
    selected = parser.add_mutually_exclusive_group()
    selected.add_argument(
        "--python-only",
        action="store_true",
        help="run tests, coverage, compilation, Ruff, and type checks for this Python version",
    )
    selected.add_argument("--tests-only", action="store_true", help="run only tests and coverage")
    selected.add_argument("--quality-only", action="store_true", help="run only quality checks")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="apply safe Ruff, rumdl, and mdrepo fixes before quality checks",
    )
    args = parser.parse_args(argv)
    if args.fix and args.tests_only:
        parser.error("--fix cannot be combined with --tests-only")

    mode: _Mode
    if args.tests_only:
        mode = "tests"
    elif args.python_only:
        mode = "python"
    elif args.quality_only:
        mode = "quality"
    else:
        mode = "all"
    python = sys.executable
    command_path = os.pathsep.join((str(Path(python).parent), os.environ.get("PATH", "")))
    try:
        rumdl = _rumdl_command() if mode in ("all", "quality") else "rumdl"
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 1

    root = repository_root()
    build_root = (root / "build" / "local-checks").resolve()
    if not build_root.is_relative_to(root):
        raise ValueError("local check output must stay inside the repository")
    build_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="run-", dir=build_root) as temporary:
        environment = os.environ.copy()
        environment.update(
            {
                "PATH": command_path,
                "PRE_COMMIT_HOME": str(root / ".pre-commit-cache"),
                "TEMP": temporary,
                "TMP": temporary,
                "TMPDIR": temporary,
            }
        )
        commands = _commands(python, rumdl, mode=mode, fix=args.fix)
        for check in commands:
            result = _run(root, check.command, environment)
            if result:
                print(f"Failed check: {check.name}", file=sys.stderr)
                return result

    print("All CI checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
