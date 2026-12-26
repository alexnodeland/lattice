# ADR-0112: What waits in the Inbox is answered in the Inbox

**Status:** Proposed
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md) (what the Inbox lists, and its way to the tenant's approvals) and [ADR-0093](0093-approvals-on-their-own-page-and-a-confirmation-on-admins-confirm-page-alone.md) (where the approvals waiting for the reader are listed)

## Context

The Inbox listed the chats that wait as rows: a chat's name, and "Asks you" or "Needs your go-ahead" ([ADR-0105](0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md)). To learn what was asked, a person opened the chat. To answer three chats, they opened three chats and came back twice. The proposals beneath were answered where they stood, so the page worked in two ways.

Approvals that no chat asks, such as another workspace's or an outside client's call, were one more page away, behind a link named "Approvals everywhere". The link was there whether or not anything waited behind it.

The new look was drawn and approved without a drawing of this page, so its shape is decided here.

## Decision

1. **Each chat that waits is there with what it asks,** in the card the chat itself draws (`Request`): a question with its options, a call with what it would do and what the agent had read, a form. It is answered there, by the command the chat sends. The chat's name is a heading above it and opens the chat at that request, for whoever wants to read what led to it first.
2. **The newest is first,** and the open proposals follow, as before.
3. **Approvals the reader may give that no chat here asks are listed beneath,** under **Other approvals**, only when there are any. Each opens its page, where it is read and answered ([ADR-0093](0093-approvals-on-their-own-page-and-a-confirmation-on-admins-confirm-page-alone.md)). An approval that a chat here asks isn't there twice, so the list waits until the workspace's log has said which those are. The rows are those of the tenant's own page of approvals, which stays where it was.
4. **The focus goes on to what waits next.** What is answered leaves the page, and what held the focus goes with it. The focus moves to what else the same chat asks, then to the next item, and to the page's heading after the last. It is put on the item and never on a button in it, so that Enter pressed twice doesn't answer something unread. An answer given elsewhere moves nothing.
5. **An asking card has a question's padding on a phone too.** Its mark stood against the text there, in a chat as well.

## Options considered

| Option | Why not |
|---|---|
| **Keep the rows, and say the question in each** | It says more, but an answer is still a page away and back. |
| **Rows that unfold to the card** | One more press for each. What waits is there to be answered, so there is nothing to tuck away. |
| **Approve and Deny on the other approvals' rows** | A row has no room for what the call would do or what the agent had read, and an approval is read before it is given. |
| **One list, by time, with the kinds mixed** | A person in the middle of a run of questions would meet a document to review. The kinds take different attention. |

## Consequences

- Several chats can be answered from one page, and a chat is opened only to read more.
- "Or reply in a message, in your own words" on a question says "in the chat", as it is now also read where there is no message box.
- The Inbox reads the tenant's approvals from grantr when it opens, and again when one asked here is settled. If they can't be read, the page says so and shows the rest.
- The number on **Inbox** counts what the workspace's own stream says: the chats that ask and the open proposals. Other approvals aren't in it, as counting them would ask grantr on every page. ADR-0093's follow-up for that stays open.
- A long call or a long file of code is shown whole, as in its chat, so one can fill the page. To revisit if people have many at once.
