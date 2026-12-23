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

## Architecture and imports

- Keep the first-party dependency graph acyclic. Shared contracts must be independent of their consumers.
  Fix cycles by moving responsibilities or inverting dependencies.
- Use eager module-level imports. Document concrete exceptions to `PLC0415`. Keep conditional dependency
  selection at integration boundaries and report missing required dependencies. Reserve dynamic imports
  for runtime-selected modules. Never hide cycles behind local imports, deferred annotations or typing guards.
- Prefer runtime imports and check that annotations resolve. Review any `TYPE_CHECKING` guard individually.
  Avoid blanket `TC` fixes. For justified lazy loading use a sorted static `__lazy_modules__` list after future
  imports and before ordinary imports. Test both eager and deferred behavior.
- Use `Self` from `_compat` for methods that preserve the receiver type. Derive literal choices with
  `get_args(Alias)` on this Python baseline. Runtime introspection alone does not validate input.

## Public contracts

- Put a static, explicit, alphabetized `__all__` immediately after imports in public modules and API initializers.
  Use conventional imports. Prefix internal modules and private definitions with an underscore.
- Expose each authoritative domain type through a supported public import path. Fix ownership by relocating
  the definition or intentionally re-exporting the same object. Keep one definition per concept.
- Never add substitute types, wrappers, protocols, aliases or conversions to work around visibility.
  Reserve compatibility adapters for established public contracts. Consume public dependency APIs.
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

## Records and serialization

- Use named fields for distinct values, including return values and nested records. Prefer keyword-only
  dataclasses with named construction. Keep positional representations for public interoperability,
  external protocols and mathematical pairs. Preserve the positional contract of `IncludeRouteFrame`.
- Use `TypedDict` for dictionary contracts at boundaries and express key presence separately from nullability.
  Prefer explicit parameters for owned signatures. Reserve open mappings for dynamic keys.
- Preserve domain types until serialization. Access known fields directly. Reserve reflection for generic
  operations. Give collection inputs the weakest interface that supports the required operations.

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
