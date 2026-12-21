# Conformance cases

[The specification](README.md) defines expected behavior. [cases.jsonl](cases.jsonl)
contains one independent UTF-8 JSON object per line. A second implementation can read it
directly without running Python. The [Python adapter](../../tests/test_specification.py)
is an executable example of the protocol.

## Run a case

1. Create an empty temporary directory per unique `id`. Materialize `files` relative to it.
   A string means exact UTF-8 bytes with no newline conversion. An object with `base64`
   means decoded bytes. Keep all fixture writes inside the temporary directory.
2. Write `document` to `main.yaml` as UTF-8. When `emit` is present instead, call write all
   with one root `!include` per options object in that array. Empty `emit` is significant.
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

## Coverage and provenance

The 97 cases comprise 67 typed results and 30 refusals. The Python test suite also checks
case ID uniqueness. Run from an installed development checkout.

```shell
python -m pytest -q tests/test_specification.py
python -m pytest -q tests/test_manifest_streams.py tests/test_writer.py
```

| Source in supplied S/D/C 0.8   | Use                                                                                      |
| ------------------------------ | ---------------------------------------------------------------------------------------- |
| `C/fixtures/portable-v1.json`  | 34 shared successes, same IDs, documents, files and typed expectations                   |
| `C/fixtures/selection-v1.json` | 31 `sel-` cases adapted to current spellings and refusal semantics                       |
| Current candidate              | 32 new cases beginning at `dispatch-tag`, including streams, ranges, filters and writing |

The selector cases use existing data for malformed option checks where possible. Cases for
superseded table behavior, object ordering, different numeric bounds and navigation-only
restrictions were excluded. The two original files have these SHA-256 digests in table order.

```text
8269df2ba1b790038eefe95a4a3b1e235b059cfa53a43cb19a90fe3ed2b4b790
fa700c0b118179f03ad6264ef97317e8e1f0e1c239f139d931d28a433d310092
```

The supplied corpus checker validated the structure of 178 original cases and ran 96
declared native observations against Python commit `00b6fab`. All 96 passed. The other
82 had no native probe. Those checks overlap with this suite and must not be added to its
case count.

The refusal cases test the outcome only. They cannot establish diagnostic priority or prove
that a failed operation avoided all reads. Separately test recording resolvers, confinement,
stream closure, byte accounting, exhaustion, invalid writer inputs and platform path rules.
For writers, exchange generated manifests in both directions with a second reader. No C++
backend has been qualified and the draft has not been accepted as a frozen profile.
