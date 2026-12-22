# yaml-compose

Language specification · Draft 1

yaml-compose combines YAML documents into typed values. This specification and its
[lexical rules and limits](rules.md) define the language. Implementations and tests follow them.

```yaml
%LOADER YamlCompose
---
<<<: !include defaults.yaml
service:
  port: 443
  token: !delete
```

The local port wins. The token disappears. Other service settings survive.

## S1. Values

```text
Value = Null | Bool | Int64 | Real64 | String | Bytes | List<Value> | Map<String,Value>
```

Compare Unicode strings exactly. Preserve numeric kinds, list order, nesting and duplicates.
Map order is immaterial. Reject duplicate explicit keys after scalar resolution.

## S2. Documents

Read one returns null for empty input and fails on multiple documents.
Read all returns an ordered list. An empty stream gives `[]`, an empty document gives `[null]`.

The leading `%LOADER YamlCompose` enables composition for the stream. Otherwise use ordinary
YAML with shallow merge, literal `<<<` and no package tags. Explicit mode overrides dispatch.
Anchors belong to one document. Aliases reuse the completed value without repeating reads.

## S3. Composition

Allow one merge per mapping. Its operand is a mapping expression or a YAML sequence
of mapping expressions. `!deep-merge '<<<'` is equivalent to plain `<<<`, just as `!!merge '<<'`
is equivalent to plain `<<`. Quoted string keys without merge tags are literal.

**Locals win, then earlier sources.** Evaluate entries in source order. Starting with an
empty map, apply sources last to first, then locals. Leave inputs unchanged.

- `<<` replaces each matching value.
- `<<<` recurses when both values are maps. Otherwise replace the whole value.
- Bare `!delete` removes a key during overlay. Missing keys are harmless. Null keeps the key.
- `!replace {…}` or `!replace [map]` assigns a whole map during deep overlay.
- A list item `!spread [list]` inserts one list’s items in place, one level deep.

Reject misplaced or unconsumed operations. Each included document completes independently.

## S4. Includes

Each tag accepts a literal path or the options below. Choose one side of each `|`.
A suffix `?` marks an optional field or group.

```text
!include        { (path | sources), documents?, (json_pointer | json_path)? }
!include-table  { path }
!include-text   { path, encoding?, lines?: {start?, end?} }
!include-raw    { path, offset?, length? }
```

Require literal, correctly typed options before lookup. Reject duplicates, unknown fields, merges and nested operations.
`sources` is a nonempty ordered list of paths, `{path}` or `{glob}` entries.
Only explicit globs expand. Keep `#` and `%` literal. A scalar path and a single
`path` option identify the same file.

## S5. Selection

Read and validate each complete file, then select once per file. A single path returns
its result. `sources` returns one result per file, preserving nesting. Validate even
unselected data. The result must satisfy the enclosing operation without coercion.

YAML defaults to `documents: single`. Only YAML accepts `documents: all`, which selects
over the read-all list. The table shows results for documents `1` and `2`.

| Selection             | Result    |
| --------------------- | --------- |
| None                  | `[1,2]`   |
| `json_pointer: /1`    | `2`       |
| `json_path: '$'`      | `[[1,2]]` |
| `json_path: '$[-1:]'` | `[2]`     |

[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) returns one value. Missing targets fail.
[JSONPath](https://www.rfc-editor.org/rfc/rfc9535) returns a list, including duplicates.
No matches give `[]`. Invalid selectors fail.

## S6. Sources

Nested YAML composes by default. Disabling recursion selects ordinary YAML.
JSON returns one value, JSON Lines and NDJSON return lists, and CSV tables retain every
row as a list of strings. Text ranges use one-based inclusive lines. Raw ranges use
zero-based byte offsets and byte counts. Read the entire source before slicing.

## S7. Resolution and failure

Resolve beside the containing file first, then search configured roots. Check canonical
targets against allowed roots before opening. Reject recursive YAML cycles. Share one
include budget across the stream. Close sources on every exit. Any failure aborts the
load without partial results. Report the source, location and include route where available.

## S8. Writing

Write one document or an ordered stream as UTF-8. Emit one compose header per nonempty
stream and `---` before each document. An empty stream writes zero bytes. Validate and serialize before
opening the destination. Preserve literal keys, types and include expressions.
Emit explicit deep merge keys as `!deep-merge '<<<'`. Quote literal `<<<` keys.
Writers preserve paths by default. They may [rebase paths](rules.md#writer-paths)
or emit absolute paths. Never open referenced files. Reading written values recovers
their types and contents. Reading written manifests evaluates their expressions.

## S9. Portable copy

A bundle contains a YAML entry point and the files read during one successful load.
Preserve include expressions and selectors. Replace globs with their ordered matches,
including repeats. Rewrite references relative to the containing copy. Keep complete
source bytes for text, raw and non-YAML reads, even when selection returns less.

The copy must reload from its own root without external search paths or absolute references.
Reject incomplete copies. Folder and ZIP forms contain the same files.

---

[Conformance cases](conformance.md) · [Implementation notes](design.md)
