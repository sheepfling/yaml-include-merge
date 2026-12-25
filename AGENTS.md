# Python engineering policy

## 1. Scope and principles

Apply these rules to implementation and review. Prefer explicit contracts, validated domain types,
one authoritative definition and straightforward native code. Document and justify exceptions.

## 2. Python baseline and tooling

Python 3.10 is the project minimum. Keep package metadata, Ruff, strict Pyright and the CI matrix aligned.
Do not raise the minimum for style. Use supported syntax in the package, examples, scripts and tests.
Enforce mechanical rules with tooling and verify semantic contracts with tests and review.

## 3. Public API and visibility

- Put a static, explicit, alphabetized `__all__` immediately after imports in public modules and API initializers.
  Use conventional imports. Prefix internal modules and private definitions with an underscore.
- Expose each authoritative domain type through a supported public import path. Fix ownership by relocating
  the definition or intentionally re-exporting the same object. Keep one definition per concept.
- Never add substitute types, wrappers, protocols, aliases or conversions to work around visibility.
  Reserve compatibility adapters for established public contracts. Consume public dependency APIs.

## 4. Module architecture and imports

- Keep the first-party dependency graph acyclic. Shared contracts must be independent of their consumers.
  Fix cycles by moving responsibilities or inverting dependencies.
- Use eager module-level imports. Document concrete exceptions to `PLC0415`. Keep conditional dependency
  selection at integration boundaries and report missing required dependencies. Reserve dynamic imports
  for runtime-selected modules. Never hide cycles behind local imports, deferred annotations or typing guards.
- Prefer runtime imports and check that annotations resolve. Review any `TYPE_CHECKING` guard individually.
  Avoid blanket `TC` fixes. For justified lazy loading use a sorted static `__lazy_modules__` list after future
  imports and before ordinary imports. Test both eager and deferred behavior.

### Environment variables and configuration

- Declare each application setting once in a discoverable schema. Use public typed constants for names
  callers need. Pydantic Settings may own these declarations directly without parallel constants.
- Resolve and validate typed configuration at the application boundary. Pass values explicitly.
  Keep process environment reads out of library code. Dotenv files are input data.
- Keep resolved secrets out of logs, representations, diagnostics, command arguments and artifacts.
  Pass secrets only to consumers that need them.

### Module-level constants and state

- Default to private, immutable constants. Use `_UPPER_CASE` for module-private names and `UPPER_CASE`
  for intentional exports. Annotate with `Final` and a meaningful type. Use immutable collections
  when stability matters. `Final` only prevents static reassignment.
- Shared constants such as `DELETE` and `DEFAULT_INCLUDE_SEARCH` are exports of private implementation
  modules for sibling imports under strict Pyright. They remain outside the package API.
- Justify mutable globals, caches, registries and singletons. Document ownership and lifetime.
  The public include default setter replaces an immutable profile for future loads only.
  Keep traversal budgets and mutable format registries scoped to their owners.

## 5. Static typing

- Annotate parameters, returns, fields and public attributes. Accept the least restrictive interface that works.
  Return the most precise supported type. Reserve `object` for arbitrary values. Resolve typing errors at their source.
- Use built-in generics, collection interfaces, union syntax with `|`, explicit `typing.TypeAlias` declarations
  and `TypeVar` with `Generic` for generic classes. Use `_compat.TypeVar` for type parameters with defaults.
- Name aliases in PascalCase and prefix module-private aliases with an underscore. Export supported aliases through
  `__all__`. Use concrete types for construction, inheritance and runtime checks.
- Use `Self` from `_compat` for methods that preserve the receiver type. Derive literal choices with
  `get_args(Alias)` on this Python baseline. Runtime introspection alone does not validate input.

## 6. Domain modeling and validation

- Parse boundary input once into meaningful domain types. Centralize invariants and dispatch.
  Use literals, enums, typed records and explicit variants where they prevent invalid states.
- Use named fields for distinct values, including return values and nested records. Keep positional
  representations for public interoperability, external protocols and mathematical pairs.
  Preserve the positional contract of `IncludeRouteFrame`.
- Use `TypedDict` for dictionary contracts at boundaries and express key presence separately from nullability.
  Prefer explicit parameters for owned signatures. Reserve open mappings for dynamic keys.
- Model domain behavior independently of storage. Implement collection operations only when indexing,
  iteration, length and truthiness have domain meaning. Prefer generated equality and consistent hashing.
  Justify custom or cross-type equality. Frozen fields can still contain mutable or unhashable data.

## 7. Implementation and domain behavior

- Preserve domain types until serialization. Access known fields directly. Reserve reflection for generic
  operations. Prefer lazy iteration when it preserves the required behavior.
- Convert to explicitly typed records at serialization boundaries. Keep legacy input adapters isolated.
  Avoid redundant wrappers, aliases, validation and boilerplate.
- Reuse immutable objects. Copy only for independent identity, mutable state isolation or documented snapshots.
  Preserve dynamic types unless intentionally converting. Use `dataclasses.replace` for changed dataclasses
  and `model_copy` where its validation and copying behavior fits. Check whether nested state is shared.
  Keep serialization tools such as `asdict` and `model_dump` out of copying and reconstruction.

## 8. Dataclasses and Pydantic v2

- Prefer generated constructors, frozen slotted value objects and keyword-only options where appropriate.
  Snapshot mutable inputs and keep runtime and static signatures aligned.
- If Pydantic is needed, use v2 native validation and serialization, annotated fields with descriptions,
  validated defaults and explicit requiredness. For controlled schemas prefer forbidden extras.

## 9. Exceptions

Preserve structured diagnostics and chained causes. Keep diagnostic data stable and standard exception behavior intact.

## 10. Documentation and compatibility

- Write concise Google-style docstrings for packages, modules, classes, construction, functions, methods and properties.
  Explain behavior, side effects, constraints and exceptions where relevant.
- Preserve supported imports, signatures, type guarantees, exceptions, validation and serialized forms.
  Treat environment names, defaults, precedence, requiredness, parsing and observable state lifetime
  as contracts when supported. Call out breaking changes explicitly.

### Structured return values

Document structured returns in the docstring of every public function, method and private helper.
Explain what callers receive in domain terms. Repeating the annotation is insufficient.

- For mappings, describe what each key identifies and what its value represents. Explain missing keys
  and empty results when callers need to distinguish them.
- For collections, describe the elements and any guarantees about order, duplicates or uniqueness.
  State units, index origins and the meanings of sentinel values where applicable.
- Prefer a `NamedTuple` when a fixed tuple has distinct fields and callers rely on unpacking.
  For positional contracts, document each position in order. Preserve existing public contracts.

During review, check that a caller can interpret the result without reading the implementation.
The pytest check in `tests/test_return_docs.py` catches missing docstrings on common collection returns.
Reviewers check the meaning of the prose and any return types the check does not recognize.

## 11. Review checklist

- Check public imports, annotations, dependency direction, invalid inputs and reader/writer round trips.
- Verify configuration ownership, precedence, missing values, secret handling and environment isolation.
  Review new module state for necessity, mutability, lifetime and leakage between loads.
- Run `python -m scripts.ci` with development dependencies installed. Test on 3.10 and newer supported interpreters.
  Review semantic compatibility beyond the automated checks.
