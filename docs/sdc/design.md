# Design notes for a second implementation

The [language specification](README.md) defines behavior. These notes suggest a C++ design.
A port can use different classes, allocation and error transport.

## Keep expressions separate from results

A parser that immediately builds a map loses duplicate keys and can erase the distinction
between a plain and quoted `<<<`. Keep ordered key/value pairs, scalar text, style, explicit
tag, anchor binding and source marks until the relevant rule runs. Disable automatic merge
expansion if it would discard the operand or change precedence.

Use a value variant for null, bool, signed 64-bit integer, double, UTF-8 string, byte buffer,
sequence and string-keyed map. Keep a distinct expression type for include descriptors and
overlay instructions. A map lookup needs a separate missing state because null is a value.
Preserve embedded NUL in values using length-aware strings. Resolve aliases by document-local
node ID. Use independent output ownership or immutable shared nodes.

```text
stream → header + document events → ordered syntax nodes
       → evaluate expressions with load context → completed values
manifest expressions → validate → encode stream → destination
```

One load context holds the policy snapshot, search roots, active identities, budgets and
diagnostic route. Each document has its own anchor and evaluation tables. A resolver returns
a canonical identity and deferred opener. Check confinement before acquisition. Use a
scope guard for active-stack removal and deterministic stream cleanup. Keep the input origin
of each nested include. A projected result must survive destruction of the parser and context.

## Suggested first milestones

1. Run the `lex-` cases. Check tagged scalar spelling, signed zero, subnormal rounding and
   key equality before debugging overlays.
2. Run mapping and spread cases. In `deep-type-barrier`, folding in the wrong direction
   leaks a lower-priority key. In `completed-include-resurrection`, preserving a tombstone
   incorrectly suppresses a later inherited value.
3. Add confined source acquisition, streams and formats. Use `alias-once` and `budget-shared`
   together to distinguish document reuse from independent reads.
4. Add Pointer, then JSONPath and writing. Run `stream-root`, `stream-items`, `per-file-lists`
   and `write-stream` before claiming shape compatibility. A navigation-only engine must
   declare its missing filter capability.

## Reconciliation with the supplied S/D/C revision 0.8

The 2026-12-12 handoff described a different source archive and a proposed `portable-v1`
reader. This draft keeps the S → D → C priority and the typed interchange format.
It targets the common behavior of the 0.1.2 candidate. It does not amend or adopt
`portable-v1`. The original handoff remains separate.

| Earlier material | Decision in this draft                                                                                            |
| ---------------- | ----------------------------------------------------------------------------------------------------------------- |
| S000, S110–130   | Model operations and ownership independently of Python overloads. Add top-level streams.                          |
| S200–300, S900   | Keep eight shared kinds. Treat host types and extra format adapters as declared extensions.                       |
| S400, S700       | Retain priority fold, completed includes and alias reuse. Leave component boundaries open.                        |
| S500–600         | Use current include and query budgets. Defer portable logical construction counters and exact first-fault codes.  |
| S800, S810       | Use `json_pointer` and `json_path` only on `!include`. Drop table selection and standalone selector requirements. |
| S800, S900       | Support strict queries, source collections, ranges and writers. Object enumeration order stays unspecified.       |
| D200, C500, C600 | Retain historical evidence separately. Release numbers, document revisions and qualification are independent.     |

## Decisions before freezing

- **Value boundary.** Confirm string keys and finite 64-bit numeric kinds for interchange.
  Python additionally admits host types and collisions such as boolean true with integer 1.
- **Capability boundary.** Decide whether every port must implement full JSONPath, globbing
  and writing in its first release. The draft permits explicitly partial implementations.
- **Failure equivalence.** Decide whether refusal and source context suffice or a common
  first-fault taxonomy and execution counters are needed. The latter requires additional
  adversarial, multi-fault and provider-lifecycle tests.

The reference uses a strict JSONPath subprocess. A C++ implementation can choose a different
execution mechanism if it enforces the required bounds. Filesystem case behavior, codec
catalogues, resource accounting at host boundaries and races need platform-specific review.
No stable ABI or parser dependency is selected here.
