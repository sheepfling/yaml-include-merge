"""Symbolic names for yaml-compose YAML tags and header values.

Use these constants when generating YAML documents programmatically so the
application uses the same selectors as the loader.
"""

from typing import Final

__all__ = (
    "COMPOSE_LOADER_TAG",
    "DEEP_MERGE_KEY",
    "DEEP_MERGE_TAG",
    "DELETE_TAG",
    "INCLUDE_RAW_TAG",
    "INCLUDE_TABLE_TAG",
    "INCLUDE_TAG",
    "INCLUDE_TEXT_TAG",
    "LOADER_DIRECTIVE",
    "MERGE_KEY",
    "MERGE_TAG",
    "REPLACE_TAG",
    "SPREAD_TAG",
)

LOADER_DIRECTIVE: Final = "LOADER"
"""YAML header directive name used for loader selection."""

COMPOSE_LOADER_TAG: Final = "YamlCompose"
"""Value of ``%LOADER`` that opts a document into yaml-compose behavior."""

INCLUDE_TAG: Final = "!include"
"""Tag that loads one structured document, or an explicit YAML document list."""

INCLUDE_TABLE_TAG: Final = "!include-table"
"""Tag that loads a CSV source as ordered rows of strings."""

INCLUDE_RAW_TAG: Final = "!include-raw"
"""Tag that includes the exact bounded bytes from a source."""

INCLUDE_TEXT_TAG: Final = "!include-text"
"""Tag that includes a UTF-8 file as an unparsed string."""

DELETE_TAG: Final = "!delete"
"""Tag that removes an inherited mapping key."""

REPLACE_TAG: Final = "!replace"
"""Tag that replaces a mapping value during a deep merge."""

SPREAD_TAG: Final = "!spread"
"""Tag that inserts a single sequence source at its position in a list."""

MERGE_KEY: Final = "<<"
"""Mapping key for a shallow merge from an anchor or included file."""

DEEP_MERGE_KEY: Final = "<<<"
"""Mapping key for a recursive merge from an anchor or included file."""

DEEP_MERGE_TAG: Final = "!deep-merge"
"""Local tag for an explicit recursive merge key."""

MERGE_TAG: Final = "tag:yaml.org,2002:merge"
"""Canonical YAML tag assigned to the ``<<`` merge key."""
