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

- Split production functions after four logical operations. Use guard clauses
  to keep the normal path flat. Use descriptive verb phrases for names and
  `raise_if_<condition>` for extracted guards that raise a specific exception.
- Apply the limit to new or materially changed production functions, methods
  and async functions, including private helpers. Apply the flatness and
  naming rules to tests and keep their setup, action and assertions together.
- Prefer early `return`, `raise`, `continue` or `break` for guard conditions.
  Remove an `else` or `elif` after an unconditional exit when it simplifies
  the flow. Use guards or extract cohesive work to simplify nested loops
  and branches.
- Give each function one responsibility at one level of abstraction. At five
  operations, extract a cohesive phase with a useful name even if it has one
  caller. Preserve operation order and observable behavior.
- Keep each `try` around the work its handlers own. Use sibling handlers for
  distinct exceptions from the same operation. Split independent recovery
  into sequential blocks or named operations. Preserve cause, catch scope,
  cleanup, transaction ownership and cancellation. Use existing scoped
  providers for shared policies where appropriate. See [[Dependency Injection]].
- Name the operation and what it acts on, using the repository's conventions.
  Use precise verbs such as `calculate_available_quota` or
  `release_expired_reservations`. Name predicates with `is_`, `has_` or
  `can_` when appropriate. Use a longer name when it adds meaning. Preserve
  established public names, protocol and framework overrides, properties and
  Python special methods.

## Counting logical operations

- Count each meaningful action or control decision. A guard and its immediate
  exit count together. Count substantive work within a branch, loop, handler
  or cleanup separately from its decision. A `try` or `finally` keyword adds
  no operation by itself.
- A call and the assignment of its result count together. A multiline
  constructor using prepared values counts once. Count independent lookups,
  calculations, decisions and effects inside arguments or expressions.
  Returning an already prepared value adds no operation. A return expression
  that performs work counts that work.
- Exclude comments, docstrings, whitespace, signatures, decorators and line
  wrapping. Read the function's behavior to confirm the count.

### Four and five operations

Loading a draft, rejecting its absence, building a submission and saving
it are four operations. Adding a notification would make five. Extract
preparation as one meaningful phase.

```python
async def submit_order(order_id: UUID) -> Submission:
    submission = await prepare_order_submission(order_id)
    await save_order_submission(submission)
    await publish_order_submission(submission)
    return submission


async def prepare_order_submission(order_id: UUID) -> Submission:
    draft = await load_order_draft(order_id)
    if draft is None:
        raise OrderDraftNotFoundError(order_id)
    return Submission(
        order_id=order_id,
        customer_id=draft.customer_id,
        items=draft.items,
    )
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
- Do not disguise operations in dense expressions, use step-number helpers,
  add forwarding functions or introduce classes solely to meet the limit.
- Do not use generic raising helpers that hide the failure condition or
  duplicate an existing error policy.

Related: [[Clean Code and Architecture]] · [[Python Module Organization]] ·
[[Interpretation Notes#Function readability]]
