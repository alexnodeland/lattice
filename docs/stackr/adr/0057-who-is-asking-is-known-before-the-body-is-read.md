# ADR-0057: Who is asking is known before the body is read

**Status:** Proposed
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

Builds on [lattice ADR-0053](../../adr/0053-a-limit-on-the-size-of-a-requests-body-and-a-websockets-message-set-where-the-application-is-built.md), which limits the size of a body, and on [ADR-0019](0019-access-with-grantr-in-the-template.md), which says who may do what.

## Context

The libraries authenticate in the routes: each route asks `resolve_actor`, and `resolve_actor` is the template's `authenticate`. FastAPI reads and parses a JSON body before the route's dependencies run, so a route learns who is asking after its body is held. The size limit of ADR-0053 bounds that body; it doesn't say whether the person had the right to send one.

The template already asks first for the MCP mounts (`RequireToken`), and those then verify the credentials a second time inside.

## Decision

- **A request that carries a body is asked who it is from before the body is read.** The template adds one ASGI middleware, `AskWho`, outside the routes. A request that says it has a body, by a `Content-Length` over 0 or by being chunked, is checked, and one that carries nothing valid is answered 401 with `WWW-Authenticate: Bearer`, the body unread, and its connection closed. Requests with no body (GETs, the static files and the pages) and WebSockets pass on as before; a WebSocket is closed with 4401 by the route's own check, before a message is read, and a test holds that.
- **By the code the routes use, once.** The middleware calls the application's own `identify` (grantr's `Access.identify`, which takes Supabase tokens and service principals' keys; or the verifier's `authenticate`, without grantr), and the answer is kept in the request's scope (`identified`). The route's `resolve_actor` and the MCP door ask the same function and get the kept answer: a credential is verified once per request. An error that is not a 401 (the key server unreachable) isn't kept and isn't answered by the middleware: it surfaces as it did, from the same code. Who may do what, the tenant a person names, and the membership check stay in the route, after the body, as they were.
- **A public list, in code beside the routes it names.** Only routes that take a body from no one signed in are on it: the sign-in calls on the application's own origin (`portal.OPEN`, next to `sign_in`) and the task tracker's webhook (`tracking.WEBHOOK`, signed by the tracker and limited to 1 MiB by relayr). Each part that has such routes holds its own; `create_app` collects them once they are mounted.
- **A test walks every route.** `tests/test_ask_who.py` goes through every route of the generated application that takes a body (the included routers' and the mounts), sends one without a sign-in, and fails if a byte of it was read, unless the route is on the list; and fails if an entry on the list names no such route, or one that doesn't read an unsigned body. A route added later is refused by default, and a stale entry is found.
- **A body that stops arriving is given up on.** The middleware limits the wait between two pieces of a body (`BODY_IDLE`, 30 seconds), not the whole, so a slow honest upload is never cut; past it the request is answered 408 and the connection closed. The native files' uploads keep the `Meter`, which has its own.
- **On a single host, Caddy gives up after ten minutes** (`timeouts { read_body 10m }`) as a backstop for a whole body; the application's limit is the one that counts.

## Options considered

| Option | For | Against |
|---|---|---|
| **One middleware, default refusal, an explicit public list (chosen)** | A new route is covered without anyone remembering; one place; the credentials are verified once | A check that reads storage (a service principal's key) now runs before the body; the public list must be kept |
| Each route declares a dependency that runs before its body | No middleware | FastAPI reads the body first; every route must remember |
| Only the edge proxy | No code | Not every deployment has one, and it can't tell a valid token |
| A signed token's check alone, in the middleware, and the key check later | Cheaper for keys | Two ways in, two places to keep equal |

## Consequences

- **Cost.** A token is verified with the issuer's public keys, which the application caches: no storage is read. A service principal's key (`lat_…`) reads one row by its public id, then compares a digest, as the route did before; it now happens before the body is read, still once. A request that carries a key of a shape that can't be one is refused without reading storage.
- **A body from no one signed in is answered 401** where a route would have answered 404, 405 or 422 first. A body past the size limit is still answered 413 from its `Content-Length`, before this check.
- **MCP's door no longer verifies twice.**
- **The public list has to be kept**, and the walking test fails when it is not.
- **Not covered:** how many signed-in bodies may be held at once, and how often a very large chat may be read. Those are limits of rate and of memory, and not of who is asking.

## Action items

1. [x] `AskWho` and `identified` in the template's `auth.py`, the public lists in `portal.py` and `tracking.py`, and the walking test.
2. [x] The idle limit between two pieces of a body, and Caddy's `read_body`.
3. [x] The template's check runs `test_app.py` and `test_ask_who.py` on the lowest versions.
