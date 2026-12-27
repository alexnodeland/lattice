# ADR-0045: The hook says so when the store can't be read, and does not refuse

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

## Context

The libraries' `authorize` hook, from `Grants.hooks`, answered `False` for a store that couldn't be read, as a check does. A library turns `False` into a refusal, `Forbidden`, and a stream that asks again who may read it ends with a close code that says the person was removed, which a client takes as final. A grants store that restarts would have told every open page so ([artifactr ADR-0126](../../artifactr/adr/0126-a-stream-asks-again-who-may-read-it.md)).

## Decision

- **The hook raises `StoreUnreadable` when the store can't be read**, and answers `False` only for a refusal. It is lattice-core's `Unavailable`, an `OSError`. Nothing is let through: a library that doesn't catch it fails the request, the command or the read.
- **So do the reads an application makes to know who is asking:** `member`, `memberships`, `tenant_roles`, `workspaces` and `authenticate`. One decorator, `_readable`, makes each raise `StoreUnreadable`, with the store's own error as its cause and one line in the log, so a store that is down is answered 503 and not 500 whichever read finds it first.
- **`Grants.check` is unchanged:** it answers `False`, as it always has, and so do the enforcer's decisions, which don't use the hook.
- **An application answers `Unavailable` 503 with `Retry-After`**: the template's application does, and says nothing of what the store said. A WebSocket not yet accepted that meets it is closed with `1013`, not answered as a request.
- A stream that asks again counts it as a right that couldn't be read, and closes only after three in a row (1013).

## Consequences

- **A change to know about:** code that called the hook and read `False` as "refused" now gets an exception when the store can't be read. It is not a break of the signature, so the change is not marked `!`, but a caller that wrapped `authorize` and treated any exception as a refusal now sees the store's failure as it is.
- A REST request or a command made while the store is down is answered 503 by an application that handles `Unavailable`, and 500 by one that doesn't, where it was 403.
- A library that lists by the hook lists nothing and fails, and does not list less: the workspaces a person may open are not shown as empty.

## Action items

1. [x] The hook, the template's handler, and tests.
