"""Bounds for included files and the defaults used by new loaders.

``DEFAULT_INCLUDE_LIMITS`` is the documented baseline. The active process-wide
value starts with that immutable profile, which applications can inspect with
``get_default_include_limits`` and replace with ``set_default_include_limits``.
A top-level load captures one limits snapshot; changing the default does not
change an existing loader.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace

from ._compat import Self
from ._unset import UNSET, UnsetType

__all__ = (
    "DEFAULT_INCLUDE_LIMITS",
    "IncludeBudget",
    "IncludeLimits",
    "get_default_include_limits",
    "resolve_include_limits",
    "set_default_include_limits",
)


def _resolve_limit(value: int | UnsetType | None, default: int | None) -> int | None:
    """Resolve an omitted override; the resulting profile validates its fields."""
    return default if isinstance(value, UnsetType) else value


_DEFAULT_MAX_INCLUDE_DEPTH = 32
_DEFAULT_MAX_INCLUDE_FILES = 1024
_DEFAULT_MAX_FILE_BYTES = 8_388_608
_DEFAULT_MAX_TOTAL_INCLUDE_BYTES = 67_108_864


@dataclass(frozen=True, slots=True)
class IncludeLimits:
    """Immutable, optional non-negative limits applied to files reached through include tags.

    The top-level YAML input is not byte-limited. Each new top-level load starts
    a fresh count. A non-negative integer enforces a bound; zero forbids any
    use of that resource; ``None`` leaves that resource unbounded. Booleans,
    negative numbers, and other values raise ``ValueError``.
    ``UNSET`` is reserved for omitted function arguments, not profile fields.

    These are package policy choices for configuration composition, not YAML
    specification limits. File and byte counts include repeated reads of the
    same source, including reads for spread and replacement values.
    They bound input content, not the size of the constructed Python object graph.

    Attributes:
        max_include_depth: Maximum nested include levels, or ``None``.
        max_include_files: Maximum include operations per top-level load,
            counting repeated loads of the same source, or ``None``.
        max_file_bytes: Maximum encoded bytes read from one included file, or ``None``.
        max_total_include_bytes: Maximum encoded bytes read across all includes,
            or ``None``.
        max_glob_steps: Maximum source-setup and directory/pattern states plus
            directory entries examined across all globs, or ``None``. This
            setting is available through the profile, not a keyword override.

    """

    max_include_depth: int | None = _DEFAULT_MAX_INCLUDE_DEPTH
    max_include_files: int | None = _DEFAULT_MAX_INCLUDE_FILES
    max_file_bytes: int | None = _DEFAULT_MAX_FILE_BYTES
    max_total_include_bytes: int | None = _DEFAULT_MAX_TOTAL_INCLUDE_BYTES
    max_glob_steps: int | None = 100_000

    @classmethod
    def generous(cls) -> Self:
        """Return finite enlarged budgets for trusted, larger configurations.

        Defaults and process-wide settings are unchanged. The profile allows
        64 include levels, 8192 reads, 64 MiB per file, 512 MiB total, and
        one million glob steps. It does not bound constructed-object memory.
        """
        return cls(
            max_include_depth=64,
            max_include_files=8192,
            max_file_bytes=64 * 1024 * 1024,
            max_total_include_bytes=512 * 1024 * 1024,
            max_glob_steps=1_000_000,
        )

    def __post_init__(self) -> None:
        """Reject invalid bounds before a limits profile can be used."""
        for bound in fields(IncludeLimits):
            value: object = getattr(self, bound.name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("include limits must be non-negative integers or None")


DEFAULT_INCLUDE_LIMITS: IncludeLimits = IncludeLimits()
_configured_default_limits = DEFAULT_INCLUDE_LIMITS


def get_default_include_limits() -> IncludeLimits:
    """Return the active defaults for new top-level loads and loader instances.

    The active profile is immutable. Use
    ``dataclasses.replace`` and ``set_default_include_limits`` to change active
    defaults.
    """
    return _configured_default_limits


def _require_limits(value: object) -> IncludeLimits:
    if not isinstance(value, IncludeLimits):
        raise TypeError("include_limits must be an IncludeLimits instance")
    return value


@dataclass(slots=True, kw_only=True, eq=False)
class IncludeBudget:
    """Track resource use across the documents and nested reads of one load.

    Pass an immutable limits profile or omit it to capture the active defaults.
    Start a fresh budget for each independent load. Reusing a budget accumulates
    the file, byte and glob counts. Each budget has its own identity and must
    only be used by one traversal at a time.

    Attributes:
        limits: Immutable configuration used for this traversal.
        glob_steps: Filesystem traversal steps charged so far.
        include_files: Completed include reads, including repeated reads.
        include_bytes: Total bytes charged across those reads.
        current_depth: Active include depth, including any seeded stack.
    """

    limits: IncludeLimits = field(default_factory=get_default_include_limits)
    glob_steps: int = field(default=0, init=False)
    include_files: int = field(default=0, init=False)
    include_bytes: int = field(default=0, init=False)
    current_depth: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        """Require an IncludeLimits profile before reading any files."""
        _require_limits(self.limits)


def set_default_include_limits(limits: IncludeLimits) -> None:
    """Replace the process-wide defaults for future loads and loader instances.

    Pass an ``IncludeLimits`` instance, usually at application startup. Existing
    ``YamlConfigLoader`` instances and in-progress loads keep their captured
    limits. Per-call ``max_*`` arguments still override individual fields;
    passing ``None`` explicitly disables one bound.
    Pass ``DEFAULT_INCLUDE_LIMITS`` to restore the package baseline. A value
    of another type raises ``TypeError``.
    """
    if type(limits) is not IncludeLimits:
        raise TypeError("limits must be an IncludeLimits instance")
    global _configured_default_limits
    _configured_default_limits = limits


def resolve_include_limits(
    max_include_depth: int | UnsetType | None,
    max_include_files: int | UnsetType | None,
    max_file_bytes: int | UnsetType | None,
    max_total_include_bytes: int | UnsetType | None,
    *,
    include_limits: IncludeLimits | UnsetType = UNSET,
) -> IncludeLimits:
    """Combine a reusable profile and individual overrides into one snapshot.

    An omitted profile uses the current process-wide default. Omitted field
    overrides keep the profile value; explicit ``None`` removes that bound.
    The returned limits profile is one snapshot, so later default changes
    cannot alter an in-progress load. Invalid bounds raise ``ValueError`` and
    an invalid profile raises ``TypeError``.
    """
    defaults = get_default_include_limits() if include_limits is UNSET else _require_limits(include_limits)
    if all(value is UNSET for value in (max_include_depth, max_include_files, max_file_bytes, max_total_include_bytes)):
        return defaults
    return replace(
        defaults,
        max_include_depth=_resolve_limit(max_include_depth, defaults.max_include_depth),
        max_include_files=_resolve_limit(max_include_files, defaults.max_include_files),
        max_file_bytes=_resolve_limit(max_file_bytes, defaults.max_file_bytes),
        max_total_include_bytes=_resolve_limit(max_total_include_bytes, defaults.max_total_include_bytes),
    )
