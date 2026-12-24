---
type: playbook
status: active
scope: python
verified: 2026-10-01
tags:
  - python
  - codex
  - review
---

# Review Checklist

Review for correctness and observable risk before style. Load the applicable notes from [[Python Guidelines Context Map]].

## Behavior and contracts

- [ ] The implementation matches the requested behavior and preserves unrelated behavior.
- [ ] Public signatures, response bodies, messages, and persisted effects are intentional.
- [ ] Failure paths have stable domain meaning and do not leak internals.
- [ ] Structured data uses explicit, precise types.

## Architecture

- [ ] Business rules are separate from HTTP, ORM, settings, and provider details.
- [ ] Functions and classes have cohesive responsibilities.
- [ ] When file structure is in scope, the module follows
  [[Python Module Organization]] and performs no surprising import-time work.
- [ ] Side effects are isolated from complex branching.
- [ ] Exception translation happens at a boundary and preserves cause.
- [ ] New or materially changed production functions target 1–5 lines of logic.
      Count decisions and calculations inside calls and constructors. Pure
      coordination can have zero. Each helper names an action at the call site.
- [ ] Guard clauses keep the normal path flat. Exception handling scopes
      preserve cleanup and failure behavior.
- [ ] Names communicate the operation and its subject. Extracted exception
      guards and factories follow [[Code Readability]].
- [ ] New abstractions name a cohesive phase or remove repeated knowledge.

## Tests

- [ ] New, materially changed, or suspect tests are assessed with
  [[Test Quality Rubric]], with meaningful behavior and defect sensitivity
  reviewed before the total score.
- [ ] Tests prove observable behavior through a real entry point where practical.
- [ ] Relevant negative paths and side effects are asserted.
- [ ] Contract assertions are complete enough to detect drift.
- [ ] Internal collaborators are not mocked without a boundary reason.
- [ ] Tests are deterministic, isolated, and clearly structured.

## Framework-specific

- [ ] FastAPI settings and error handling follow [[FastAPI Guidelines]], if applicable.
- [ ] For [[Dependency Injection]], check which failures reach `yield`,
      whether every enclosed operation shares the translation policy, and
      who completes the transaction and releases resources on each exit.
- [ ] For [[FastStream Guidelines]], verify RPC replies and event retry or
      acknowledgment behavior separately through the registered subscriber.
- [ ] Django/DRF settings and error handling follow [[Django and DRF Guidelines]], if applicable.
- [ ] Endpoints/views remain thin.

## Integration boundaries

- [ ] Shared infrastructure uses its canonical owner and production entry point.
- [ ] Tests use the same construction or configuration path as production.
- [ ] Transport fields, overrides, fallbacks, and downstream consumers are
      inventoried before compatibility changes.
- [ ] Cross-service defect evidence reaches the boundary where the failure occurs.

## Quality gates

Apply [[Workflow and Quality Gates#Mandatory acceptance]] to the entire change.

For tracing/context/native-log changes, also review [[Distributed Tracing]],
the applicable sections of [[Python OpenTelemetry Integration]], and
[[Tracing Acceptance]]. Check single ownership, context isolation, actual
carriers and native records, selected policy choices, and visibly separate
overrides/exceptions. A configured instrumentor or backend screenshot alone
does not establish conformance.

- [ ] Relevant tests pass.
- [ ] `ruff` passes without weakened rules.
- [ ] `mypy` passes without broad escapes.
- [ ] `basedpyright` passes with the required mode, paths, and invalid-cast diagnostic.
- [ ] No comment suppresses a type check or lint rule, even for one line.

Report actionable findings with file and line, expected impact, and the smallest credible correction. If there are no findings, state that explicitly and mention any verification gap.
