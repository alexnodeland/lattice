# ADR-0100: The approval card says what the agent had read before it asked

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** [ADR-0095](0095-a-threads-approval-card-links-its-approvals-page-which-says-who-may-answer-it.md) (what the card shows), [ADR-0082](0082-sheets-the-thumb-bar-and-a-phone-s-tables.md) (which approval is plain)
**Implements:** artifactr [ADR-0111](../../artifactr/adr/0111-a-paused-approvals-request-carries-what-the-thread-had-read.md)

## Context

When an agent has read something from outside and then asks to act, the person asked is told first what it had read: the approval's page says so, in words and a list. Most people press Approve on the card in the thread, which didn't. The request now carries the causes (artifactr ADR-0111).

## Decision

- **The card says it, from the page's own component.** `WhatItHadRead` draws the page's words and list ("Before it asked, the agent had read content from outside, which may have steered it:", then each cause with when it was read) on the page and on the card, so that they can't differ. It sits under the card's head line and above the call's arguments, and so before Approve and Deny. A call that read nothing from outside has none of it.
- **Long lists stay short.** The card lists the first three causes and says "and N more, which the approval's page lists"; the page, one click from "Who may answer it", has them all. Where a card has no link to a page it lists them all. Approve and Deny stay in the window at every width (ADR-0087), with eight causes read, by the same test that holds them there.
- **It isn't plain.** An approval with anything the agent had read, or with a review, is not mirrored on a phone's thumb bar (ADR-0082): it is read before it is given. A request with an empty review is plain: the rule was `!review`, which an empty object, as the server sends it, never satisfied.
- **A screen reader hears it before the buttons.** The text is in the card before the buttons, and Approve and Deny are described by it (`aria-describedby` on its words, not on the labelled region, whose label would stand in for them). The focus still lands on Approve as the card appears, so whoever lands there is told what was read, and who tabs to Deny is told again.
- **Names are the server's,** shown with each hidden character as its code point, as the call's arguments are. The page's list takes this too.
- **Words, not colour.** The section is text and a list, with no colour of its own to tell it apart.

## Options considered

### Option A: One shared component, shortened on the card (chosen)

**Pros:** one wording; Approve and Deny stay reachable; nothing is hidden that the page doesn't have.
**Cons:** a reader of a long list clicks to see all of it.

### Option B: The whole list on the card, scrolling inside it

**Pros:** nothing is a click away.
**Cons:** a scrolling region in a card needs a stop for the keyboard and hides the foot of the list from a screen reader's first pass; ADR-0087's card is sized to keep the buttons in the window.

### Option C: A badge, "read from outside", linking the page

**Pros:** short.
**Cons:** says that, not what; the owner's rule is that the person is told first what it had read.

## Consequences

- Easier: the person who presses Approve in the thread has been told what the agent read.
- Harder: a card with three causes is taller by about six lines; ADR-0087's test now holds with eight.
- The approval's page lists the capability names with their hidden characters visible, which it didn't.
