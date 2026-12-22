# Implementation notes

The [specification](README.md) governs behavior. These implementation choices are optional.

- Preserve key order, duplicate occurrences, tags and quoting until composition. A parser
  that immediately builds a map may lose duplicate keys or misread a quoted `<<<`.
- Separate manifest expressions from completed values. Distinguish missing keys from null.
- Keep budgets and active source identities per load, anchors per document.
- For C++, a value variant can distinguish bytes, UTF-8 strings, integers and doubles.
  Results must outlive the parser.

Start with `deep-type-barrier`, `completed-include-resurrection`, `alias-once`,
`budget-shared` and `stream-root` in the [cases](conformance.md).
