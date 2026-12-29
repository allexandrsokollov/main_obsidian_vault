---
type: interpretation-register
status: active
source_revision: 885b4e41af02a3c432de5086e74d3bd347cc70ca
tags:
  - python
  - ambiguity
  - provenance
---

# Interpretation Notes

This register makes source ambiguity explicit instead of silently inventing policy.

## Local retrospective extensions

[[Integration Boundaries]] records local collaboration preferences extracted
from a 2026-07-31 retrospective about shared-library, NATS, correlation, and
telemetry work. It extends the pinned upstream Python guidance; it does not
claim upstream provenance or change the upstream source wording. Explicit user
requirements and closer repository instructions retain precedence.

A 2026-08-05 retrospective added further local execution rules to
[[Workflow and Quality Gates]], [[Linting and Type Checking]],
[[Integration Boundaries]], [[Typing and DTO Contracts]],
[[Observability and Logging]], [[Implementation Playbook]], and
[[Codex Context Continuity]]. These rules require trustworthy verification
provenance, diagnostic sensitivity checks, explicit cross-boundary contracts,
minimal semantic DTOs, observable logging acceptance criteria, and a correction
checkpoint after repeated redesign. They are local collaboration policy, not
claims about the pinned upstream source.

A 2026-09-22 retrospective added strict RED-before-GREEN checkpoints, canonical
registry gates for shared contracts, correction rebaselining, and routed
Hyperdrive delivery and live-acceptance guidance. These are explicit local
collaboration preferences derived from repeated task steering, not upstream
Python guidance.

A 2026-09-28 instruction update added targeted mutation testing after feature
implementation and baseline test success. The changed production behavior is
the default mutation scope; relevant surviving and uncovered mutants require
stronger tests or an explicit disposition. This is a local collaboration
preference, not wording or a universal score threshold from the pinned upstream
Python guidance.

## Effective tests

The [[Upstream Sources#Effective tests|supplied field guide]] supplements the
pinned Python rules. The guide specifies one pytest process per suite, no
sharding, unchanged skip rules and 60% minimum application line coverage for
the two services it covers. Other suites keep their own execution and coverage
requirements.
The guide's fixture names, timings and tuning experiments are examples.

[[Testing Strategy]] adopts the cleanup guarantees in the NATS example.
The example's `except BaseException` conflicts with
[[Clean Code and Architecture#Forbidden]]. Use scoped cleanup that preserves
cancellation and propagates failures. [[Test Performance Evidence]] keeps case
removal separate from speed work even when a test scores poorly.

## Tracing standard integration

The user approved integration of the revision 1.3 standard on 2026-10-01.
[[Tracing Sources]] records its immutable supplied snapshot and coverage.
[[Distributed Tracing]], [[Python OpenTelemetry Integration]], and
[[Tracing Acceptance]] adopt its applicable rules as scoped Python microservice
guidance. The original remains **Proposed**; active vault notes do not assert
approval of a dependency set, platform service template, or live deployment.
Explicit user requirements and closer target-repository instructions retain
their existing precedence. Compatibility changes still require their own
explicit contract/migration evidence under [[Integration Boundaries]].

Local adaptations:

- **Manifest revision:** source section 19 retains standard_revision 1.2 inside
  a revision 1.3 document. The derived manifest uses 1.3. The snapshot is unchanged.
- **Broad exception example:** section 14.2 demonstrates tracing classification
  with a sole except Exception handler. Its diagnostic intent is retained, but
  executable target code follows [[Clean Code and Architecture]]: handle known
  narrow failures first, permit a broad fallback only at a justified boundary,
  and preserve cause or re-raise. Do not turn this qualified rule into an absolute
  ban or copy the sketch as a contrary public exception contract.
- **ContextVar storage:** a canonical module-level declaration is compatible
  with execution-scoped bindings. The prohibition on shared request state
  concerns shared mutable module/static values, not declaration of the ContextVar
  key. OTel active state remains separate; clearing one store does not clear both.
- **Business outcomes:** the application-span outcome policy does not rewrite
  domain exceptions, public HTTP errors, retries, or broker acknowledgement.
  Preserve contracts and implement the selected telemetry policy at its owner.
- **Supported choices:** link-based messaging is the preferred default, while
  exclusively single-message parentage is permitted. Batch creation/processing,
  deferred continuation, and suppressed-HTTP propagation alternatives retain
  their documented choices and required assertions. Choosing an allowed option
  is not a MUST exception; outbox carrier persistence remains SHOULD.
- **Version and verification scope:** the source's SemConv review target and
  tagged SDK/FastStream observations are provenance, not recommended pins or
  evidence about another release. Documentation verified dates record identity,
  coverage, and retrieval checks. Real compatibility and ingestion are separately
  established through [[Tracing Acceptance]].

This extension is supplemental supplied/local guidance, not wording from the
pinned guidelines-python revision. Framework-specific rules are selected only
for the stack/features in scope. Required/Forbidden, SHOULD overrides, MAY
choices, and approved MUST exceptions retain their distinct meanings.

## Python module organization

[[Python Module Organization]] is a local synthesis rather than a summary of
the pinned upstream repository. PEP 8 supplies the import groups, module dunder
placement, naming, and public-interface conventions. The Python tutorial and
Google Python Style Guide support the import-time and executable-module rules.

The preference for reader flow, the split indicators, and the rejection of a
fixed file-length threshold are local design judgments. They apply after
explicit user requirements and repository-local conventions, and they do not
justify changing an established public API merely to reorder a file.

## Application layers

The user selected the layout from “Структура python проектов”.
[[Clean Code and Architecture#Python project layout]] uses the local name
`persistence/` in place of the source's tentative `db/`. The three layers
and the SQLAlchemy ORM default are local policy. Existing package names may
express the same boundaries.

The user requires SQLAlchemy for Python queries and repository access and
Alembic for migrations. If an existing project uses another stack such as
Django ORM and Django migrations, surface the conflict before changing
the persistence layer or migration tooling. Follow the precedence rules in
[[Python Guidelines Context Map#Precedence]].

## Typing casts

The local rule in [[Clean Code and Architecture#Forbidden]] extends the
original ban on double casts through `object` to single casts used to bypass
type errors. Even overlapping types can hide a missing dependency. Runtime
conversions and SQL expressions such as `sqlalchemy.cast` have different
semantics and fall outside this rule.

## Linting and type-checking configuration

The `TYPE_CHECKING` rule in [[Linting and Type Checking#Required policy]] is
local policy. [[Python Module Organization#Default order]] still allows
exceptional type-only imports with an independent runtime justification.

The ban on diagnostic suppression comments in
[[Workflow and Quality Gates#Mandatory acceptance]] is local policy.
It covers targeted and blanket directives across languages. It leaves
the configuration baseline below unchanged.

Keep the mypy `plugins` key in `[tool.mypy]` so relevant plugins apply to
production and test code rather than only a test override. Package paths,
first-party module names, applicable framework plugins, and the declared
Python version must match the repository without reducing the production or
test scope.

BasedPyright supplements rather than replaces mypy. Its minimum profile uses
basic mode and keeps `reportInvalidCast = "error"` active. Only
`reportArgumentType`, `reportCallIssue`, and `reportIndexIssue` may be disabled
because strict mypy owns those overlapping checks and they can produce false
positives for Pydantic runtime defaults. Enabling those diagnostics or a
broader checking mode is stricter; disabling another basic-mode diagnostic or
lowering the invalid-cast diagnostic is not.

## Function argument threshold

The upstream typing guide contains conflicting phrasings:

- its core principles and section title say to use a DTO when a function has more than five arguments;
- the section body says more than four arguments;
- its bad example has five arguments and is replaced by a DTO.

Vault interpretation: for a business operation with **five or more parameters**, group related data into a DTO. This follows the stricter body text and example. For a narrow helper, apply judgment from [[Clean Code and Architecture]] and surface any public-API impact.

## Function readability

The local Python rule in [[Code Readability]] deliberately favors very small
functions. Giving even a single-use action a precise name gives an LLM more
words to connect the caller to the domain behavior. More definitions and type
annotations increase code size, and a human reader may need to jump between
functions. Each name should justify that extra navigation by explaining
something the caller would otherwise have to infer. File boundaries still
follow [[Python Module Organization#When to split the module]].

The hook detects a third handler level and suggests functions for review.
Check the actual lines of logic, names and extraction boundaries by reading
the code. Preserve exception policy, cleanup and transport behavior when
refactoring.

## Exception handling examples

The handler ordering and examples in [[Clean Code and Architecture#Shared exception translation]]
and [[Django and DRF Guidelines#Handling multiple lookup failures]] are local
guidance. The application exception names are illustrative. See
[Python exception handling](https://docs.python.org/3/tutorial/errors.html#handling-exceptions),
[Django exceptions](https://docs.djangoproject.com/en/5.2/ref/exceptions/) and
[HTTPX exception hierarchy](https://www.python-httpx.org/exceptions/#the-exception-hierarchy)
for the underlying behavior.

## Dependency ownership

[[Dependency Injection]], [[FastStream Guidelines]] and
[[FastAPI Guidelines#Request dependencies]] express local design choices.
The framework provides a scope around handler execution. Choosing that
scope for shared error translation depends on the meaning of the exception
across all enclosed operations. A typed HTTP translation can live in an HTTP
provider while a single registered handler serializes it. Existing public
contracts take precedence over the default example schema. See
[[Upstream Sources#Supplemental framework dependencies]] for lifecycle
behavior independent of the pinned Python guide.

## Framework precedence

- FastAPI configuration uses `pydantic-settings`; Django configuration uses Django's settings module and explicit environment conversion.
- FastAPI domain code must not raise `HTTPException`; Django/DRF domain code must not raise `APIException` or `ValidationError`.
- Django guidance explicitly prefers reusable exception categories with specific error codes. FastAPI examples sometimes show entity-specific subclasses. Follow the applicable framework note and preserve stable error codes.

## Summary boundary

The vault compresses rules for retrieval and does not reproduce every upstream example. When exact syntax or wording matters, open the pinned file in [[Upstream Sources]].

## Git execution boundary

The pinned upstream workflow forbids an AI agent from running any Git command.
The vault adopts the current-authorization boundary in [[Git and Review]] as
local collaboration policy. Agents carry out authorized Git and review-request
delivery. A human performs approval and merge. The closest repository
instructions and current task limits determine which delivery steps are in scope.
