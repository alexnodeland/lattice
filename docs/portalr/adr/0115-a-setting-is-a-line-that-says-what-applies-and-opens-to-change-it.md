# ADR-0115: A setting is a line that says what applies, and opens to change it

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Amends:** [ADR-0067](0067-settings-in-admin.md) (a setting's field always drawn) and [ADR-0069](0069-a-connected-apps-tools-chosen-in-admin-and-a-way-in-for-workspace-admins.md) (where the first 99 workspaces are said), and [ADR-0114](0114-an-admin-page-opens-on-what-it-is-about.md) (Settings as it was)

## Context

Admin's Settings page drew every setting as an open form. Each said its name three times: as its row, in its sentence and over its field. Each had its limits, who set it, a field and a Save in the loudest colour the portal has. That was right for the two settings the page began with. lattice now declares over a dozen, some of them with a box for each of an app's tools, so finding one meant scrolling through all the others, and nothing on the page stood out because every Save did.

Most visits are to see what applies. Few are to change it.

## Decision

1. **A setting is one line: its name, and what applies here.** "Set here" stands before the value where this level set it, and "Set here, doesn't apply" where a layer above has since overruled it. The value is short: "60", "On", one or two names, or "3 of 12". A choice is called the same there, in its list and in every sentence, with the registry's own words for it, a sentence, beneath it in the list.
2. **The line opens to the rest:** the setting's sentence, what applies in full, how far this level may go and which layer says so, who set it here and when, its field, and its buttons. More than one may be open at once.
3. **The field's name is for a screen reader alone,** as the line above it has said it.
4. **Save is quiet until the field differs from what is set,** then takes the working colour. It can be pressed before that, as setting a value here that is the same as the one above still holds it here.
5. **What came of a change is never said out of sight.** A refusal, or a change someone else made first, opens the line again if the reader has closed it.
6. **The settings are in sections:** Chats, Approvals, "Once an agent has read something from outside", and Connected apps. A setting's section comes from how its key begins, so another app's settings join theirs without a change here. One that no section holds is under "Other". A test holds that each setting lattice declares has exactly one section.
7. **Where, the tenant or a workspace, is on the title's line** ([ADR-0114](0114-an-admin-page-opens-on-what-it-is-about.md)), and under the title on a narrow page. Its label is for a screen reader alone. That a workspace may lower and never raise is in the line under the title, and that only the first 99 workspaces are checked, for someone who administers a later one, is a sentence of its own.

What is sent, at which version, what is refused and in which words, where the focus goes, and the address are as they were.

## Options considered

| Option | Why not |
|---|---|
| **A page for each section** | Four pages of a few lines each, and one more step to every setting. |
| **A dialog or a sheet for each setting** | It hides the other settings while one is changed, and people compare them. |
| **A switch in the line, taking effect at once** | Turned off, a limit binds every workspace below and may stop work under way. Save is the moment to think. |
| **Only one line open at a time** | Opening a second would close the first, with what was typed in it out of sight. |

## Consequences

- With the settings lattice declares, the closed page is a little over one window tall, where it was several.
- A find in the page still reaches what a closed line holds, and opens it, as the kit's disclosure does.
- A person's own settings, in their account, can take the same line when they come.
