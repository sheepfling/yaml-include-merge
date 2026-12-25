# Changelog

## 0.1.4 (unreleased)

- Clarify how YAML mapping keys relate to merged values, how include roots are deduplicated
  and when repeated sources are preserved. Loading and writing behavior is unchanged.
- Add a check for missing docstrings on functions that return common collection types,
  including private helpers.

## 0.1.3 (2026-12-24)

Use the new [text selection example](examples/select_lines.py) to try both migration changes.

### Breaking changes

- `IncludeLimits` is immutable. Replace field assignments with
  `limits = dataclasses.replace(limits, max_include_files=100)` and pass the result to a new loader.
- `IncludeText.lines` now returns a `LineRange` or `None`. Read `.start` and `.end` instead of indexing
  the marker's bounds. Mapping inputs and the YAML representation remain supported.

### Other changes

- Required parsers load when importing `yaml_compose`. JSON5 remains optional.
  Selecting JSON5 without its extra reports the error at the include site.
- Pass `budget=IncludeBudget(limits=profile)` to `IncludeLoader` or omit it for a fresh budget.
  Nested includes share its counters. Read the immutable profile through `loader.budget.limits`.
- Import `DocumentMode` and `YamlDict` from `yaml_compose` for document selection and YAML mappings.
- Remove the unused private `_budget` keyword from `load_yaml_dispatch`. Use `include_limits`
  to configure a load.
- Use `LineRange(start=2, end=4)` with `IncludeText` for one-based, inclusive lines.
  The marker rejects invalid ranges and unsupported text encodings at construction.
- `Include` snapshots its sources. Invalid source forms, selector options and `IncludeRaw`
  byte ranges now raise `ValueError` at construction.
- Inspect `JsonPathLimitError.resource` and `.maximum` on the chained cause of a YAML
  error to identify which JSONPath limit stopped selection.

## 0.1.2 (2026-12-22)

Select data from included files, read and write multi-document YAML, and copy a
configuration with its dependencies to a folder or ZIP archive.

### Composition and selection

- Use `!include` with a literal `path` or ordered `sources`, including explicit filesystem
  globs. Each file contributes one result. Duplicates are retained and unmatched globs fail.
  The shared `max_glob_steps` budget limits traversal.
- Select one value with `json_pointer` or a list of matches with `json_path`. Both apply
  after validating each complete source. Scalar paths keep literal `#` and `%` characters.
- Use `documents: all` for a YAML document list, including empty and single-document
  streams. A selector addresses the whole list. Single-document defaults are unchanged.
- Select inclusive text lines and encoding with `!include-text`, or byte offset and length
  with `!include-raw`. File budgets still cover the whole source.
- Use `!deep-merge '<<<'` as the explicit spelling of `<<<`. Quoted string keys remain literal.

### Reading, writing and distribution

- Read whole streams with `load_yaml_all`, `load_yaml_file_all` or the matching
  `YamlConfigLoader` methods. Documents share one include budget and keep separate anchors.
- Write manifests with `dump` and `dump_all` using `Include`, `IncludeText`, `IncludeRaw`,
  `IncludeTable` and `DeepMerge()`. Preserve paths or convert them to relative or absolute
  paths with `path_mode` and `source_root`.
- Copy a configuration and its filesystem dependencies with `bundle()`.
  Open `main.yaml` in the folder or extracted ZIP. Inspect bundles before sharing them.
  They retain complete sources, including secrets omitted by selectors or `!delete`.
- Add a [language specification draft](docs/sdc/README.md) and
  [language-neutral conformance cases](docs/sdc/conformance.md).

### Compatibility

- The default installation now requires `python-jsonpath[strict]`. JSONPath runs in-process
  with input and result limits. Use trusted queries because there is no query timeout.
- Unexpected tags on merge source lists now raise an error. Use a standard YAML sequence.

## 0.1.1 (2026-10-28)

Published the [wheel and source distribution on PyPI](https://pypi.org/project/yaml-compose/0.1.1/#files)
from the [v0.1.1 release line](https://github.com/sheepfling/yaml-include-merge/tree/v0.1.1).

- Extend includes with strict JSON, JSONC, optional JSON5, JSONL/NDJSON, TOML, INI,
  dotenv, and CSV table inputs. The per-loader format registry also supports custom
  adapters, while YAML remains the composition language.
- Add `!include-table` for CSV rows of strings, `!include-text` for UTF-8 text, and
  `!include-raw` for exact bytes.
- Preserve nested include routes in errors and support Python 3.10 through 3.15.

## 0.1.0

Initial release of `yaml-compose`, a PyYAML adapter for composing configuration files.

- Safe YAML loading by default, with duplicate explicit mapping keys rejected and
  application-selected PyYAML loaders supported.
- File includes with nested relative resolution, allowed roots, cycle checks, configurable
  search precedence, and injectable filesystem or in-memory resolvers.
- Shallow `<<` merges and recursive `<<<` overlays. Local keys win; earlier sources in
  a merge sequence take precedence over later sources.
- `!delete` removes inherited keys, `!replace` replaces a mapping, and `!spread` inserts
  anchored or included sequence items at their declared position.
- In-memory mapping overlays and list spreads work without search paths or allowed roots;
  `!include` checks for an allowed root when it is used.
- Reusable include-limit profiles, configurable library defaults, per-load overrides,
  and `None` for individual unbounded resources. Profiles can be adjusted for later loads;
  each load captures its own limits snapshot. Default budgets allow 32 include levels,
  1,024 reads, 8 MiB per file, and 64 MiB total.
- Typed public APIs, runnable examples, and tests on Python 3.10–3.15 on Linux and Windows.
- MIT licensing, credited to `sheepfling`.
