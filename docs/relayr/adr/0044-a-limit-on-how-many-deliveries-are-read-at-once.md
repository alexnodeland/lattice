# ADR-0044: A limit on how many deliveries are read at once

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

## Context

A tracker's webhook has to read its body, up to 1 MiB, before it can check who signed it. The route is open to anyone, so a process reads only as many deliveries at once as it is told to, and each one only for so long.

## Decision

- **A request that can't verify is refused before its body is read:** one that names no tracker followed here, a tenant with no follower that has read its credentials, or no header with `signature` in its name (Plane's is `x-plane-signature`, Vikunja's `x-vikunja-signature`). A tracker of an application's own has to name its header so, which `Tracker.nudge` says. It is the same 401 as a bad signature, counted in `relayr.trackers.nudges_refused` with them.
- **How many deliveries are read at once is limited**, per process: `tracker_router(followers, reading=)`, 8 by default. Past it a delivery is told 503 with `Retry-After`, and its sender tries again.
- **The whole time a body may take is limited**: `tracker_router(followers, read_within=)`, 10 seconds by default. A body still arriving past it is told 408, and gives up its place. A sender that goes away before its body is whole is ended quietly, with 400.
- **A declared length over 1 MiB is refused first**, before a byte is read.
- **The answers are not all given at the same time.** A request that can't verify is told 401 at once, before its body is read. One for a followed tenant and tracker that can verify is told when its body has been read. The names in the address are not secret, and whether a tenant and tracker are followed here can be told from how soon the answer comes, for someone who holds a request open. Making the two alike would mean holding places for requests from anyone, which is what the limit is for.
- A webhook only makes a follower poll now, and a follower polls on its own every 30 seconds, so a delivery that is refused costs latency and never a change.

## What the trackers do with 401, 408 and 503

Read from their source, on 2026-12-27:

- **Plane** ([`apps/api/plane/bgtasks/webhook_task.py`](https://github.com/makeplane/plane/blob/preview/apps/api/plane/bgtasks/webhook_task.py)) logs whatever status the receiver answers, and does not retry it. Only a connection error or its own 30-second timeout is retried, up to five times, and after the last the webhook is switched off. A 401, 408 or 503 is therefore logged and not repeated, and does not count towards switching it off.
- **Vikunja** ([`pkg/models/webhooks.go`](https://github.com/go-vikunja/vikunja/blob/main/pkg/models/webhooks.go) and [`pkg/events/events.go`](https://github.com/go-vikunja/vikunja/blob/main/pkg/events/events.go)) treats any status over 399 as a failure, retries it five times with waits that start at 100 milliseconds and double (about 3 seconds together), and then parks the message and logs it. Those files do not switch the webhook off.

For both, the followers' own poll finds the change within 30 seconds.

## Options considered

| Option | For | Against |
|---|---|---|
| **A limit on reads, and what can't verify refused first (chosen)** | A fixed cost per process; a sender is refused only while every place is held | Someone who knows a followed tenant and sends a signature header can still hold the places |
| A limit per tenant | Fairer | Someone with many tenant names takes all the same |
| Verify without the body | None | The signature is over the body |

## Consequences

- A sender whose delivery is refused with 503 or 408 is caught up by the next poll.
- What is left: a person who knows a followed tenant's name can hold the places for up to `read_within` seconds at a time, and senders are then told 503 for that long.

## Action items

1. [x] The route, its tests, and the guide.
