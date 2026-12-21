# yaml-compose language specification

**Draft 1 for review** · Python reference [00b6fab](https://github.com/sheepfling/yaml-include-merge/commit/00b6fab27809639e20955951497d5fd2ac63984a)
· package target 0.1.2 (unreleased)

This document defines a common input domain and its observable behavior. A port can choose
its own parser, types and API. Within that domain, a successful read must produce the same
typed value. A refused input must fail without returning partial data. Rules S1–S8 take
precedence over the [implementation notes](design.md) and [test cases](conformance.md).
Report conflicts against a rule before changing either expected values or library behavior.

## S1. Operations and values

| Operation                 | Result                                                 |
| ------------------------- | ------------------------------------------------------ |
| read one (source, policy) | Empty input gives null. More than one document fails.  |
| read all (source, policy) | Ordered list, including empty documents as null.       |
| write one (manifest)      | UTF-8 YAML containing one explicit document.           |
| write all (manifests)     | UTF-8 YAML containing one document per item, in order. |

A source is a YAML file or text stream with optional origin. A manifest is a value tree
that may also contain include expressions. A result has only these eight kinds.

```text
Value = Null | Bool | Int64 | Real64 | String | Bytes | List<Value> | Map<String,Value>
```

Strings are Unicode scalar sequences compared exactly, without normalization or case folding.
Bytes are opaque. Integers are signed. Reals are finite IEEE 754 binary64, including signed zero.
Numeric kinds remain distinct. Lists preserve order, nesting and multiplicity. Map order and
object identity are immaterial. Require string keys, unique after scalar resolution. Reject
duplicate explicit keys before constructing a map that could discard them.

This is the **shared domain** for a port. Native dates, sets, non-string keys, larger numbers,
nonfinite reals, cycles and custom constructors fall outside it. A port must identify extensions
and unsupported features. Never silently coerce an unsupported value into this domain.

## S2. YAML and streams

Use YAML block and flow collections, scalar styles, anchors and aliases. For interoperable
input use strict UTF-8, LF or CRLF and no application directives other than this prologue.

```yaml
%LOADER YamlCompose
---
```

Recognize one leading directive at column one after optional comments and blank lines.
Require a document start after it. Reject a repeated or unknown loader declaration.
Consume the directive before YAML parsing. Dispatch selects compose with the directive
and ordinary otherwise. An explicit ordinary or compose mode overrides that selection.
Ordinary mode refuses package tags and leaves `<<<` literal. It retains shallow YAML merge.
Compose mode enables S3–S6. One mode covers the stream. Parse each document with fresh
anchors. An alias refers to a preceding anchor in that document and reuses its value,
including any completed read. Two independent includes each perform a read.

Resolve untagged quoted and block scalars as strings. For plain scalars use the following
full matches in order. Digits are ASCII. Remove numeric underscores before conversion.

1. Empty, `~` or `null` gives null. True words are `true yes on`, false words are
   `false no off`. For all these words accept lower, upper and initial-capital spelling.
2. Integer forms are optional sign followed by `0`, `[1-9][0-9_]*`, `0[0-7_]+`,
   `0b[01_]+` or `0x[0-9a-fA-F_]+`. Use decimal, legacy octal, binary or hexadecimal
   as indicated. Require digits after a base prefix.
3. Real forms match `([+-]?[0-9][0-9_]*\.[0-9_]*|\.[0-9][0-9_]*)([eE][+-][0-9]+)?`.
   Round to nearest, ties to even. Thus `1e3` is a string, `1.0e+3` is a real.
4. Other plain values are strings within the shared domain. Quote ambiguous names.
   Timestamp, sexagesimal and nonfinite spellings are outside this draft's plain scalar subset.

Honor explicit `!!str`, `!!null`, `!!bool`, `!!int`, `!!float` and `!!binary` on their
respective scalar payloads. Explicit floats also admit signed decimals with optional point
and optional exponent with optional sign. Decode binary as base64 ignoring YAML whitespace.
Never instantiate host objects from input tags.

## S3. Composition

A compose mapping accepts at most one merge directive. Shallow uses the merge-tagged
`<<` key (including explicit `!!merge`). Deep uses plain string `<<<`. Quoted string
keys are data. The operand is a mapping expression or a YAML sequence of mapping
expressions. A list returned by an include does not become a merge source list.

Evaluate entries in source order, including overridden sources. Apply this fold only
after collecting the local entries and source values. Each overlay creates a fresh result.

```text
result = {}
for source in reverse(sources):
    result = overlay(result, source, deep)
return overlay(result, locals, deep)

overlay(base, incoming, deep):
    out = copy(base)
    for (key, value) in incoming:
        if value is Delete:                  remove key from out if present
        else if value is Replace(map):       require deep, assign map to out[key]
        else if deep and key in out and out[key] and value are both mappings:
            out[key] = overlay(out[key], value, true)
        else:                                out[key] = value
    return out
```

Earlier sources win. Locals win regardless of directive position. Null keeps a key.
A scalar or sequence replaces the whole prior value. A scalar between two mappings in
the priority list breaks recursion. A mapping without a directive passes its entries
to its parent without applying an implicit overlay.

- Bare `!delete` consumes no payload. It removes a key only when an overlay visits it.
- `!replace {…}` or `!replace [oneMappingExpression]` substitutes a completed mapping
  at a deep overlay step, including an absent key.
- A list item `!spread [oneListExpression]` inserts the source items once at that position.
  Keep nested lists intact. Reject any other arity, placement or source kind.

Reject operation markers as keys or in a completed result. Every included document
completes independently. An inherited key deleted inside a child can reappear from
another source when the parent combines completed values.

## S4. Include grammar

```text
!include        Path | { (path: Path | sources: [Entry, ...]), documents?: Mode,
                         (json_pointer: String | json_path: Query)? }
Entry         = Path | {path: Path} | {glob: Pattern}
Mode          = single | all
!include-table  Path | {path: Path}
!include-text   Path | {path: Path, encoding?: Codec, lines?: {start?: Pos, end?: Pos}}
!include-raw    Path | {path: Path, offset?: Nat, length?: Nat}
```

Here braces describe unordered fields. A question mark means optional. Nat is a nonnegative
integer, Pos a positive integer. Booleans are neither. Path, Pattern, Codec and Query are
nonempty strings. A scalar tag takes literal path text, including `#` and `%`. No fragment
splitting or percent decoding. Mapping fields must have the indicated types. Reject unknown
or repeated options, merge keys, executable tags, both selectors, both source forms and empty
source collections. Validate the option structure before lookup. Keep spelling separate from
selection. The names `pointer` and `jsonpath` are invalid.

## S5. Evaluation order and shape

```text
for each file in expansion order:
    read the entire bounded source and close it
    value = complete the selected format, including nested composition
    result = apply the optional selector once to value
    append result to results
return results for sources, otherwise the sole result
```

YAML includes compose recursively by default, even without a header. Disabling recursive
dispatch makes nested YAML ordinary. Single is the default. Only YAML accepts `documents: all`.
It produces the same list as read all, including zero or one document. A bad later document
fails even if only the first was selected. No implicit flattening or merging occurs.

| Expression on two documents `1`, `2` with `documents: all` | Result    |
| ---------------------------------------------------------- | --------- |
| No selection                                               | `[1,2]`   |
| `json_pointer: /1`                                         | `2`       |
| `json_path: '$'`                                           | `[[1,2]]` |
| `json_path: '$[-1:]'`                                      | `[2]`     |

**Pointer.** Use plain [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901) syntax.
Empty selects the root. Otherwise require a leading slash, preserve empty tokens and validate
all escapes. Decode `~1` to slash then `~0` to tilde. Match exact string keys. A list index
matches `0|[1-9][0-9]*` and must be in range. Invalid syntax, missing targets and traversal
through a scalar fail. A present null succeeds.

**JSONPath.** Use strict [RFC 9535](https://www.rfc-editor.org/rfc/rfc9535) queries including
filters. Admit the complete JSON-shaped tree first. Reject bytes anywhere, even in unselected
branches. Return a list of matches, preserving duplicates. Missing matches yield `[]`.
Array order matters. Avoid assertions depending on object wildcard enumeration order.
Syntax errors and exhausted query limits fail. A mapping selected by Pointer can feed a
merge. A JSONPath match list remains a list even for one mapping.

## S6. Formats and ranges

Select by explicit registered ID, otherwise by resolved filename (basename before suffix,
case-insensitive). Unknown explicit IDs fail. Unrecognized suffixes default to YAML.
Recognized but unsupported formats must fail. No content sniffing.

- `.yaml` and `.yml` use S2–S5. `.json` requires one strict UTF-8 JSON value without BOM,
  duplicate keys or nonfinite numbers. Preserve integer versus fractional/exponent tokens.
- `.jsonl` and `.ndjson` return a list of strict JSON records split at LF, accepting CRLF
  and a missing final terminator. Empty input gives `[]`. Reject blank records.
- CSV requires `!include-table`. Parse comma-separated rows with double-quoted fields,
  doubled quote escapes and embedded line breaks. Keep the first row, ragged widths,
  empty rows and every cell as text.
- Text and raw bypass suffix dispatch. Decode all text strictly (default UTF-8), retaining
  CR, LF and CRLF terminators. Take inclusive physical lines from 1 through EOF by default.
  Reject reversed bounds. Raw takes bytes from offset 0 through EOF unless length limits
  the count. Clip either range at EOF. A start beyond EOF gives an empty result.

The [format contracts](../formats.md) describe additional adapters and codecs. A port must
declare its support for JSONC, JSON5, TOML, INI, dotenv and non-UTF-8 codecs separately.

## S7. Resolution, limits and failure

Resolve a bare name beside its containing source, then in declared search order.
`search-first` swaps groups. `local-only` and `search-only` restrict lookup to one group.
Explicit `./` and `../` require an origin and never fall back. No implicit working-directory
lookup for includes. Derive allowed roots from the root source directory and search roots
unless explicitly supplied. An empty set denies all includes. Check canonical identities
against roots before opening, including symlink targets. Refuse URI schemes, NUL and active
recursive YAML identities. A selector or document index cannot break a cycle.
Use slash-separated relative paths for interchange. Native absolute-path support,
platform-specific drive syntax and case folding are outside the shared domain.
No network access, shell expansion, environment interpolation or cross-load cache is implied.

Only explicit filesystem glob entries expand. Match path segments with `*`, `?` and bracket
classes. A whole `**` segment spans zero or more directories. Use the first matching search
location. Confine the fixed prefix before scanning. Never descend through wildcard directory
symlinks. Sort distinct matched file spellings by Unicode scalar order within each entry.
Preserve repetitions across entries. No match fails. See [glob rules](../formats.md#explicit-glob-semantics).

Use one fresh budget per root call. The root costs no include read. Defaults are depth 32,
1,024 reads, 8,388,608 bytes per file, 67,108,864 bytes total and 100,000 glob steps.
Charge duplicate reads, all documents together, and all source bytes before projection.
Root depth is zero. Check the next include at depth one greater than its containing
YAML source. Charge location setup, directory/pattern states and scanned entries for
globs. Exact count and byte limits succeed. A zero limit permits zero units.
Apply [query bounds](../jsonpath.md#evaluation-limits-and-process-requirements) independently
per selection, including repeated alias expansions. Defaults are 16,384 query bytes,
8,388,608 serialized input bytes, 100,000 input nodes, depth 128 (root zero), 10,000
matches, 8,388,608 serialized result bytes and a two-second evaluation deadline.
These query limits apply to JSONPath. Pointer needs no query engine.

Close acquired streams on every exit. Report failure with the offending source, location
when known and available include route from outermost to innermost. Preserve the distinction
between invalid input, lookup or authorization failure, exhausted budget and no query matches.
Host exception classes, exact message text and competing fault priority are outside this draft.

## S8. Writing

Writers emit one leading compose directive for nonempty streams and a separate `---` start
for each document. Zero documents produce zero bytes. Preserve value types, literal merge
keys, directive-like strings and explicit include options. Require relative include paths.
Validate structure and serialize all documents before opening the destination. Never open
referenced files or evaluate queries while writing. An I/O failure need not be atomic.

For an ordinary value in the shared domain, reading its written representation must recover
the same typed value. For a manifest, reading must evaluate its expressions under the supplied
policy. Once resolved, values carry no instructions for reconstructing references, comments,
anchors or layout. Emitting overlay syntax is outside the writer contract.
