---
type: guideline
status: active
scope: python
source_revision: 885b4e41af02a3c432de5086e74d3bd347cc70ca
verified: 2026-12-19
tags:
  - python
  - testing
---

# Testing Strategy

## Testing target

Tests should prove externally observable behavior and remain useful through internal refactoring.

Judge each new, materially changed, or specifically reviewed test with
[[Test Quality Rubric]]. Treat protection of meaningful behavior and proven
sensitivity to broken production logic as the primary evidence; the aggregate
score is secondary.

Before choosing fixtures, name a defect a caller would notice. Identify the
starting state, request, exact result, required and forbidden effects, and the
assertion that would catch that defect.

For suite speedups, follow [[Test Performance Evidence]]. Find the guide's
worked examples and optimization recipes in [[Upstream Sources#Effective tests]].

## Preferred entry points

- HTTP endpoints
- Message handlers
- CLI commands
- Public service interfaces

Exercise the path real callers use so routing, validation, business logic, serialization, and infrastructure integration are covered where relevant.

Choose the shortest real path that can expose the defect. Call a public
function for a calculation. Exercise the registered route with the caller's
headers and encoded input for validation, permissions or reply shape. Use a
live broker for delivery guarantees. Start a fresh process or an empty database
when startup or first installation is the behavior under test.

## Dependencies

- Use real internal databases, caches, brokers, and other owned infrastructure when the scope depends on them.
- Use isolated environments or test containers where practical.
- Mock boundaries outside your control: third-party APIs, providers, expensive systems, and hard-to-reproduce external failures.
- Do not mock core internal collaborators by default.
- Match the external interface and relevant errors in a test double. When a
  request must be rejected before I/O, make unexpected access fail immediately
  and assert the exact refusal.

## Fixture ownership

- Make expensive fixtures opt-in and lazy. Keep them in the smallest suite
  that needs them. Use factories with small, explicit overrides so the test
  shows which inputs matter. A pure calculation needs no database.
- Share a disposable server, immutable template or healthy pool only across
  compatible cases. Keep async clients on their owning event loop. Give each
  case fresh sessions, mutable objects, mock histories and subscriptions.
  Isolate tenant data, subjects and files. Restore overrides even on failure
  or cancellation.
- Cache immutable inputs by every value that affects the result. Bypass the
  cache for changing inputs and tests of the loader. Build fresh mutable
  values from the cached inputs.
- Batch related seed rows and reads where practical. Preserve defaults,
  triggers, transaction boundaries and the independent observations the case
  relies on.

### Database isolation

| What the case needs | How to isolate it |
|---|---|
| All writes use one injected session and no real commit is required | Roll back an outer transaction. Use savepoints for inner commits and check sequence state separately. |
| Committed data visible to another actor | Use a fresh session on a reusable pool only with a verified reset. Read the result in an independent transaction. |
| Lock contention or a race | Use distinct connections and synchronize the competing operations. For a lock test, confirm from a third connection that the second actor is blocked before releasing the lock. |
| Schema changes, destructive faults, upgrades or uncertain cleanup | Give the case a private database at the required starting revision. Exercise the actual migration or failure. |

Before reusing a writable database, join workers, close sessions and check
for open transactions, borrowed connections and locks. Clear session state.
Restore rows and sequences atomically, then verify the next generated ID in
a reset test. Fail the leaking case and retire the database if cleanup fails.

When introducing reuse, run a writer and a clean reader separately and in
both orders. Verify that the reader sees the original state after a successful
write, a failure after commit and a cancellation during work.

## Waiting for asynchronous work

- Bound each wait and report which signal was missing. Wait for a successful
  readiness operation, callback or committed state. A fixed sleep cannot
  establish progress. Before asserting that nothing happened, establish when
  the operation finished.
- For NATS delivery, subscribe and flush registration before publishing.
  Wait for the callback, drain the subscription and check the payload and
  count. Run cleanup on every exit, including cancellation. Retire a client
  if cleanup fails.
- Keep independent actors concurrent within a race test even in a serial
  suite. Release blocked workers and join or cancel tasks on every exit.
- For retry and expiry logic, advance only the component's clock. Check attempts,
  delays and values just before and at expiry. Keep real deadlines when timing
  is the contract. To test cancellation at a specific step, observe entry first,
  then trigger cancellation. Keep a separate timeout for hangs.

## Scenario requirements

- Keep tests deterministic, isolated, and independent of execution order.
- Control time and randomness explicitly.
- Use factories or builders for repeated entity and request setup.
- Structure each test as Arrange, Act, Assert.
- Name the scenario and expected outcome.
- Prefer one behavior scenario per test.
- Parameterize distinct inputs that share the same action and checks. Keep
  the decisive inputs and expectations visible. Give a different promise its
  own case, such as durable acceptance of a job versus completion by a worker.
- Test several materially distinct success scenarios; a single happy-path
  scenario is insufficient.
- As the behavior under test becomes more complex, the number of success
  scenarios **MUST** increase substantially, not marginally. Cover each
  materially different branch, state, boundary value, and collaborator
  interaction.
- Test several materially distinct negative scenarios; one generic failure
  scenario is insufficient.
- As the behavior under test becomes more complex, the number of negative
  scenarios **MUST** increase substantially, not marginally. Cover each
  validation rule, failure source, invalid state, boundary failure, and
  relevant combination of failures.

Cover relevant negative paths:

- Invalid or missing input
- Permission failures
- Duplicates and conflicts
- Invalid state transitions
- Repeated delivery or duplicate events
- Empty or partial data
- Unexpected 500 behavior for API boundaries

## Assertions

- Assert persisted state, emitted messages, cache changes, audits, and queued work when relevant.
- Protect complete response and message contracts when consumers depend on their shape.
- Do not treat a status code or internal mock call count as sufficient evidence.
- Derive expected values from an example, contract or invariant independently
  of the production serializer. Check the complete success or error response,
  including types, unexpected fields and any required ordering or empty body.

For example, to test “update only the requested VM”, seed two distinguishable
VMs. Check the complete reply, then read both from a fresh transaction. A
no-op fails the target check. A missing filter fails the untouched VM check.

## Anti-patterns

- Tests coupled to private implementation or internal call order.
- Broad fixture magic that hides scenario intent.
- Weak partial assertions that allow contract drift.
- Hidden shared state, order dependence, or uncontrolled randomness.
- Repeated hand-built object graphs instead of a readable factory.

Related: [[Workflow and Quality Gates]] · [[Implementation Playbook]] · [[FastAPI Guidelines]] · [[Django and DRF Guidelines]]
