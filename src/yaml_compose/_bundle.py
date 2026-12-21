"""Build a self-contained filesystem snapshot from an actual compose load."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
from io import StringIO
from os import PathLike
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import cast
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml

from ._bundle_tree import BundleTree
from ._jsonpath import DEFAULT_JSONPATH_LIMITS, JsonPathLimits
from ._search import DEFAULT_INCLUDE_SEARCH, IncludeSearch
from ._unset import UNSET, UnsetType
from .limits import IncludeLimits, resolve_include_limits
from .loader import _dispatch_stream, load_yaml_file_all  # pyright: ignore[reportPrivateUsage]
from .tags import COMPOSE_LOADER_TAG


def _same_values(left: object, right: object, seen: set[tuple[int, int]]) -> bool:
    """Verify resolved types and contents without repeatedly expanding aliases."""
    if type(left) is not type(right):
        return False
    pair = id(left), id(right)
    if pair in seen:
        return True
    seen.add(pair)
    if isinstance(left, list):
        a, b = cast(list[object], left), cast(list[object], right)
        return len(a) == len(b) and all(_same_values(x, y, seen) for x, y in zip(a, b, strict=True))
    if isinstance(left, dict):
        first, second = cast(dict[object, object], left), cast(dict[object, object], right)
        return len(first) == len(second) and all(
            _same_values(k, key, seen) and _same_values(v, value, seen)
            for (k, v), (key, value) in zip(first.items(), second.items(), strict=True)
        )
    if isinstance(left, float) and isinstance(right, float):
        return left.hex() == right.hex()
    return left == right


def _archive(stage: Path, names: Iterable[Path], output: Path) -> None:
    """Finish compression in staging and publish exclusively, without host metadata."""
    temporary = stage.parent / "bundle.zip"
    with ZipFile(temporary, "x") as archive:
        for name in names:
            member = ZipInfo(name.as_posix())
            member.compress_type = ZIP_DEFLATED
            with (stage / name).open("rb") as source, archive.open(member, "w") as target:
                copyfileobj(source, target)
    with temporary.open("rb") as stream:
        destination = output.open("xb")
        try:
            with destination:
                copyfileobj(stream, destination)
        except BaseException:
            output.unlink(missing_ok=True)
            raise


def bundle(
    source: str | PathLike[str],
    destination: str | PathLike[str],
    *,
    compose: bool = False,
    search_paths: Iterable[str | PathLike[str]] = (),
    allowed_roots: Iterable[str | PathLike[str]] | None = None,
    include_search: IncludeSearch = DEFAULT_INCLUDE_SEARCH,
    allow_absolute_includes: bool = True,
    include_limits: IncludeLimits | UnsetType = UNSET,
    jsonpath_limits: JsonPathLimits = DEFAULT_JSONPATH_LIMITS,
) -> Path:
    """Copy an entire YAML stream and its filesystem dependencies into a new directory or ZIP.

    A .zip destination returns the archive path. Otherwise return the new main.yaml.
    Force composition with compose=True for a headerless root. All source bytes are
    included even when a selector reads only part of a file. Existing targets fail.
    """
    root = Path(source).resolve(strict=True)
    output = Path(destination).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"bundle destination already exists: {output}")
    limits = resolve_include_limits(UNSET, UNSET, UNSET, UNSET, include_limits=include_limits)
    content = root.read_bytes()
    tree = BundleTree(root, content)
    expected = _dispatch_stream(
        StringIO(content.decode("utf-8"), newline=None),
        source_path=root,
        all_documents=True,
        capture=tree,
        loader_tag=COMPOSE_LOADER_TAG if compose else UNSET,
        search_paths=search_paths,
        allowed_roots=allowed_roots,
        include_search=include_search,
        allow_absolute_includes=allow_absolute_includes,
        include_limits=limits,
        jsonpath_limits=jsonpath_limits,
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".yaml-compose-") as temp:
        stage = Path(temp) / "bundle"
        stage.mkdir(mode=0o700)
        tree.write(stage, compose=compose)
        actual = load_yaml_file_all(
            stage / "main.yaml",
            allowed_roots=[stage],
            allow_absolute_includes=False,
            include_limits=limits,
            jsonpath_limits=jsonpath_limits,
        )
        if not _same_values(expected, actual, set()):
            raise ValueError("bundle verification failed: resolved values changed")
        if output.suffix.lower() == ".zip":
            _archive(stage, tree.names.values(), output)
            return output
        stage.rename(output)
    return output / "main.yaml"


def main(argv: Sequence[str] | None = None) -> int:
    """Create a folder or ZIP from a YAML file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="root YAML file")
    parser.add_argument("destination", type=Path, help="new directory or .zip archive")
    parser.add_argument("--compose", action="store_true", help="enable composition for a headerless root")
    parser.add_argument("--search-path", type=Path, action="append", default=[], help="additional lookup directory")
    parser.add_argument("--allowed-root", type=Path, action="append", help="replace default roots (repeatable)")
    parser.add_argument(
        "--include-search",
        choices=["local-first", "search-first", "local-only", "search-only"],
        default=DEFAULT_INCLUDE_SEARCH,
    )
    parser.add_argument("--no-absolute-includes", action="store_true", help="reject absolute input references")
    args = parser.parse_args(argv)
    try:
        result = bundle(
            args.source,
            args.destination,
            compose=args.compose,
            search_paths=args.search_path,
            allowed_roots=args.allowed_root,
            include_search=args.include_search,
            allow_absolute_includes=not args.no_absolute_includes,
        )
    except (OSError, ValueError, yaml.YAMLError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(result)
    return 0
