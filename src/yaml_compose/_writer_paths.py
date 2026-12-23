"""Lexical path conversion for one manifest write."""

import os
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Literal, TypeAlias, get_args

from ._compat import Self
from .resolver import validate_include_name

WriterPathMode: TypeAlias = Literal["preserve", "relative", "absolute"]


def validate_writer_path(name: object) -> str:
    """Allow relative and native absolute paths, excluding ambiguous drive names."""
    if not isinstance(name, str):
        raise ValueError("expected a string path")
    if PureWindowsPath(name).anchor and not Path(name).is_absolute():
        raise ValueError("expected a relative path or native absolute path")
    validate_include_name(name, allow_absolute=True)
    return name


@dataclass(frozen=True, slots=True, kw_only=True)
class WriterPaths:
    """Keep conversion policy local to one dump, including all its documents."""

    mode: WriterPathMode
    destination: Path
    origin: Path

    @classmethod
    def for_output(
        cls, mode: WriterPathMode, path: str | os.PathLike[str], source_root: str | os.PathLike[str] | None
    ) -> Self:
        """Capture both directories before consuming a document iterator."""
        if mode not in get_args(WriterPathMode):
            raise ValueError("path_mode must be 'preserve', 'relative' or 'absolute'")
        if source_root is not None and mode != "preserve":
            validate_writer_path(os.fspath(source_root))
        destination = Path(os.path.abspath(path)).parent
        origin = destination if source_root is None or mode == "preserve" else Path(os.path.abspath(source_root))
        return cls(mode=mode, destination=destination, origin=origin)

    def render(self, name: str, *, glob: bool = False) -> str:
        """Rebase only the fixed prefix, retaining wildcard segments verbatim."""
        if self.mode == "preserve":
            return name
        path = Path(name)
        pattern: tuple[str, ...] = ()
        if glob:
            for i, part in enumerate(path.parts):
                if any(ch in part for ch in "*?["):
                    pattern = path.parts[i:]
                    if ".." in pattern:
                        raise ValueError("parent traversal after a glob wildcard is not supported")
                    path = Path(*path.parts[:i])
                    break

        target = self.origin / path
        if self.mode == "relative":
            prefix = Path(os.path.relpath(target, self.destination))
        else:
            prefix = Path(os.path.normpath(target))
        if glob and any(ch in prefix.as_posix() for ch in "*?["):
            raise ValueError("rebasing would introduce glob metacharacters into the fixed prefix")
        result = prefix.joinpath(*pattern).as_posix()
        if self.mode == "relative" and result != ".." and not result.startswith("../"):
            result = "./" + result
        return result
