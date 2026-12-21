# yaml-compose

**Compose configuration with YAML.**

`yaml-compose` lets YAML files share defaults and describe how values combine. It adds
explicit include and overlay operations while keeping the result as ordinary Python data.

## Getting started

[Version 0.1.1 on PyPI](https://pypi.org/project/yaml-compose/0.1.1/) supports scalar includes
and configuration overlays. This checkout targets **0.1.2 (unreleased)**. The manifest writer,
include options, JSON Pointer, JSONPath and multi-document YAML includes described below
require this checkout. See the [changelog](CHANGELOG.md) for details.

To try the 0.1.2 changes, install from this checkout:

```shell
python -m pip install .
```

Python 3.10 or later is required.

Create a base configuration:

```yaml
# base.yaml
service:
  host: localhost
  port: 8080
  labels: [internal]
  token: development-token

logging:
  level: info
```

Then compose it with environment-specific values:

```yaml
# production.yaml
%LOADER YamlCompose
---
<<<: !include base.yaml

service:
  host: api.example.test
  labels: [production, metrics]
  token: !delete
```

Load it with the usual Python call:

```python
from yaml_compose import load_yaml_file

config = load_yaml_file("production.yaml")
```

The included port and logging settings are retained, local values override the base, and
`token` is removed. The `%LOADER YamlCompose` header opts this file into composition;
ordinary YAML files can still be loaded as ordinary YAML.

## How composition works

- `<<` performs PyYAML's familiar shallow mapping merge; `<<<` recursively merges mappings.
- Explicit local keys override inherited values. When several sources are listed, earlier
  sources take precedence over later ones.
- Lists replace inherited lists. Use `!spread` to insert items from a sequence where they
  belong.
- `!delete` removes an inherited key. `null` keeps the key with a null value.
- `!replace` replaces an inherited mapping instead of merging it; `!replace {}` clears it.

These are `yaml-compose` operations, not YAML-standard merge directives. YAML provides
application-specific tag syntax, but it does not define these tags or the `<<<` key. The
package-specific header uses YAML directive syntax; other YAML tools do not apply these
composition rules.

See [worked examples](docs/examples.md) for merge precedence, nested includes, spreads,
replacement, deletion, and list behavior. The [design notes](docs/design-notes.md) explain
how the composition rules relate to YAML and PyYAML.

## Select with JSONPath

For filters, wildcards, slices, and multiple results, the default installation includes JSONPath. Use
an explicit value selector:

```yaml
enabled: !include {path: catalog.json, json_path: '$.items[?@.enabled == true]'}
```

`json_path` always returns a list, even with zero or one match. JSONPath and JSON Pointer
are mutually exclusive options on `!include`, separate from the literal path. See
[JSONPath selection](docs/jsonpath.md) for strict syntax, supported values, resource limits,
dependency and subprocess requirements.

## Include other files

Use `!include` for structured data. The resolved filename selects the parser; YAML remains
the composition layer, so included mappings can participate in the same merge operations.

| Tag              | Input                                | Result                              |
| ---------------- | ------------------------------------ | ----------------------------------- |
| `!include`       | YAML, JSON-family, TOML, INI, dotenv | Native Python value                 |
| `!include-table` | CSV or registered table adapter      | Rows of strings; first row included |
| `!include-text`  | Text (UTF-8 by default)              | Exact decoded string                |
| `!include-raw`   | Any file                             | Exact bytes                         |

JSON5 is optional; install `yaml-compose[json5]` to use it. JSON Lines and NDJSON produce
ordered lists of records. CSV needs no Python setup and does not infer headers or convert
cell values. Custom table adapters, such as a caller-supplied TSV parser, can also use
`!include-table`; no other table formats are guessed. TOML date and time values remain Python
`date`, `time`, or `datetime` objects.
Raw includes return bytes, which need explicit conversion before JSON serialization.

Every single-source tag also accepts an options mapping with a literal `path`. Select part of a structured
include with plain JSON Pointer, for example:

```yaml
array: !include {path: hardware.yaml, json_pointer: /arrays/kbr}
<<<: !include {path: defaults.yaml, json_pointer: /service}
notes: !include-text {path: notes.txt, lines: {start: 2, end: 4}}
header: !include-raw {path: payload.bin, offset: 0, length: 16}
```

Scalar paths stay literal, including `#` and `%`: `!include "config#blue.yaml"` names that file.
Paths and selectors are never split or percent-decoded. JSON Pointer uses `~0` and `~1` escapes,
not a leading `#`. Selection happens after complete reading/parsing and before composition;
missing pointer paths are errors, and resource limits still cover the whole source. See
[include options and selection](docs/formats.md#include-options-and-selection) for every tag's fields.

For parser details and the format adapter API, see the [included formats guide](docs/formats.md).
The [worked format examples](docs/examples.md#include-json-and-toml-sources) cover JSON,
TOML, JSONC, JSON5, JSON Lines, NDJSON, and CSV. See the [INI, dotenv, and text examples](docs/examples.md#ini-dotenv-and-text-includes)
for string, text, and raw includes.

Use `!include {path: bundle.yaml, documents: all}` to include every document in a YAML stream as a list.
The result is always a document list, even for an empty source or a single document.
`!include {documents: all, path: bundle.yaml, json_pointer: /1/settings}` selects `settings` from the second document.
`!include {documents: all, path: bundle.yaml, json_path: '$[1:3]'}` selects the second and third documents.
The document-list root is retained even for a single document, so indexing and slicing stay consistent.
Scalar `!include` and the default `documents: single` keep single-document behavior.
See [YAML streams](docs/formats.md#yaml-document-streams).

For a complete runnable example with source files and exact expected output, see the
[object-form selection showcase](docs/examples.md#select-values-with-object-options).

## Collect several files

Use `!include` with a nonempty `sources` list for ordered structured sources. Supply exactly
one of `path` or `sources`. Patterns expand
only in explicit `glob` entries; ordinary strings and `path` entries remain literal:

```yaml
configs: !include
  sources: [base.yaml, {path: 'special#blue.yaml'}, {glob: 'profiles/*.yaml'}]
  json_pointer: /service
```

The result has one item per file, without flattening arrays. Each glob is sorted, duplicate
entries are retained, and a no-match glob is an error. Selectors apply per file. Optional
`documents: all` makes each file a YAML document list before selection. Glob traversal has
its own shared limit and does not bypass allowed roots. See
[collecting files](docs/formats.md#collect-several-structured-files) for search order, symlinks,
result shapes, and `IncludeLimits.max_glob_steps`.

## Write a manifest from Python

Use an explicit marker for literal relative includes; ordinary strings remain ordinary YAML values.

```python
from yaml_compose import Include, dump

dump({"base": Include("base.yaml"), "label": "base.yaml"}, "manifest.yaml")
```

```yaml
%LOADER YamlCompose
---
base: !include 'base.yaml'
label: base.yaml
```

Use `IncludeTable` to emit `!include-table` explicitly for a CSV table. The writer does not infer tags from extensions:

```python
from yaml_compose import Include, IncludeTable, dump

dump({"settings": Include("settings.json"), "rows": IncludeTable("data.csv")}, "manifest.yaml")
```

The writer emits one UTF-8 document using PyYAML's safe dumper. It does not read or resolve the referenced files.
Relative includes are resolved by the loader when the manifest is read. This is not a round-trip editor:
comments, formatting, and structured include options are outside this writer's scope.

## Loading and include boundaries

`load_yaml_file` handles both ordinary YAML and documents opted into composition. Use
`load_yaml_compose` when you want to explicitly select composition. For repeated loads or
shared policies, configure a `YamlConfigLoader` once. The default parser uses PyYAML's
`SafeLoader`; applications can provide a trusted custom loader for their own YAML tags.
The optional LibYAML C extension is not required; the default uses the Python loader.

Filesystem includes resolve relative to the file containing the reference. The default
resolver is local-only; it does not fetch URLs. Resolved files must stay within allowed roots,
and configurable limits bound include depth, file count, per-file size, and total included
bytes. The same checks apply to YAML, structured formats, text, raw bytes, and CSV tables.
Applications can supply an `IncludeResolver` for their own trusted sources; see the
[format and adapter guide](docs/formats.md) and [in-memory example](examples/in_memory_config.py).

Loading returns values, not an editable YAML syntax tree: comments, formatting, and per-key
source provenance are not retained. PyYAML's scalar resolution rules remain in effect, and
explicit duplicate mapping keys are rejected.
Mappings use Python key equality, so typed keys such as `true` and `1` can collide across
overlay sources; see the [documented example and string-key alternative](docs/design-notes.md#python-mapping-key-equality).

When a nested include fails, the original PyYAML exception type and leaf mark are preserved.
The error prints the route from the root include site to the failing source. Call
`get_include_route(error)` for a typed tuple of `IncludeRouteFrame` values; each frame has the
including source, one-based line and column, tag, requested path, and resolved source when
available.

## Explore

- The [examples index](examples/README.md) lists runnable examples and expected results;
  [tests/test_examples.py](tests/test_examples.py) verifies those results.
- [Included formats and custom adapters](docs/formats.md)
- [Worked loading examples](docs/examples.md)
- [Composition design notes](docs/design-notes.md)

## Development

Install the development tools and run the repository checks:

```shell
python -m pip install -e ".[dev]"
python -m scripts.ci
```

The package supports Python 3.10 and later. The [examples tests](tests/test_examples.py)
check the documented results.

## License and release notes

`yaml-compose` is distributed under the [MIT license](LICENSE). See the
[changelog](CHANGELOG.md) for release notes and the [release guide](docs/releasing.md)
for the publishing process.
