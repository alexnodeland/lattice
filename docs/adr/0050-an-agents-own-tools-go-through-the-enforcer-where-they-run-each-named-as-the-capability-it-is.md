# ADR-0050: An agent's own tools go through the enforcer where they run, each named as the capability it is

**Status:** Accepted, amended 2026-12-24 (see Amendment)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** [RFC-0011](../rfcs/0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)'s "nothing bypasses it" ([#1422](https://github.com/alexnodeland/lattice/issues/1422)); beside [ADR-0037](0037-the-enforcement-path-in-lattice-core-refusals-by-step-approvals-resumed-by-id.md) and [ADR-0049](0049-a-tainted-callers-calls-decided-by-three-union-resolved-settings-that-name-tiers-and-effects.md)

## Context

RFC-0011 has every tool an agent holds go through the enforcer, and offers one way: `toolset()`, which gives an agent the registry's capabilities. It suits a tool whose work needs only its arguments and its caller. The libraries' own agent tools need more:

- **artifactr's** act in a thread. An edit is the thread's agent's, in its run, and `agent-writes:direct` decides from that whether it applies or is proposed. `artifactr.edit_text` through `toolset()` is an outside agent's, in no thread.
- **reflexr's** `emit_event` publishes in its run's fenced attempt, once, as a consequence of the firing. `reflexr.publish_event` through `toolset()` has neither the fence nor the cause.

So giving the template's agents the registry's capabilities in place of these tools would lose what makes them right, and giving them both would offer the model two ways to edit, one of them around the thread's rules.

## Decision

- **An agent's own tools stay as they are, and each call goes through the enforcer where it runs.** `lattice_core.agents.Enforced` is a pydantic-ai capability whose `wrap_tool_execute` surrounds every tool the agent executes, whichever toolset it is from. It is innermost, so the hooks around it see its pauses and refusals.
- **Each tool is named as a capability.** `Enforced` is given `{tool name: capability name}`. A library publishes that map, and the capabilities, beside the tools. A tool with no name stops the run before the model is asked, with an error that names the tool and says how to declare it.
- **`Enforcer.call` takes `perform`,** the call's own work, run at step 7 in place of the provider's `call`. Every other step is the same, and the registry must offer the capability, or the call is refused.
- **Each agent has its own ceiling.** The application gives each agent's tiers by name; an agent it doesn't name has none.
- **A rule's run says which rule.** `RunCaller.rule` is the rule whose run calls, or whose run started the turn. The application's `subject_of` checks a rule defined in code as the application, and a stored one as the rule, as `Workspaces.authorize` does today. Audit names it, and an approval's `Coverage` can be given to one rule.
- **A call's taint is what the run started with and what it has read since.** `Enforced` joins two things before each call: the starting taint, which the application gives: for a thread, the causes its log records for what the model is no longer sent word for word, as a compaction does (lattice RFC-0018); for a rule's run, its events' (below); and the results in the run's messages: one from a capability that `reads_untrusted`, or from a tool it doesn't know, taints the call. Both are kept with the thread and loaded for each turn, so a later turn, a resumed run and another process all see them. Whatever takes a result out of the messages must record its causes; a result that was only cleared keeps its tool's name, and still taints.
- **A rule's run starts tainted** by a matched event that someone other than a person, an agent of the application or the application itself published.
- **An agent that can't pause isn't left waiting.** reflexr's agents answer in one attempt. A call that needs an approval there is refused with the reason, and the approval it asked is withdrawn.
- **With `access=none`,** everyone is allowed, settings are their defaults, and each call is a line in the application's log. There is nobody to ask, so a call that needs a person is refused, saying so.

## Options considered

### Option A: Enforce around each tool as it executes (chosen)

**Pros:** the tools keep their attribution, their fence and their review; one place covers every toolset, an MCP server's included; a tool nobody named can't run.
**Cons:** the capability's `call` and the tool's own work are two implementations of one name, so each library tests that they agree on tier, effects and gate.

### Option B: Only the bridge's tools, as RFC-0011 describes

**Pros:** one implementation of each.
**Cons:** loses the thread and the fence, above. To keep them, `CallContext` would have to carry each library's session, which lattice-core can't name.

### Option C: Wrap each toolset

**Pros:** no hook.
**Cons:** covers only the toolsets someone remembered to wrap.

### Option D: Keep taint in a store, by thread

**Pros:** a person could clear it by one write.
**Cons:** a third place beside the messages and the log, written on every call and wrong whenever it disagrees with them. The log already records the one thing the messages lose, and clearing by a person can be recorded there too.

## Consequences

- An application's own tool needs a capability: its tier, effects and the action that allows it. This is a break for applications that add tools to the template's agents, with an upgrade note.
- Each tool call reads grantr once more and writes one audit entry, reads included.
- **Left to other work:** content that came in untrusted and was then saved, in an artifact or an event, doesn't taint whoever reads it later; a run started by a tainted one doesn't carry its taint; a rule's agent can't wait for an approval.
- **A tool the model's provider runs, such as its own web search, can't be enforced:** its call is made and answered inside the provider's response. `Enforced` stops a run that offers one before the model is asked, except the search of the agent's own tools. A result one left in the messages, from before the agent had an enforcer, taints.
- **A connected app's code or network call needs one approval, whichever asks it.** Where the enforcer asks, the person sees the whole code, but not what artifactr's own review found in it (artifactr ADR-0085). An application that gives its agents both must first carry that review into the enforcer's question; none of lattice's does yet.

## Amendment (2026-12-24)

The last consequence above is closed: **where the enforcer asks about a connected app's call, the person sees the app's own review, and is asked once** ([#1591](https://github.com/alexnodeland/lattice/issues/1591)).

- **`Enforced` takes an optional `review`,** a callable given the run's context, the tool's name and its arguments, which returns what the person asked is shown, or `None`. It is called once the enforcer asks for an approval, after every check, so a call the checks refuse is refused and audited as before, and a call that needs no one, or is approved already, isn't reviewed. What it returns goes in the paused call's metadata under `REVIEW`, beside the approval's id, and the application shows it beside the arguments as it shows a tool's own question's. If it raises, such as pydantic-ai's `ModelRetry` for arguments it can't show, the approval is withdrawn, the model is told, and nobody is left asked. lattice-core names no application's tools: the review is the application's.
- **artifactr gives it for connected apps:** `connected_app_review(*connections, integrations=...)` returns the function for the toolsets' own checks, so that the review is the one the app's own question would hold, built by the same code: what the call runs as, the code and what a scan found in it, where a download reaches, the hour's count, and, for an `edit` the operator asks about ([artifactr ADR-0106](../artifactr/adr/0106-a-connected-apps-edit-that-deletes-waits-for-a-person.md)), what it changes. A call that the app wouldn't ask about has no review, and the enforcer's question is as it was.
- **There is still one approval for each call.** The enforcer asks, and the call it approves is not asked again by the toolset, as before; where the enforcer's policy doesn't ask, the toolset's own question is the only one, and holds the same review.
