# Lexical rules and limits

Part of the [yaml-compose specification](README.md), Draft 1.

## S1–S2. YAML

Use UTF-8 with LF or CRLF. Allow one column-one `%LOADER YamlCompose` after optional
comments and blank lines. Require a following document start. Reject repeated or unknown
loader declarations. Use document-local, backward alias references.

Quoted and block scalars default to strings. Match plain scalars in order using ASCII
digits. Ignore numeric underscores during conversion.

1. Empty, `~`, `null` give null. `true yes on` and `false no off` give booleans.
   Accept lower, upper and initial-capital words.
2. Signed 64-bit integers take an optional sign and one of `0`, `[1-9][0-9_]*`,
   `0[0-7_]+` (octal), `0b[01_]+`, `0x[0-9a-fA-F_]+`. Require digits after a base prefix.
3. Finite binary64 reals match `([+-]?[0-9][0-9_]*\.[0-9_]*|\.[0-9][0-9_]*)([eE][+-][0-9]+)?`.
   Round to nearest, ties to even. Preserve signed zero.
4. Remaining scalars are strings. Timestamps, sexagesimal and nonfinite forms are outside the portable subset.

Honor `!!str`, `!!null`, `!!bool`, `!!int`, `!!float` and whitespace-tolerant base64
`!!binary`. Explicit floats allow optional point and exponent sign. Never construct host objects.

## S3–S5. Expressions

Recognize merge-tagged `<<` (including explicit `!!merge`) and plain string `<<<`.
The local tag `!deep-merge` requires a scalar mapping key whose text is exactly `<<<`,
regardless of quoting. Reject `!!deep-merge`, other payloads and other placements.
A merge source list requires the standard sequence tag, implicit or explicit.
A list-valued include stays one expression. Replace and spread wrappers take exactly one item.

Paths, patterns, encodings and queries require nonempty strings. Scalar paths use literal
text. Pointer uses plain RFC 6901 syntax with exact string keys. Empty selects root. Preserve empty tokens.
Decode `~1` then `~0`. Reject malformed escapes, scalar traversal and out-of-range indices.
List indices match `0|[1-9][0-9]*`. Present null succeeds.

Selectors apply only to structured `!include` sources. Use strict RFC 9535 including filters.
Require JSON-compatible values throughout the input.
Object wildcard order is unspecified.

## S6. Formats

Use explicit registered ID, then case-insensitive basename, then suffix. Unknown suffixes
default to YAML. Unknown IDs and unsupported formats fail. Declare extensions separately.

- `.json` requires strict UTF-8 JSON without BOM, duplicate keys or nonfinite numbers.
  Fractional and exponent tokens yield reals.
- `.jsonl` and `.ndjson` split at LF, allowing CRLF and an unterminated final record.
  Empty input gives `[]`. Blank records fail.
- `.csv` requires `!include-table`. Use commas, double quotes and doubled quote escapes.
  Preserve embedded newlines, blank rows and ragged widths.
- Text and raw bypass suffix dispatch. Decode text strictly, default UTF-8. Retain CR,
  LF and CRLF. Positive integer line bounds default to first and last. Reject reversed bounds.
  Raw offset and length are nonnegative integers, defaulting to zero and remaining bytes.
  Exclude booleans. Clip both ranges at EOF.

## S7–S8. Paths and budgets

Use relative slash paths for interchange. Explicit `./` and `../` require an origin
and never fall back. Bare-name policies are `local-first` (default), `search-first`, `local-only`
and `search-only`. No implicit working directory. Reject URI schemes and NUL.
Allowed roots default to the root source directory and search roots. An explicit empty set
denies all includes. Check symlink targets and glob prefixes before access.

Match `*`, `?` and bracket classes per segment. `**` spans zero or more directories.
Skip directory symlinks during wildcard descent. Use the first matching location.
Sort distinct file spellings by Unicode scalar order per glob. Keep repeats across entries.
No match fails.

| Default scope | Limits                                                                                               |
| ------------- | ---------------------------------------------------------------------------------------------------- |
| Root load     | Depth 32, 1,024 reads, 8 MiB per file, 64 MiB total, 100,000 glob steps                              |
| Each JSONPath | Query 16 KiB, serialized input and output 8 MiB each, 100,000 input nodes, depth 128, 10,000 matches |

Root depth and include cost start at zero. Charge every include read in full, including
repeats. Count glob location setup, directory/pattern states and examined entries.
Count repeated alias expansions in query inputs. Exact count and byte limits succeed.
Exceeding a limit fails.

### Writer paths

Apply one mode to every include path and glob in the output stream.

- `preserve` keeps the supplied spelling.
- `relative` writes from the destination directory, using `./` or `../`. Fail across volumes.
- `absolute` writes host-absolute paths.

For conversion, anchor relative inputs at `source_root` (default destination directory).
Use lexical paths. Preserve pattern syntax, selectors and ordinary strings. Never search,
expand globs, follow links or copy files. Reader authorization remains independent.
