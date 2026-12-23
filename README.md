# yaml-compose

[Language specification](docs/sdc/README.md) · [Conformance cases](docs/sdc/conformance.md)

yaml-compose combines YAML documents using includes, mapping overlays and list insertion.

## Python implementation

Use Python 3.10 or later. Install the release from PyPI with

```shell
python -m pip install "yaml-compose>=0.1.2"
```

For a source checkout, run `python -m pip install .` from the repository root.
See the [changelog](CHANGELOG.md) for changes since [0.1.1](https://pypi.org/project/yaml-compose/0.1.1/).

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

## Copy a configuration and its dependencies

**Check contents before sharing.** Bundles contain entire sources, including secrets
that selectors or `!delete` leave out of the resolved data.

```python
from yaml_compose import bundle

entry = bundle("production.yaml", "dist/site")
archive = bundle("production.yaml", "dist/site.zip")
```

Use a new destination. Open `main.yaml` in the folder or extracted ZIP.
See [portable copies](docs/manifests.md#portable-copies) for options and verification.

## How composition works

- `<<` and `!!merge '<<'` perform shallow merge.
- Use `<<<` alone for recursive merge. The writer spells the same key `!deep-merge '<<<'`.
  The tag marks the operation and the scalar supplies the key. Use one merge key per mapping.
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

## Select and write

```yaml
service: !include {path: settings.json, json_pointer: /service}
names: !include {path: catalog.json, json_path: '$.items[*].name'}
events: !include {path: events.yaml, documents: all}
profiles: !include {sources: [base.yaml, {glob: 'profiles/*.yaml'}]}
```

JSON Pointer selects one value. JSONPath returns a list and runs in-process without
a timeout. Use trusted queries.

| Python task                             | Entry point                                              |
| --------------------------------------- | -------------------------------------------------------- |
| Read or write one document              | `load_yaml_file(path)` · `dump(value, path)`             |
| Read or write a stream                  | `load_yaml_file_all(path)` · `dump_all(documents, path)` |
| Keep an include in the output           | `dump({"base": Include("base.yaml")}, path)`             |
| Force composition for a headerless file | `load_yaml_file(path, loader_tag=COMPOSE_LOADER_TAG)`    |

Loading resolves references. Use [manifest markers](docs/manifests.md) to write them.

## Explore

- The [examples index](examples/README.md) lists runnable examples and expected results;
  [tests/test_examples.py](tests/test_examples.py) verifies those results.
- [Selectors, CSV tables, text lines and raw bytes](docs/formats.md#include-options-and-selection)
- [JSONPath filters and limits](docs/jsonpath.md)
- [Writing manifests, rebasing paths and reading streams](docs/manifests.md)
- [Included formats and custom adapters](docs/formats.md)
- [Worked loading examples](docs/examples.md)
- [Composition design notes](docs/design-notes.md)

## Development

Follow the [Python engineering policy](AGENTS.md). Install the development tools and run the repository checks.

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
