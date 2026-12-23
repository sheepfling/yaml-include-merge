# Runnable examples

Install from the repository root with `python -m pip install .`. Start with
`python examples/load_config.py` to see how the [quickstart](quickstart/production.yaml)
combines defaults, local overrides, deletion and list insertion.

Run any script below with `python examples/<filename>`. Each prints its result.
The writing examples use temporary directories and clean up after themselves.

For a first run without fixtures, try `python examples/write_manifest.py`. It creates both
files, prints the generated YAML and shows the resolved host and port.

## Write and move configurations

| Task                 | Script                                   | What to look for                                                           |
| -------------------- | ---------------------------------------- | -------------------------------------------------------------------------- |
| Write a manifest     | [write_manifest.py](write_manifest.py)   | The service inherits its host and overrides its port.                      |
| Choose include paths | [writer_paths.py](writer_paths.py)       | Preserved, relative and absolute references load the same settings.        |
| Write a stream       | [manifest_stream.py](manifest_stream.py) | Select the last event with JSON Pointer and all event names with JSONPath. |
| Move a folder or ZIP | [portable_bundle.py](portable_bundle.py) | Both copies load after the original files disappear.                       |

**Inspect bundles before sharing.** They contain whole source files, including unselected values.
See [Python manifests and streams](../docs/manifests.md) for writer options and reader permissions.

## Load and select data

| Task                     | Script                                       | What to look for                                                   |
| ------------------------ | -------------------------------------------- | ------------------------------------------------------------------ |
| Compare merge operations | [load_config.py](load_config.py)             | Local overrides, merge precedence, list spreads and replacement    |
| Select values from files | [include_selection.py](include_selection.py) | JSON Pointer, JSONPath, globs, YAML streams, line and byte ranges  |
| Combine JSON and TOML    | [include_formats.py](include_formats.py)     | A mapping, a list spread and a native date-time                    |
| Select text lines        | [select_lines.py](select_lines.py)           | One-based inclusive bounds and an immutable limit profile (0.1.3+) |
| Read records             | [include_records.py](include_records.py)     | JSON Lines and NDJSON as lists                                     |
| Read a CSV table         | [include_csv.py](include_csv.py)             | Quoted commas and embedded newlines preserved in string cells      |
| Include other formats    | [include_non_yaml.py](include_non_yaml.py)   | INI, dotenv, literal text, raw bytes and a custom suffix           |

Compare the [selection manifest](include_selection/main.yaml) with its
[expected values](../docs/examples.md#select-values-with-object-options).
Compare the [Markdown text](include_non_yaml/notes.md) and [raw bytes](include_non_yaml/payload.bin)
with the output of `include_non_yaml.py`.

For layered configurations, follow [base](base.yaml), [region](region.yaml) and
[production](production.yaml). Compare [shallow merge](shallow_merge.yaml),
[deep merge](deep_merge.yaml) and [replacement](replace_mapping.yaml) over the
[same defaults](merge_defaults.yaml).

## Configure the loader and diagnose failures

| Task                      | Script                                     | What to look for                                                                   |
| ------------------------- | ------------------------------------------ | ---------------------------------------------------------------------------------- |
| Trace a nested failure    | [handle_errors.py](handle_errors.py)       | A missing file and malformed JSONPath show the include chain and source locations. |
| Choose search order       | [include_search.py](include_search.py)     | Four lookup policies with one explicitly local reference                           |
| Load without a filesystem | [in_memory_config.py](in_memory_config.py) | An application-owned namespace                                                     |
| Use custom YAML tags      | [custom_loader.py](custom_loader.py)       | A PyYAML loader shared by nested includes                                          |
| Adjust limits             | [include_limits.py](include_limits.py)     | The file count limit is disabled for one load.                                     |

## Verify the examples

Install the test dependencies with `python -m pip install ".[test]"`. Run
`python -m pytest tests/test_example_scripts.py` to check every script.

The [example tests](../tests/test_examples.py) check resolved values and the
[script tests](../tests/test_example_scripts.py) run the programs outside the checkout.
The [semantics tests](../tests/test_semantics.py) cover individual operators.
