# ADR-0111: A paused approval's request carries what the thread had read

**Status:** Proposed
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** [ADR-0101](0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md) (what a request holds beside the approval's id)

## Context

When an agent has read something untrusted, from a page or an event, and then asks to act outside, lattice's enforcer asks a person, and the person is told first what the agent had read. The approval's own page says so (lattice [RFC-0011](../../rfcs/0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md), portalr [ADR-0093](../../portalr/adr/0093-approvals-on-their-own-page-and-a-confirmation-on-admins-confirm-page-alone.md)). The card in the chat, where most people press Approve, did not.

The thread read nothing of the approval but its id ([ADR-0101](0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md)), and portalr [ADR-0095](../../portalr/adr/0095-a-threads-approval-card-links-its-approvals-page-which-says-who-may-answer-it.md) chose not to read each waiting approval from grantr as the thread renders: that is a request to grantr, and a lookup of people, for every reader of every thread.

## Decision

- **It travels with the request.** lattice-core's agents bridge puts what tainted the call in the deferred call's metadata, under `READ`, beside the approval's id and a review's `REVIEW`. The enforcer's `ApprovalPending` carries it, taken from the same causes it gave the store's approval as its `read`: the taint the policy was given for this very call. A call whose caller was clean has no `READ`.
- **`DeferredRequest.read`** is a tuple of `ReadCause`, empty by default, so that events stored before still load. The runner fills it from the metadata, for an approval, as it fills `review` and `approval`.
- **What it holds** is, for each distinct cause, the capability's name, or the id of an event, and when. Nothing of the content that was read, and none of the hosts the run had reached.
- **Where it matters only.** It is empty for a call whose thread is clean, and for one whose approval was asked for another reason while the thread is clean. A tainted thread asked for another reason still lists what it had read, as the approval's page does.
- **One story.** The card's list is the approval's `read`, by a test that asks grantr's own store for the approval and compares.

## Options considered

### Option A: The causes in the request's metadata (chosen)

**Pros:** nothing more is read at render; the list is what the policy saw, whatever the thread's log says later; an old event loads.
**Cons:** the paused event is a little larger, by a line for each cause: a name and a time.

### Option B: The thread reads each waiting approval from grantr

**Pros:** one source.
**Cons:** the cost ADR-0095 left out of the card: a call to grantr for each approval and each reader, on every render, and the thread would need the right to read what it shows.

### Option C: The thread works out the taint from its own log

**Pros:** no new field.
**Cons:** two derivations of one fact: the enforcer's, from the run's messages, and the page's, from the log. They would drift, and a card that disagrees with its page is worse than none.

## Consequences

- Easier: the card says what the page says, with no read of grantr.
- Harder: a stored `run_paused` holds up to a line for each cause of its taint; the list is the taint's causes, each once, so it grows with the distinct pages a thread read, not with its length.
- The generated schemas and the client's types gain `read` and `ReadCause`.
- portr shows an outside client the id of the approval and a link to its page ([ADR-0093](../../portalr/adr/0093-approvals-on-their-own-page-and-a-confirmation-on-admins-confirm-page-alone.md)), not a paused run's requests, so the field doesn't reach it; the page it links says what was read. Nothing there changes.
