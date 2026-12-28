---
type: framework-guideline
status: active
scope: python
framework: faststream
verified: 2026-12-16
tags:
  - python
  - faststream
  - dependency-injection
---

# FastStream Guidelines

## Message dependencies

- Apply [[Dependency Injection]] per message. Check the installed router
  integration before choosing imports. Native subscribers use
  `faststream.Depends`. A FastAPI-integrated router can use FastAPI's resolver.
- Inject a service assembled from typed dependencies. Keep message parsing,
  service invocation and successful reply mapping in the subscriber.

### Native subscriber example

Here the session manager owns transaction completion and cleanup. The
provider translates a specific store failure only after the transaction
manager has seen it. The service provider only assembles the service.

```python
from collections.abc import AsyncIterator
from typing import Annotated

from faststream import Depends


async def provide_session() -> AsyncIterator[Session]:
    try:
        async with session_manager.transaction() as session:
            yield session
    except OrderStoreUnavailable as exc:
        raise OrdersUnavailable() from exc


SessionDependency = Annotated[Session, Depends(provide_session)]


def provide_orders(session: SessionDependency, actor: ActorDependency) -> OrderService:
    return OrderService(SqlOrderRepository(session), actor)


OrdersDependency = Annotated[OrderService, Depends(provide_orders)]


@broker.subscriber("orders.reserve")
async def reserve(command: ReserveOrder, orders: OrdersDependency) -> Reservation:
    return await orders.reserve(command)
```

## RPC replies and event delivery

- For RPC, register the existing mapper for known errors at the router
  boundary, for example through `ExceptionMiddleware(publish_handlers=...)`.
  A provider can translate a specific exception around `yield` before the
  mapper receives it. Keep the established reply schema and error codes.
- For events, preserve the configured acknowledgment, retry, rejection and
  best-effort behavior. A publish handler that converts failure to a reply
  can make processing appear successful and prevent redelivery. Keep RPC
  mapping scoped to the appropriate subscribers.
- Verify ordering against the pinned integration. Native subscriber teardown
  can fail before automatic result publication. A later publish failure lies
  outside the completed dependency scope. Check that a failed commit cannot
  produce a success reply.
- Test through the registered subscriber. For RPC assert the decoded reply.
  For events assert the intended delivery outcome and check that retries
  avoid duplicate effects. Use a real broker when redelivery is part of the claim.

Related: [[Upstream Sources#Supplemental framework dependencies]]
