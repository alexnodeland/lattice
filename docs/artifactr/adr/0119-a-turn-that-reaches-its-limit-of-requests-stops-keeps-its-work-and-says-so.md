# ADR-0119: A turn that reaches its limit of requests stops, keeps its work and says so

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

How a turn that makes more requests to the model than the setting `turn-requests` allows ends ([#1752](https://github.com/alexnodeland/lattice/issues/1752)). It builds on [lattice ADR-0051](../../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md) for the setting, a number that a person's own layer may lower, and on [ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)'s rule that each request starts with the last one's bytes.

## Context

pydantic-ai ends a run that makes more than 50 requests to the model with `UsageLimitExceeded`. artifactr treated that as any error: the turn was recorded as failed with no reason, and what it had done in its last requests was not saved in the chat's history, so the next turn read a chat that was missing it. A long task that the agent was carrying out well looked like a fault, and the person lost the work.

## Decision

**1. The limit is a setting.** `turn-requests` is a whole number from 1 to 1000, 50 by default. It lowers like `compact:at`: the operator's value, then the tenant's, the workspace's and the person's own, each only lower, and a value that can't be read is the layer above's. It is not a chat's own limit. The runner reads it for the person the turn acts for (the author of the message; for an external client, who it acts on behalf of) before each start.

**2. It counts across pauses.** A turn that waits for an answer and goes on has the requests it made before the pause counted (from each `run_paused`'s `usage`). One that has none left when it goes on runs the tools it was answered for, makes no request, and ends.

**3. Only this limit ends a turn this way.** The runner gives pydantic-ai a `UsageLimits` that raises its own `TurnRequestsReached` before the request that would exceed it. What was counted decides, not the words of a message: any other `UsageLimitExceeded`, such as a sub-agent's own limit, fails the turn as before. A sub-agent or sampling request counts only where it shares the turn's usage, which the agent's own code decides.

**4. The turn stops, and keeps its work.** It records `run_ended` with `status: "stopped"`, `reason: "turn_requests"` and `limit`, the limit it had, which the setting may no longer be. The messages up to the last tool results are saved, those of the turn alone where it first asked for a summary to make room ([ADR-0114](0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md)), as the turn's history, so the next request begins with them byte for byte. Approvals it asked for and did not pause on are withdrawn. A message posted while it stopped starts the next turn, as any message does. It is `stopped` in metrics, and its span says the reason.

**5. A chat's size counts it.** A run stopped with this reason has its messages in what the chat's context holds, as a completed run's do; other stops and failures don't.

**6. People are told, and can go on.** The chat says: "This turn reached its limit of N requests to the model. What it did is kept." and the latest turn has a **Go on** button for whoever may post, which posts "Go on." as them. The Runs page says "Reached its limit".

## Options considered

### Option A: Fail the turn, as before

Nothing to build; the work is lost and the cause unsaid. Rejected.

### Option B: Raise or remove pydantic-ai's limit

No turn ends, so a looping agent runs until its tokens or time do. A bound is the point. Rejected.

### Option C: Stop and keep, with a setting (chosen)

A limit that people can lower, an end that is not a failure, and a way to go on.

## Trade-off analysis

A fixed 50 would be simpler but is too many for some tenants and too few for others; the setting costs one row in each place settings are listed. `stopped` rather than a new status keeps every reader of statuses (events, dashboards, relayr, rules) working; the reason tells it apart, and the dashboard has a panel of its own.

## Consequences

- A long task is not lost at the limit; the person goes on, and the next turn begins with all of it.
- `RunEnded` gains an optional `limit`, and relayr's `TurnEnded` too. Readers that treat `stopped` as a person's stop now meet this end too; the portal and docplan CLI say it in their own words, and online evaluation, which scores completed turns by default, doesn't score it.
- A limit set lower than a task needs makes it stop more often; the settings page says what the number is.

## Action items

1. [x] The setting, the runner, the capability and the chat's context.
2. [x] The event, relayr's turn, the dashboard and the docplan CLI.
3. [x] The page: the notice, Go on, and the Runs page's words.
