---
type: framework-guideline
status: active
scope: python
framework: fastapi
source_revision: 885b4e41af02a3c432de5086e74d3bd347cc70ca
tags:
  - python
  - fastapi
  - settings
  - error-handling
---

# FastAPI Guidelines

Load this note with the core context bundle in [[Python Guidelines Context Map]].

## Settings

- Use `pydantic-settings`; every settings class inherits `BaseSettings`.
- Every class declares its own `SettingsConfigDict` with `.env`, UTF-8 encoding, `extra="ignore"`, and a unique `env_prefix`.
- Split configuration by domain: general app, database, Kafka, and other distinct responsibilities.
- Let `env_prefix` provide domain scoping; do not repeat prefixes in field names or aliases.
- Use precise field types, safe defaults only where genuinely safe, and required fields for required configuration.
- Instantiate settings once at startup, dependency wiring, or the composition root.
- Do not read environment variables or create settings objects inside services, repositories, or endpoints.

### Settings gate

- [ ] Every settings class owns a unique `model_config` and `env_prefix`.
- [ ] Unrelated configuration is split into separate classes.
- [ ] Required values remain required; fields do not use `Any`.
- [ ] Configuration is loaded once at the application edge.

## Request dependencies

- Follow [[Dependency Injection]]. Resolve request identity and clients through
  typed providers. Keep per-request credentials off shared clients.
- Use a provider around `yield` for a common client failure when its meaning
  is uniform across consumers. Reuse the existing mapper. If a registered
  handler already understands the original exception, let it propagate.
- Complete work that determines HTTP success before sending the response.
  Check the pinned version. With request-scoped teardown the response may
  already be sent when a commit fails. Use an explicit transaction boundary
  or, where supported, `Depends(..., scope="function")` for early exit when
  nothing later needs the resource. Keep streaming resources alive for as
  long as the stream needs them.

### Shared client translation

Both routes use the same error policy. The injected client belongs to the
application's existing pool. Setup failures occur before the `try` block.
The registered handler renders the translated exception.

```python
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends


async def provide_catalog(pool: PoolDependency, actor: ActorDependency) -> AsyncIterator[Catalog]:
    client = pool.for_actor(actor)
    try:
        yield client
    except CatalogUnavailable as exc:
        raise catalog_http_error(exc) from exc


CatalogDependency = Annotated[Catalog, Depends(provide_catalog)]


def provide_items(catalog: CatalogDependency) -> ItemService:
    return ItemService(catalog)


ItemsDependency = Annotated[ItemService, Depends(provide_items)]


@router.get("/items/{item_id}")
async def get_item(item_id: int, items: ItemsDependency) -> Item:
    return await items.get_item(item_id)


@router.get("/items")
async def list_items(items: ItemsDependency) -> list[Item]:
    return await items.list_items()
```

## Error handling

Classify every failure as:

1. Expected domain/business error → mapped 4xx
2. Unexpected system error or bug → logged with traceback and mapped 500

Required architecture:

- Domain and service layers raise plain domain exceptions, never `HTTPException`.
- Use one application exception hierarchy with stable machine-readable codes.
- Validate important invariants with clearly named guards.
- Translate infrastructure exceptions at repository/service boundaries and preserve cause with `raise ... from exc`.
- Map exceptions to HTTP once. An HTTP provider may raise the mapped
  exception. Global handlers or middleware render the response.
- Preserve the existing public error schema. For new APIs without an
  established contract, use `{"error": {"code": "...", "message": "..."}}`.
- Keep endpoints limited to validation, service invocation, and response mapping.
- Log unexpected errors with traceback and request context; keep expected rejection logging low-noise.
- Never expose SQL errors, tracebacks, raw provider errors, or stack details to clients.

### Error test gate

For each endpoint or use case, cover representative 4xx errors, an unexpected
500 path and the complete error contract including its machine-readable code
(`error.code` in the default schema). For routes that depend on a downstream
client, exercise the real provider and registered handlers with a failing client.

Related: [[Clean Code and Architecture]] · [[Testing Strategy]] · [[Upstream Sources]]
