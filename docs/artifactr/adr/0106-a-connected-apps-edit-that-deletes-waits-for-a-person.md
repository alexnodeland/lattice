# ADR-0106: A connected app's edit that deletes waits for a person

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** [ADR-0085](0085-connected-apps-an-operators-own-freecad-or-blender-through-a-vetted-mcp-server.md), whose `edit` tools all ran without asking

## Context

ADR-0085 offers a connected app's `read` and `edit` tools while the workspace's `connect:<app>` is on, and runs an `edit` tool without asking anyone: only `code` and `network` calls wait for a person.

**The app's own Undo is no safety net.** FreeCAD's add-on at v0.1.27 opens no undo step for any edit. Making the same calls in FreeCAD 1.1.4 with undo on, outside a step:

| Edit | After Undo |
|---|---|
| A property changed, whoever made the object | Stays changed: nothing was recorded |
| An object deleted that the agent made, or that was in the file as it was opened | Gone |
| An object deleted that a person made by hand in the same session | Back |

A changed property can be set again by whoever knows its old value. A deleted object is lost, with what was built on it, and an agent could delete one with no one asked. Blender has no `edit` tool.

## Decision

- **An entry names the edits that delete.** `ConnectedServer.asks` is a set of tool names, empty by default: those that lose something of the operator's which no other edit brings back. Each is one of the entry's `edit` tools, or the entry is refused with a `ValueError`. FreeCAD's is `delete_object`.
- **The operator decides, over that default.** `Connection(ask=...)` names the `edit` tools that wait for a person before each call. `None`, the default, is the entry's `asks`; a list replaces it, so `ask=()` asks for none and naming every edit asks for all. A name that isn't one of the app's `edit` tools is a `ValueError` as the connection is made. An app whose edits act outside it, such as a machine, would name them all.
- **Such an edit asks as code does,** through the toolset's own approval: `ApprovalRequired`, with a review of `app`, `risk: "edit"`, `runs` (what it changes, and that lattice can't undo it, nor perhaps the app, in plain words) and `holds` (how long an approval holds). The approval is for that call alone, for the arguments it was asked with, and within `approval_ttl`, checked as a code call's is, from the run's pause in the workspace's log.
- **What it needs is less than code does.** The app's own key (`connect:<app>`) and the approver's `artifactr:edit_artifact`, which is the action an `edit` tool is already named by (`connected_app_capabilities`). Not the code key, not `artifactr:run_connected_code`, and no allowance by `Connection(allow=...)`. It takes no place in the hour's count: that limit is of code and network tries.

## Options considered

### Option A: Ask for the edits the entry names, and let the operator change the list (chosen)

**Pros:** the edit that loses work asks with no setup; an operator who wants every edit asked, or none, says so in one argument; Blender and a later app lose nothing.
**Cons:** a changed property still isn't asked about, though FreeCAD's Undo doesn't take it back; the entry's list is a judgment read from the add-on's source, to be made again when the entry is vetted again.

### Option B: Ask for every `edit` tool

**Pros:** nothing to judge.
**Cons:** an agent that builds a model makes hundreds of edits an hour; asking each makes the tools unusable and teaches people to approve without reading.

### Option C: Ask for deletes and for changes to what exists, and not for what is added

**Pros:** nothing a person made changes with no one asked.
**Cons:** adjusting a part is most of modelling, so nearly as many questions as Option B. An operator can choose it with `ask=("edit_object", "delete_object")`.

### Option D: Leave `edit` tools unasked

**Pros:** no change.
**Cons:** an agent can delete the operator's work with no one asked, which is the harm the approval exists to stop for code.

## Consequences

- Easier: a deleted object is always a person's decision, by default, with the card saying so.
- Harder: an agent that deletes objects in a loop waits for a person at each; an operator working on a copy may say `ask=()`.
- Harder: an agent given `connected_app_tools` must be able to wait, with `DeferredToolRequests` among its output types, as one with code tools already is. One that can't fails where it used to delete.
- The capability `connect.<app>.delete_object` is tier `write`, as every edit is, and `irreversible`.
- Where an agent's tools go through lattice's enforcer, the enforcer's approval carries this review too (lattice [ADR-0050](../../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md)'s amendment of 2026-12-24).
- Documented in [the guide](../guides/connected-apps.md); [the architecture](../architecture.md) lists it.
