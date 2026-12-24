---
type: playbook
status: active
scope: python
verified: 2026-08-05
tags:
  - python
  - codex
  - implementation
---

# Implementation Playbook

## 1. Frame the change

- Express success as observable behavior.
- State assumptions that could alter API, architecture, or tests.
- Select context through [[Python Guidelines Context Map]].
- Identify the smallest test, command, or inspection that can prove each step.
- Translate absolute requirements such as "every endpoint", "all operations",
  and "every step" into a finite acceptance matrix before editing.

## 2. Inspect locally

- Find the entry point, existing tests, domain types, error mapping, settings, and local conventions.
- Prefer an existing local pattern if it satisfies the strict guidance.
- Note unrelated defects but do not fix them without scope.

### FastAPI endpoints and FastStream subscribers

1. Trace the handler through its router, providers, canonical factories and
   registered exception handlers. Compare nearby handlers for repeated work.
2. Assign construction, translation, transaction completion, cleanup and
   final rendering to their owners using [[Dependency Injection]].
3. Reuse or compose typed providers. Keep validation, the service call and
   successful response mapping in the handler. Follow [[FastAPI Guidelines]]
   or [[FastStream Guidelines]] for the active resolver.
4. Trace a failure through the actual entry point. Check the reply or
   delivery outcome, transaction result and cleanup against the contract.

## 3. Establish evidence

- For a bug fix, reproduce the defect with a focused failing test and
  complete the test-only RED checkpoint before editing production code.
- For new behavior, write a focused test for the required outcome.
  Complete the test-only RED checkpoint under
  [[Workflow and Quality Gates#Non-negotiable workflow]] before editing production code.
- Refactor: capture behavior before changing structure.

## 4. Implement minimally

- Make the smallest behavior-preserving or behavior-producing edit.
- Keep domain logic independent from framework and infrastructure details.
- Use explicit typed contracts for structured data.
- Centralize settings and transport error mapping at application boundaries.
- Extract a cohesive phase when it makes the caller clearer or when it
  centralizes repeated domain knowledge. Follow [[Code Readability]].
- When minimal code is required, compare a direct edit with the proposed
  abstraction and choose the smaller design that satisfies the acceptance
  matrix.

### Review readability

1. Aim for 1–5 lines of logic per new or materially changed production function.
   Follow [[Code Readability]] to count logic inside calls and constructors.
   Extract and name a meaningful action even when it has only one caller.
2. Flatten branches with guard clauses and keep exception handling close to
   its operation. Name extracted guards and factories for the failure they own.
3. Check names, abstraction level and the reason for each helper. Verify
   that splitting preserved error, cleanup and transaction behavior.

## 5. Verify progressively

1. Rerun the focused behavior test and apply [[Test Quality Rubric]] to each
   new or materially changed test.
2. Run the related module or package tests. For features, follow the
   [[Test Quality Rubric#Post-implementation mutation protocol]] after both
   test runs pass.
3. Run broader tests when risk or project practice requires them.
4. Run `ruff`, `mypy`, and `basedpyright` on the changed scope.
5. Inspect the final diff with read-only Git commands such as `git diff` and
   `git status`. Compare every changed line and every accepted requirement
   against the acceptance matrix.

## 6. Hand off

Report the outcome under [[Workflow and Quality Gates#Mandatory acceptance]]
along with the following evidence.

- Observable outcome
- Files changed
- Tests and quality checks run
- Checks not run and exact reason
- Remaining risk or source ambiguity

Complete authorized Git delivery under [[Git and Review]].
