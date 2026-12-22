# Cross-language conformance

[The specification](README.md) governs all implementations. Each line of [cases.jsonl](cases.jsonl)
is one independent case. Compare typed results or rejection. Record unsupported cases separately.

Use the same cases for every language binding. Each runner translates the operations
below to its native API and encodes the result using the table. Report the case ID,
implementation version and outcome (pass, fail, unsupported or runner error).

## Run a case

1. Create an empty temporary directory per unique `id`. Materialize `files` relative to it.
   A string means exact UTF-8 bytes with no newline conversion. An object with `base64`
   means decoded bytes. Keep all fixture writes inside the temporary directory.
2. Write `document` to `main.yaml` as UTF-8. When `emit` is present instead, call write all
   with one root `!include` per options object in that array. Empty `emit` is significant.
   Apply any `path_mode` and directory-relative `source_root`. Compare emitted include paths
   to `emitted_paths` when supplied, replacing `{root}` with the absolute test directory
   and using slash separators.
3. Read `main.yaml` with that directory as the only allowed root, no search paths and
   default limits except any `max_include_files` override. Use forced composition for
   `mode=compose` and header dispatch for `mode=dispatch`. Use read all only when `all=true`.
4. Compare success with `expect` by kind and payload. For `reject=true` require a reported
   input or composition failure. Crashes, unavailable dependencies, skipped operations
   and timeouts do not count as successful refusals. Report these separately by case ID.

The typed encoding is an interchange representation for tests. The input manifest has
no extra type wrappers.

| kind   | value                                                                     |
| ------ | ------------------------------------------------------------------------- |
| null   | Field absent                                                              |
| bool   | JSON boolean                                                              |
| int    | Canonical signed decimal string, zero written `0`                         |
| real   | 16 lowercase hexadecimal digits encoding the big-endian binary64 bits     |
| string | Exact Unicode text                                                        |
| bytes  | Standard base64 with padding                                              |
| list   | Array of typed values in order                                            |
| map    | Array of pairs `[key, typedValue]` sorted by Unicode scalar order of keys |

## Evidence

The suite has 71 expected values and 35 rejections. Rejection alone does not establish
diagnostic priority or verify resource cleanup.

S/D/C 0.8 contributed 34 shared cases from `portable-v1.json` and 31 adapted cases from
`selection-v1.json`. The remaining 41 begin at `dispatch-tag`.

## Python binding

The [Python runner](../../tests/test_specification.py) uses `dump_all`, `load_yaml_file`
and `load_yaml_file_all`. Run `python -m pytest -q tests/test_specification.py` from
the repository root. Other bindings can use the corpus without Python or pytest.
