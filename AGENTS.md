# Python engineering policy

Apply these rules to implementation and review. Check the full affected public contract before updating a PR.

## Compatibility

- Preserve supported imports, signatures, type guarantees, exceptions, validation and serialized forms.
  Call out breaking changes explicitly. Document and justify any policy exception.
- Python 3.10 is the project minimum. Keep package metadata, Ruff, strict Pyright and the CI matrix aligned.
  Do not raise the minimum to satisfy a style rule. Test changes on 3.10 and the newer supported interpreters.
- Use built-in generics, union syntax with `|`, explicit `typing.TypeAlias` declarations and `TypeVar` with
  `Generic` for generic classes. Use `_compat.TypeVar` when a type parameter has a default.
  Use only syntax supported by the minimum interpreter, including in tests, examples and scripts.
- Name aliases in PascalCase and prefix module-private aliases with an underscore. Export supported aliases through
  `__all__`. Use concrete types for construction, inheritance and runtime checks.

## Public contracts

- Put a static, explicit, alphabetized `__all__` immediately after imports in public modules and API initializers.
  Use conventional imports. Prefix internal modules and private definitions with an underscore.
- Give every consumer-facing type a supported import path. Re-export only where useful. Consume public dependency APIs.
- Annotate parameters, returns, fields and public attributes. Accept the least restrictive interface that works.
  Return the most precise supported type. Reserve `object` for arbitrary values. Resolve typing errors at their source.
- Write concise Google-style docstrings for packages, modules, classes, construction, functions, methods and properties.
  Explain behavior, side effects, constraints and exceptions where relevant.

## Implementation

- Parse boundary input once into meaningful domain types. Centralize invariants and dispatch.
  Use literals, enums, typed records and explicit variants where they prevent invalid states.
- Prefer generated constructors, frozen slotted value objects and keyword-only options where appropriate.
  Snapshot mutable inputs and keep runtime and static signatures aligned.
- If Pydantic is needed, use v2 native validation and serialization, annotated fields with descriptions,
  validated defaults and explicit requiredness. For controlled schemas prefer forbidden extras.
- Preserve structured diagnostics and chained causes. Keep diagnostic data stable and standard exception behavior intact.
- Prefer straightforward native code. Avoid redundant wrappers, aliases, validation and boilerplate.

## Value semantics and copying

- Model domain behavior independently of storage. Implement collection operations only when indexing,
  iteration, length and truthiness have domain meaning. Prefer generated equality and consistent hashing.
  Justify custom or cross-type equality. Frozen fields can still contain mutable or unhashable data.
- Convert to explicitly typed records at serialization boundaries. Keep legacy input adapters isolated.
  Prefer lazy iteration when it preserves the required behavior.
- Reuse immutable objects. Copy only for independent identity, mutable state isolation or documented snapshots.
  Preserve dynamic types unless intentionally converting. Use `dataclasses.replace` for changed dataclasses
  and `model_copy` where its validation and copying behavior fits. Check whether nested state is shared.
  Keep serialization tools such as `asdict` and `model_dump` out of copying and reconstruction.

## Before review

Run `python -m scripts.ci` with development dependencies installed. Cover public imports, annotations,
invalid inputs and reader/writer round trips with tests. Review semantic compatibility beyond the automated checks.
