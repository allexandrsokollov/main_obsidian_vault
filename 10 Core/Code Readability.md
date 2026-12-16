---
type: guideline
status: active
scope: python
verified: 2026-12-16
tags:
  - python
  - readability
  - control-flow
  - naming
  - error-handling
---

# Code Readability

## Required

- Split production functions into small actions. Aim for 1–5 lines of logic.
  Exclude routine calls and object construction. Count decisions and calculations
  inside arguments. Name each action with a precise verb and its subject, even
  for a single caller. Use guard clauses and `raise_if_<condition>` for
  extracted exception guards.
- Apply this rule to new or materially changed production functions, including
  methods, async functions and private helpers. Apply the flatness and naming
  rules to tests and keep their setup, action and assertions together.
- Prefer early `return`, `raise`, `continue` or `break` for guard conditions.
  Remove an `else` or `elif` after an unconditional exit when it simplifies
  the flow. Use guards or extract cohesive work to simplify nested loops
  and branches.
- Give each function one responsibility at one level of abstraction. Extract
  a named action before adding a sixth line of logic. Split earlier when a
  name would explain a domain rule hidden inside a larger function. Preserve
  execution order and observable behavior. These names give LLMs more context
  about what the code does. Extra definitions and type annotations add code
  and can make the flow harder for people to follow, so each name should
  explain something a reader would otherwise have to infer.
- Keep each `try` around the work its handlers own. Use sibling handlers for
  distinct exceptions from the same operation. Split independent recovery
  into sequential blocks or named operations. Preserve cause, catch scope,
  cleanup, transaction ownership and cancellation. Use existing scoped
  providers for shared policies where appropriate. See [[Dependency Injection]].
- Choose names that explain what happens at the call site. Include a condition
  or result when it distinguishes the action. For example, `release_expired_reservations`
  tells the reader which reservations are released. `process_items` leaves
  that decision hidden. Use `is_`, `has_` or `can_` for predicates where
  appropriate. Preserve established public names, protocol and framework
  overrides, properties and Python special methods.

## Counting lines of logic

- Count each distinct decision, calculation or transformation as one line of
  logic. A guard and its immediate exit count together. Count the logic in
  a branch, loop, handler or cleanup separately. Packing independent decisions
  into one expression leaves their count unchanged.
- Calls, awaits, construction from prepared values, simple assignments and
  returns add zero by themselves. Count any logic inside them. For example,
  `Order(total=total)` adds zero and `Order(total=price * quantity)` adds one.
  A function that only coordinates named calls may have zero lines of logic.
- Ignore signatures, type annotations, decorators, comments, docstrings,
  whitespace and line wrapping. Read the behavior to confirm the count.

### Naming a calculation used once

The guard in `prepare_order_submission` counts as one line. Loading the draft
and building the submission add none. The helper makes the unit of the total clear at
the call site even though the calculation fits inside the constructor.

```python
async def prepare_order_submission(order_id: UUID) -> Submission:
    draft = await load_order_draft(order_id)
    if draft is None:
        raise OrderDraftNotFoundError(order_id)
    return Submission(
        order_id=order_id,
        total=calculate_order_total_in_cents(draft),
    )


def calculate_order_total_in_cents(draft: OrderDraft) -> int:
    subtotal = draft.unit_price_in_cents * draft.quantity
    return subtotal - draft.discount_in_cents
```

## Exception guards and factories

- Extract a guard when its condition repeats or a complex multiline exception
  construction interrupts the workflow. Prefer `raise_if_<condition>`.
  The guard returns `None` when the condition is absent and raises the
  specific exception when it is present. Keep a simple local guard inline
  when its predicate and exception are easy to read.
- Extract a factory when callers share the exception construction and each
  caller owns its own decision to raise. Return the concrete exception type.
  Centralize the stable code, message and metadata. Chain the original
  exception at the translation boundary with `raise ... from exc`.

```python
def raise_if_insufficient_quota(request: ReservationRequest, quota: Quota) -> None:
    if request.quantity > quota.available:
        raise InsufficientQuotaError(
            resource=request.resource,
            requested=request.quantity,
            available=quota.available,
        )


def build_order_not_found_error(order_id: UUID) -> OrderNotFoundError:
    return OrderNotFoundError(
        order_id=order_id,
        code="ORDER_NOT_FOUND",
        message="The requested order does not exist.",
    )


async def load_order(order_id: UUID) -> Order:
    try:
        return await repository.get(order_id)
    except NoResultFound as exc:
        raise build_order_not_found_error(order_id) from exc
```

## Forbidden

- Do not nest three or more `try` blocks with `except` or `except*` clauses within
  the same function, class or module scope. Count nesting through all suites
  in the enclosing blocks. Cleanup-only `try/finally` adds no handler level.
  Nested function and class declarations begin separate scopes.
- Do not hide logic in dense expressions, use step-number helpers,
  add forwarding functions or introduce classes solely to meet the limit.
- Do not use generic raising helpers that hide the failure condition or
  duplicate an existing error policy.

Related: [[Clean Code and Architecture]] · [[Python Module Organization]] ·
[[Interpretation Notes#Function readability]]
