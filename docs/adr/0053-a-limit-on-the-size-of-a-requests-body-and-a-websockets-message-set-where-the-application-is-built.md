# ADR-0053: A limit on the size of a request's body and a WebSocket's message, set where the application is built

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

## Context

lattice set no limit of its own on the size of a request's body or of a WebSocket's message: each was left to the server and to the proxy in front of it (uvicorn's default for a message is 16 MiB). Routes that take files already have the file store's limit, and a few routes check `Content-Length` themselves.

Two kinds of message are large honestly: a pasted text (a chat message has no length of its own), and a file's bytes, which the blob store limits (25 MiB by default). A person's message travels as a command, over the WebSocket as well as a body.

## Decision

- **The framework's limit, not our own middleware.** FastAPI 0.164 and later, on Starlette 1.6 and later (0.166, which the template and the examples require: 0.164 and 0.165 fail every request with opentelemetry-api 1.46.0), take `max_body_size` on the application, on `include_router` and on a route. It answers 413 from `Content-Length` before the body is read, counts a body that has no length or states a shorter one as it arrives, applies to mounted applications, and lets a more specific limit, larger or smaller, replace the enclosing one. An application sets it on `FastAPI(...)`.
- **Defaults in lattice-core, `lattice_core.limits`:** `BODY` and `MESSAGE`, each 4 MiB (about a million tokens of text), in a typed `Limits`, which refuses a limit under 1 byte or over 64 MiB. An application's settings read them from `BODY_LIMIT_BYTES` and `WS_MESSAGE_LIMIT_BYTES`.
- **Operator only, not in the settings registry** ([ADR-0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md)): the limit is the application's, the same for every tenant, so no tenant's or workspace's layer narrows it.
- **A route that takes files** has the store's limit, never less than the application's: the application gives it to `include_router`. Those routes stream as before.
- **WebSocket messages** are limited by the server, which reads one whole: the application gives uvicorn `ws_max_size`.
- **Applications only.** The libraries' floors (`fastapi>=0.141`) stay; the template and the examples require `fastapi>=0.166`.
- **The portal** measures a command before it sends it, refuses one past the default limit in its own words, and does not send again one the server closed the connection for. It sends no more than the default, 4 MiB, where an operator sets a larger limit.

## Options considered

| Option | For | Against |
|---|---|---|
| **FastAPI's `max_body_size` (chosen)** | Maintained; nested limits; mounted apps | Needs FastAPI 0.164, so libraries can't use it |
| Our own ASGI middleware | Works on any floor | One more thing to keep right |
| The edge proxy's limit alone | No code | Not every deployment has one, and it is not per route |

## Consequences

- A body past 4 MiB is refused with 413, from its `Content-Length` or as it arrives, and a WebSocket message past it closes the connection (1009).
- An application that mounts the libraries' routers without the template sets the limit itself.

## Action items

1. [x] `lattice_core.limits`, the template, the examples and the portal.
