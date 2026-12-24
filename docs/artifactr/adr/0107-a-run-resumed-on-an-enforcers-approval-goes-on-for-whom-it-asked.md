# ADR-0107: A run resumed on an enforcer's approval goes on for whom it asked

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** [ADR-0057](0057-a-turn-acts-for-one-author.md), by which a resumed run acts for whoever answered it last, and [ADR-0101](0101-a-run-paused-on-an-enforcers-approval-names-it-and-is-answered-in-its-store.md), which has a run resume for the person who answered its approval

## Context

Since lattice [ADR-0050](../../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md), a thread's agent calls its own tools through lattice's enforcer as `thread_caller` says: the run, and the person it acts for. The enforcer lets an approved call through only for the caller that asked it (lattice [ADR-0037](../../adr/0037-the-enforcement-path-in-lattice-core-refusals-by-step-approvals-resumed-by-id.md)).

By ADR-0057 a resumed run acts for whoever answered it last. So when Bob approved what Alice's run had asked, the run went on for Bob, its call was Bob's, and the enforcer refused it: "asked by another caller". No approval but the asker's own could let a call through. Where a different approver is asked, as for what leaves after the agent has read something untrusted, none could at all. A call was refused that should have been made, never the reverse.

ADR-0057's rule is there because an answer is its author's words: a run that carries out Bob's words mustn't do it with Alice's rights. An approval isn't that. It decides one call, whose arguments are fixed.

## Decision

- **A run that paused on an approval the enforcer asked goes on for whom it acted for as it paused,** whoever answered: a different approver, a service principal, the deadline or a withdrawal. The run's `run_paused` says whom.
- **Another request's answer still says whom the run acts for.** Where the same pause also asked a question, or an approval of artifactr's own, the run goes on for whoever answered those last, as ADR-0057 has it. If that isn't whom the enforcer's approval was asked for, the approved call is refused, and the model is told.
- **The answer is still committed as the person who gave it,** as ADR-0101 has it, so the thread says who approved or denied.
- **The messages that waited join the run only from whom it acts for,** as before. The approver's own start the thread's next turn.

## Options considered

### Option A: The run stays that of whom it asked for (chosen)

**Pros:** the approved call is the one that was asked, checked against the rights of the person it was asked for; an approver's yes doesn't make an agent write in their name.
**Cons:** a denial's reason, which is the approver's words, reaches a model that acts for someone else. It reaches it as the call's result, as an artifact someone else wrote does, and each call the model makes next is checked as before.

### Option B: The enforcer lets the call through for the approver too

**Pros:** nothing changes in artifactr.
**Cons:** the call would be made with the approver's rights and recorded as theirs, so a person could have done in another's name what they may not do themselves.

### Option C: The approved call alone is the asker's, and the rest of the run the approver's

**Pros:** ADR-0057 stays whole.
**Cons:** one run segment acts for two people, which is what ADR-0057 ended; the approver becomes the author of work they only allowed.

## Consequences

- Easier: a different approver's yes works, and so does a person's yes to what a rule's message or a client of its own started.
- Harder: whom a resumed run acts for is no longer always the last answer's author. `run_started` says it, for each segment.
- A runner reads the thread's log back to the pause as such a run resumes.
