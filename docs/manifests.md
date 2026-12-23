# Python manifests and streams

## Write a manifest from Python

Run [write_manifest.py](../examples/write_manifest.py) to compare the YAML and resolved values.

For handwritten YAML, use `<<<: !include defaults.yaml`. The writer uses the explicit
form below. The tag identifies the operation and the quoted scalar supplies its key,
just as in `!!merge '<<'`. A tag alone has no key text. Use `DeepMerge()` for the
operation and the string `"<<<"` for a literal key.

```python
from yaml_compose import DeepMerge, Include, dump

dump({DeepMerge(): Include("defaults.yaml"), "service": {"port": 443}}, "manifest.yaml")
```

```yaml
%LOADER YamlCompose
---
!deep-merge '<<<': !include 'defaults.yaml'
service:
  port: 443
```

Use an explicit marker for literal includes; ordinary strings remain ordinary YAML values.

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

Pass one path or a nonempty sequence such as `Include(sources=[{"glob": "*.json"}])`.
The marker copies the sequence and its mappings. Invalid sources, selector combinations,
JSON Pointers and byte bounds raise `ValueError` at construction. JSONPath queries run when loading.
Line numbers start at one and include both endpoints. Byte offsets start at zero.

```python
from yaml_compose import Include, IncludeRaw, IncludeText, LineRange, dump

dump(
    {
        "service": Include("config.yaml", json_pointer="/services/api"),
        "ports": Include("config.yaml", json_path="$.services[*].port"),
        "profiles": Include(sources=["base.yaml", {"glob": "sites/*.yaml"}], json_pointer="/settings"),
        "notes": IncludeText("notes.txt", encoding="utf-8", lines=LineRange(start=2, end=4)),
        "prefix": IncludeRaw("data.bin", offset=0, length=16),
    },
    "manifest.yaml",
)
```

`IncludeText` checks the encoding and line bounds at construction.
You can omit either bound. Existing calls such as `lines={"start": 2}` still work.
Read the immutable bounds through `marker.lines.start` and `marker.lines.end` when `marker.lines`
is present. `LineRange()` selects the entire text and writes `lines: {}`.

The writer validates option structure before opening the destination. The loader resolves
references and evaluates queries at read time. Loading returns resolved data, so dumping that
data again cannot recover the original references, comments or formatting.

### Choose include paths

[writer_paths.py](../examples/writer_paths.py) writes and reloads all three modes.

Both `dump` and `dump_all` accept `path_mode` and `source_root`.

| Mode                 | Example output for `config/base.yaml` |
| -------------------- | ------------------------------------- |
| `preserve` (default) | `config/base.yaml`                    |
| `relative`           | `../config/base.yaml`                 |
| `absolute`           | `/project/config/base.yaml`           |

```python
from yaml_compose import Include, dump

dump(
    {"base": Include("config/base.yaml")},
    "/project/build/main.yaml",
    source_root="/project",
    path_mode="relative",
)
```

Conversion interprets relative inputs from `source_root`, defaulting to the output directory.
Absolute inputs already identify their target. Relative output starts with `./` or `../`
to bypass search paths. To load this example, allow `/project` as a reader root.
For a movable tree, place the manifest at the common root and move the whole tree together.

Conversion uses path spelling only. It neither expands globs nor follows symlinks, copies
dependencies or edits nested files. Avoid paths that rely on symlinks combined with `..`.
Absolute output is machine-specific. Relative conversion across Windows drives fails.

## Read and write YAML streams

```python
from yaml_compose import Include, dump_all, load_yaml_file_all

dump_all([{"event": "started"}, {"event": "finished"}], "events.yaml")
dump_all(
    [
        {"last": Include("events.yaml", documents="all", json_pointer="/1/event")},
        {"names": Include("events.yaml", documents="all", json_path="$[*].event")},
    ],
    "manifest.yaml",
)
assert load_yaml_file_all("manifest.yaml") == [{"last": "finished"}, {"names": ["started", "finished"]}]
```

`dump_all` writes one header for a nonempty stream and an explicit start for each document.
An empty iterable writes an empty file. `load_yaml_all(stream)` and `load_yaml_file_all(path)`
read every document eagerly. An empty stream returns `[]`, an explicit empty document gives
`[None]`, and sequence documents stay nested. One leading loader directive applies to all
documents. Anchors are local to each document and include limits apply across the stream.
A later error fails the whole call. The single-document readers still reject extra documents.

For a reusable policy, use `YamlConfigLoader.load_stream_all` or `load_file_all`.
Run [the stream example](../examples/manifest_stream.py) to try both selectors in a temporary directory.

## Loading and include boundaries

`load_yaml_file` handles both ordinary YAML and documents opted into composition. For a
headerless compose file pass `loader_tag=COMPOSE_LOADER_TAG`. Use `load_yaml_compose`
with an open text stream. For repeated loads or
shared policies, configure a `YamlConfigLoader` once. The default parser uses PyYAML's
`SafeLoader`; applications can provide a trusted custom loader for their own YAML tags.
The optional LibYAML C extension is not required; the default uses the Python loader.

For low-level `IncludeLoader` use, pass `budget=IncludeBudget(limits=profile)` to track
`budget.include_files` and `budget.include_bytes` across nested reads. Omit the argument
for a fresh budget with the active defaults. Reuse the immutable `IncludeLimits` profile
across independent loads. Sharing an `IncludeBudget` also shares its running counts.

Filesystem includes resolve relative to the file containing the reference. The default
resolver is local-only; it does not fetch URLs. Resolved files must stay within allowed roots,
and configurable limits bound include depth, file count, per-file size, and total included
bytes. The same checks apply to YAML, structured formats, text, raw bytes, and CSV tables.
Applications can supply an `IncludeResolver` for their own trusted sources; see the
[format and adapter guide](formats.md) and [in-memory example](../examples/in_memory_config.py).

Loading returns values, not an editable YAML syntax tree: comments, formatting, and per-key
source provenance are not retained. PyYAML's scalar resolution rules remain in effect, and
explicit duplicate mapping keys are rejected.
Mappings use Python key equality, so typed keys such as `true` and `1` can collide across
overlay sources; see the [documented example and string-key alternative](design-notes.md#python-mapping-key-equality).

When a nested include fails, the original PyYAML exception type and leaf mark are preserved.
The error prints the route from the root include site to the failing source. Call
`get_include_route(error)` for a typed tuple of `IncludeRouteFrame` values; each frame has the
including source, one-based line and column, tag, requested path, and resolved source when
available.

See [handle_errors.py](../examples/handle_errors.py) for two nested failures.

## Portable copies

[portable_bundle.py](../examples/portable_bundle.py) moves both copies and reloads them after removing the originals.

`bundle(source, destination)` returns the new folder's `main.yaml` or the ZIP path.
Pass `compose=True` for a headerless compose file. Supply existing directories in
`search_paths`. Explicit `allowed_roots` replace the default roots.

The filesystem loader reads every root document. The writer copies dependencies,
rewrites references relative to their new locations and freezes globs as ordered
lists. Numbered directories under `files/` separate same-name files. YAML comments,
formatting and anchor names can change. Ordinary path strings stay untouched.

Before creating the destination, the utility reloads the staged copy with only the
bundle root allowed and compares resolved values. Readers still need yaml-compose
and the format dependencies used by the configuration. Inspect complete sources
for secrets before sharing.
