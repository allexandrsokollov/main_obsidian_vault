---
type: guideline
status: active
scope: python
source_revision: 885b4e41af02a3c432de5086e74d3bd347cc70ca
tags:
  - python
  - clean-code
  - architecture
---

# Clean Code and Architecture

## Design target

Production code should be easy to read, easy to change, and hard to misuse.

## Required

- Prefer explicit, straightforward control flow and intent-revealing domain names.
- Give each function one responsibility and one abstraction level.
- Prefer guard clauses over deep nesting.
- Apply the function size, naming and error extraction rules in
  [[Code Readability]] to new or materially changed functions.
- Use explicit domain models and DTOs for structured data.
- Separate transport schemas, domain entities, and ORM models.
- Keep business logic independent of HTTP, framework, request, and ORM primitives.
- Isolate side effects such as databases, networks, files, and queues from complex policy decisions.
- Raise meaningful domain exceptions and preserve causes when translating errors.
- Prefer the narrowest exception types the operation is expected to handle.
  When callers need a stable error contract, define a specific domain or
  integration exception and translate known lower-level failures into it with
  `raise ... from exc`; let other failures propagate.
- Keep the `try` block limited to the operation that can fail. Identify its
  known failure modes and which layer handles each one. Use separate `except`
  clauses for different outcomes, subclasses before their parent classes.
  Group types in a tuple only when they need identical handling.
- If a boundary genuinely needs `except Exception`, it must come **last**,
  after the specific handlers for all known failures owned by that boundary.
  Re-raise unexpected failures or preserve the cause when translating them.
- Remove duplicated business knowledge, while allowing small local syntax duplication when abstraction would reduce clarity.
- Organize by business feature and keep classes cohesive.
- Keep imports at module level except for a justified optional or measured heavy dependency.
- Keep naming, typing, DTO, error, logging, and return conventions consistent within a repository.

## Application layers

- Use the project layout below for new Python applications. Keep equivalent
  names in existing projects. Create packages as their responsibilities arise.
- **Presentation** (`app/api/`) owns routes, request and response models,
  API filters and dependencies. Validate inputs, map filters to typed service
  criteria, call the application service and translate its result or errors.
  Handlers must not query the database, call remote services or make business
  decisions.
- **Application** (`app/services/`) owns use cases, business decisions and
  the order of operations. Group services and DTOs by related entities. Inject
  typed repositories and integration clients. Pass domain objects or typed
  DTOs across these boundaries. Keep SQL, ORM objects, database sessions and
  transport details out of application services.
- **Infrastructure** uses two sibling packages. In `app/persistence/`, keep
  ORM models in `orm/` and database reads, writes, query construction and
  mapping to application types in `repositories/`. Only repositories convert
  filter criteria to ORM expressions. In `app/integrations/`, give each remote
  service its own client and DTOs for outbound requests and response mapping.
- Set the transaction scope for the use case. Give one infrastructure resource
  manager or scoped provider responsibility for commit and rollback. Repositories
  sharing a transaction must not commit independently. Wire dependencies in
  providers or at startup.
- Keep `app/utils/` for shared, domain-independent helpers. Place business
  logic, database access and remote calls in their owning packages.

## Python project layout

The three logical layers use four sibling packages under `app/`. Group
related entities in one ORM module and give each entity its own repository
and service. Put shared ORM bases and mixins such as `Deletable` in
`base_orm.py` and shared repository behavior in `base_repository.py` when
needed.

```text
app/
├── api/
│   ├── models/
│   │   └── orders.py
│   ├── filters/
│   │   └── orders.py
│   ├── dependencies/
│   │   ├── common.py
│   │   └── orders.py
│   └── routes/
│       └── orders.py
├── persistence/
│   ├── orm/
│   │   ├── base_orm.py
│   │   └── orders.py
│   └── repositories/
│       ├── base_repository.py
│       ├── order_item_repository.py
│       └── order_repository.py
├── integrations/
│   └── catalog/
│       ├── dtos.py
│       └── client.py
├── services/
│   └── orders/
│       ├── dtos.py
│       ├── order_item_service.py
│       └── order_service.py
└── utils/
tests/
├── unit/
│   └── api/
│       └── orders/
│           └── test_list_orders.py
├── integration/
├── factories/
└── support/  (optional)
migrations/
k8s/
```

## Database access

Python projects must use SQLAlchemy for SQL queries and all repository-layer
database access. Execute any raw SQL through SQLAlchemy.

## SQLAlchemy ORM

Use SQLAlchemy ORM by default for Python persistence. Use mapped models and
ORM queries for ordinary reads and writes in repositories. If an operation
needs lower-level control, prefer SQLAlchemy Core. For raw SQL, explain the
concrete need in review and bind values as parameters. Keep the statement
in the repository.

## Database migrations

Python projects must use Alembic revisions for database migrations.

## Layer review

Trace each changed operation from its handler through the service to the
repository or integration client. Check imports, arguments and return types
for leaked implementation details. Verify who commits or rolls back.
Check that queries and repository operations use SQLAlchemy and that
ordinary reads and writes use the ORM. Inspect any raw SQL and its bound
parameters. Verify that each migration is an Alembic revision.

## Forbidden

- Clever compression that obscures intent.
- Vague names such as `data`, `obj`, `tmp`, or `stuff` where domain meaning is available.
- Boolean flags that make a function switch responsibilities.
- Large business-operation argument lists.
- Raw `dict` or `tuple` payloads crossing application boundaries.
- Deep conditional trees for normal control flow or silent fallback for unknown domain states.
- Swallowed exceptions or generic exceptions for known business failures.
- Bare `except` and `except BaseException`, including their `except*`
  equivalents. Do not use `except Exception` as the sole handler for a `try`
  statement or to turn unexpected failures into a success or expected fallback.
- Framework and persistence details embedded in core domain functions.
- Speculative abstractions without repeated need.
- Comments that suppress lint or type errors, including `# noqa: F401`,
  `# type: ignore[arg-type]`, `# pyright: ignore` and `# ruff: noqa`.
- Broad coverage suppressions.
- Do not use `typing.cast` or `typing_extensions.cast` to silence mypy, Pyright
  or BasedPyright in production code or tests. Supply the value or dependency
  the function or class requires. This applies to single casts, aliases and
  nested casts, even when the checker accepts them.
- Local imports used to conceal circular dependencies.

Never cast through `object` to hide an incompatible type. A cast leaves the
runtime value unchanged. For example, a database session cannot perform the
work of an order repository.

```python
# Forbidden
service = OrderService(cast(OrderRepository, session))

# Supply the implementation that owns the session.
service = OrderService(SqlOrderRepository(session))
```

Use the existing typed provider or factory when available. If the value comes
from untyped input, validate and narrow it before the call. If the producer's
annotation is wrong, correct it at the source. In tests, supply a fixture or
fake that implements the same contract.

## Shared exception translation

When several calls to the same dependency repeat the same mapping, extract
one typed translator for that dependency. Keep operation-specific decisions
at the call site. For example, a provider's 404 means a missing user only
when the lookup contract says so.

This HTTPX adapter uses application-defined integration errors. The helper
returns the error so that the caller can chain the original exception.

```python
def translate_http_error(exc: httpx.HTTPError) -> IntegrationError:
    if isinstance(exc, httpx.TimeoutException):
        return UpstreamTimeoutError()
    if isinstance(exc, httpx.HTTPStatusError):
        return UpstreamResponseError(exc.response.status_code)
    return UpstreamRequestError()


def fetch_catalog(client: httpx.Client) -> httpx.Response:
    try:
        response = client.get("/catalog")
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise translate_http_error(exc) from exc
    return response
```

Let unrelated exceptions propagate. Keep logging and HTTP response mapping
at their owning boundaries. For several handlers on one database lookup,
see [[Django and DRF Guidelines#Handling multiple lookup failures]].

For repeated handling around injected clients, apply
[[Dependency Injection#Choosing the translation boundary]] before moving a
catch into a provider.

## Design review prompts

- Can a new team member infer intent from names and signatures?
- Does each function stay at one abstraction level?
- Are domain policy and infrastructure concerns separated?
- Are structured inputs and outputs explicit contracts?
- Is every error either handled, translated with cause, or allowed to surface intentionally?
- Does the extraction name a cohesive phase or remove repeated knowledge?

Related: [[Python Module Organization]] · [[Typing and DTO Contracts]] ·
[[Testing Strategy]] · [[FastAPI Guidelines]] · [[Django and DRF Guidelines]]
