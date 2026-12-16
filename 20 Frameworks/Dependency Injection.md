---
type: framework-guideline
status: active
scope: python
verified: 2026-12-16
tags:
  - python
  - dependency-injection
  - error-handling
---

# Dependency Injection

Use with [[FastAPI Guidelines]] for HTTP and [[FastStream Guidelines]] for
messages. The examples use illustrative application types. Follow the
repository's Python version and the dependency resolver in the actual router.

## Provider choice

- Prefer framework injection and reusable `Annotated[T, Depends(provider)]`
  aliases for services, repositories, clients, sessions and scoped context.
  Compose providers when a service needs several resources.
- Prefer a single `yield` when a provider owns cleanup or shared error handling.
  Catch only failures it can translate consistently across the enclosed work.
  Use `return` for simple construction.

## Required

- Inspect existing providers and canonical factories first. Centralize repeated
  construction there. Inject ready-to-use objects and keep framework types out
  of domain logic. Keep actor, correlation and session state local to the
  request or message.
- Compare neighboring handlers. Centralize identical exception policies once.
  Keep operation-specific recovery with the code that knows what the failure
  means. Follow [[Clean Code and Architecture#Shared exception translation]].
- Set up before yielding exactly once. Treat setup failure separately. A
  handler exception reaches an entered generator at `yield` only if it escapes
  the handler and intervening scopes.
- Re-raise with `raise` or translate with `raise ... from exc`. Let unrelated
  failures and cancellation propagate. Release owned resources on success,
  error and cancellation using a context manager or `finally`.
- Give one layer responsibility for transaction completion. Let a failure
  reach that owner when rollback is required. Verify whether a handled
  failure should commit partial state. Returning an error object looks like
  normal completion to the surrounding context manager.
- Render transport errors once at the registered application boundary.
  Preserve status, code, safe public message and envelope. Log each failure
  once at the owning boundary.

## Forbidden

- Do not duplicate provider construction in handlers or add a second commit,
  rollback or close when a resource manager already owns it.
- Do not swallow a failure at `yield`, return a fallback from the generator,
  or expose provider diagnostics to callers.

## Choosing the translation boundary

An exception caught at `yield` can originate anywhere inside the scope.
If two clients raise the same `RemoteError` but only one lookup treats a
missing record as an empty result, handle that case at the specific call.
A generator catching every `RemoteError` would also intercept the other
client's failures. Prefer short database scopes around the work that needs
them. Keep a transaction open across remote I/O only when consistency or
ordering requires it.

## Verification

- Exercise the real route or subscriber with production providers. Replace
  only the external boundary needed to force a failure. Cover success, setup
  failure, a known handler failure and an unrelated exception. Check the
  complete public result and the absence of leaked details.
- Where applicable, verify teardown failure, cleanup on cancellation,
  committed or rolled-back state, and isolation across concurrent requests
  or messages. Check the original cause when translating.

Related: [[Integration Boundaries]] · [[Testing Strategy]] · [[Interpretation Notes#Dependency ownership]]
