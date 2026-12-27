# ADR-0058: The portal refuses an invitation when the sign-in service has no mail server

**Status:** Proposed
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

## Context

[ADR-0056](0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md)'s amendment points the portal at GoTrue alone, so the portal's invitation (`POST /portalr/v1/invites`) now reaches the sign-in service in every install. Tried for real (`scripts/check-published`): with no `AUTH_SMTP_HOST`, GoTrue answers an invitation with success, makes the account, sends no email, and the portal answers 201 and adds the person to the tenant. The person has no way to learn that they were invited, and the page says "invited". With a mail server (a mail catcher in the check), the email is sent.

## Decision

Proposed: the portal refuses an invitation, saying why, while no mail server is set. Compose passes the app whether `AUTH_SMTP_HOST` is set (`${AUTH_SMTP_HOST:+true}` in the application's environment, read at `up`, so editing `.env` needs no `setup`), and `invitations()` in the template answers `InviteFailed("invitations need a mail server: AUTH_SMTP_HOST")` without it. People are still named by email.

## Options considered

### Option A: Refuse without a mail server (recommended)

| Dimension | Assessment |
|---|---|
| Complexity | Low: one environment line and one branch |
| Surprise | None: the page says what is missing |

**Pros:** no member is made who was never told. **Cons:** a person who invites by another route (the portal) must use `add-person` until a mail server is set.

### Option B: Leave it as it is, and document it

**Pros:** nothing to build. **Cons:** a silent success that sends nothing.

## Trade-off analysis

A refusal that names the missing setting costs one branch; a success that sends nothing costs a member nobody can reach.

## Consequences

- The guide's invitation section says what is true either way; it says it today (an invitation without a mail server makes the member and sends nothing).
- Every generated application on the postgres adapter gets the same behaviour, as it gets GoTrue's address from `wire-app`.

## Action items

1. [ ] The owner decides A or B.
2. [ ] If A: the environment line, the branch, a test, and `check-published` asserting the refusal.
