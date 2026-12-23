# yaml-compose

[Language specification](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/sdc/README.md) · [Conformance cases](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/sdc/conformance.md)

Combine YAML files, override nested settings and select data from other files.
The Python package can also write these references and bundle their dependencies.

## Python implementation

Install `yaml-compose` on Python 3.10 or later. Import it as `yaml_compose`.

```shell
python -m pip install yaml-compose
```

### Try it from Python

Run this in an empty directory. It writes two files and prints the merged settings.

```python
from yaml_compose import DeepMerge, Include, dump, load_yaml_file

dump({"service": {"host": "localhost", "port": 8080}}, "base.yaml")
dump({DeepMerge(): Include("base.yaml"), "service": {"port": 443}}, "production.yaml")

print(load_yaml_file("production.yaml"))
# {'service': {'host': 'localhost', 'port': 443}}
```

`Include` writes a reference. Each load reads the current base file. To save a standalone
snapshot, pass the resolved value to `dump` instead.

### Start with handwritten YAML

Save these three files together. Includes resolve relative to the file containing them.

```yaml
# base.yaml
service:
  host: localhost
  port: 8080
  labels: [internal]
  token: development-token
steps: [legacy]
```

```yaml
# extra_steps.yaml
- lint
- test
```

```yaml
# production.yaml
%LOADER YamlCompose
---
<<<: !include ./base.yaml
service:
  host: api.example.test
  labels: [production]
  token: !delete
steps:
  - prepare
  - !spread [!include ./extra_steps.yaml]
  - deploy
```

Run this from the same directory. The port survives the override, the token disappears
and `!spread` inserts two steps into the list.

```python
from yaml_compose import load_yaml_file

config = load_yaml_file("production.yaml")
assert isinstance(config, dict)
print(config["service"])
# {'host': 'api.example.test', 'port': 8080, 'labels': ['production']}
print(config["steps"])
# ['prepare', 'lint', 'test', 'deploy']
```

Keep the `%LOADER YamlCompose` and `---` lines together at the top of a handwritten manifest.
For a file you cannot edit, pass `loader_tag=COMPOSE_LOADER_TAG` from `yaml_compose` to `load_yaml_file`.

## Select from a YAML stream

This example creates its own inputs. Use `load_yaml_file_all` to read every document
directly. Inside an include, `documents="all"` gives the selector a list of documents.

```python
from yaml_compose import Include, dump, dump_all, load_yaml_file, load_yaml_file_all

dump_all([{"event": "started"}, {"event": "finished"}], "events.yaml")
print(load_yaml_file_all("events.yaml"))
# [{'event': 'started'}, {'event': 'finished'}]

summary = {
    "last": Include("events.yaml", documents="all", json_pointer="/1/event"),
    "names": Include("events.yaml", documents="all", json_path="$[*].event"),
}
dump(summary, "summary.yaml")
print(load_yaml_file("summary.yaml"))
# {'last': 'finished', 'names': ['started', 'finished']}
```

JSON Pointer selects one value by location. JSONPath returns a list, even for one
match or no matches. Use trusted queries because JSONPath runs in-process without a timeout.

## Copy a configuration and its dependencies

Use either production example above. Choose fresh destinations.

**Check contents before sharing.** Bundles contain entire sources, including secrets
that selectors or `!delete` leave out of the resolved data.

```python
from yaml_compose import bundle, load_yaml_file

entry = bundle("production.yaml", "dist/site")
archive = bundle("production.yaml", "dist/site.zip")
assert load_yaml_file(entry) == load_yaml_file("production.yaml")
```

`entry` points to the folder’s `main.yaml`. Extract `archive` and open its `main.yaml` the same way.
See [portable copies](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/manifests.md#portable-copies) for options and verification.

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

See [worked examples](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/examples.md) for merge precedence, nested includes, spreads,
replacement, deletion, and list behavior. The [design notes](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/design-notes.md) explain
how the composition rules relate to YAML and PyYAML.

## Explore

See the [documentation index](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/README.md)
and [examples index](https://github.com/sheepfling/yaml-include-merge/blob/main/examples/README.md).
From a source checkout, run `python -m pip install .` and try any of these commands.

| Command                            | Result                                                |
| ---------------------------------- | ----------------------------------------------------- |
| `python examples/load_config.py`   | Compare shallow and deep merges.                      |
| `python examples/select_lines.py`  | Select two text lines with a per-load limit (0.1.3+). |
| `python examples/writer_paths.py`  | Compare preserved, relative and absolute paths.       |
| `python examples/handle_errors.py` | Trace a failed include to its source.                 |

## Development

Follow the [Python engineering policy](https://github.com/sheepfling/yaml-include-merge/blob/main/AGENTS.md). Install the development tools and run the repository checks.
The [example tests](https://github.com/sheepfling/yaml-include-merge/blob/main/tests/test_examples.py) check the documented results.

```shell
python -m pip install -e ".[dev]"
python -m scripts.ci
```

## License and release notes

`yaml-compose` is distributed under the [MIT license](https://github.com/sheepfling/yaml-include-merge/blob/main/LICENSE). See the
[changelog](https://github.com/sheepfling/yaml-include-merge/blob/main/CHANGELOG.md) for release notes and the [release guide](https://github.com/sheepfling/yaml-include-merge/blob/main/docs/releasing.md)
for the publishing process.
