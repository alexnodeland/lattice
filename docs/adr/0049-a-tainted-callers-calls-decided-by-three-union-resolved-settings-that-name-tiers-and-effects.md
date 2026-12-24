# ADR-0049: A tainted caller's calls decided by three union-resolved settings that name tiers and effects

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** [RFC-0011](../rfcs/0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)'s taint section ([#903](https://github.com/alexnodeland/lattice/issues/903)); beside [ADR-0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md), [ADR-0037](0037-the-enforcement-path-in-lattice-core-refusals-by-step-approvals-resumed-by-id.md) and [ADR-0038](0038-approval-asked-by-tiers-a-union-resolved-setting-names-and-admin-high-confirmed-by-its-caller.md)

## Context

The enforcer's taint step asks a `TaintPolicy` for `allow`, `narrow`, `ask` or `deny` (ADR-0037), and lattice had only `FixedTaint`, a fake. RFC-0011 fixes the contract: the policy is per workspace, may tighten but never loosen the operator's, and maps each tier and effect to a verdict. It leaves the mapping's form and its default open.

## Decision

- **Three settings,** in `KNOWN_SETTINGS`, each a `Superset` (ADR-0038) whose names are the four capability tiers and the three effects, set at every layer:
  - `taint:deny`, `taint:ask` and `taint:narrow`.
  - A lower layer may only add names, so a tenant or a workspace can only tighten what the operator set, and a looser value is refused where it is written and clamped where it is read.
  - Their floor, what an unreadable store answers, is every name in each, so a failure denies every tainted call.
- **`SettingsTaint(settings)`,** in `lattice_core.enforcement`, is lattice's `TaintPolicy`:
  - A clean caller is answered `allow`, and no setting is read.
  - For a tainted caller, the verdict is the strictest list that names the capability's tier or any of its effects: `deny`, then `ask`, then `narrow`, else `allow`. A name in two lists takes the stricter.
  - A setting it can't read raises, which refuses the call.
  - `narrow` goes ahead; egress then limits a tainted caller to the hosts it has seen (ADR-0036).
- **The defaults, the most cautious that leave an untainted run unchanged** (a clean caller is `allow` whatever the settings say):
  - `taint:ask` is `outbound`, `run_code` and `sends_out`: a tainted run asks a person before anything that reaches outside, runs code or sends data out. These are the three ways out of the workspace.
  - `taint:narrow` and `taint:deny` are empty. A tainted run still reads, and writes inside the workspace, where a person reviews what it proposes.
  - The most cautious mapping would deny every call once tainted. That would end a run that read one web page, so the default stops at asking; an operator who wants more adds names to `taint:deny`. The defaults are `_TAINT_ASK`, `_TAINT_NARROW` and `_TAINT_DENY` in `lattice_core.settings`, and portalr's settings page shows each.
- **Left to other work:** the gateway and egress proxy that apply `narrow`, portalr's display of causes, taint carried across runs and sessions, and a person marking a turn reviewed.

## Options considered

### Option A: Three unions of names, strictest wins (chosen)

| Dimension | Assessment |
|---|---|
| Complexity | Low: three settings of a kind that exists |
| Safety | Each layer only adds names; an unreadable store denies |
| Fit | Read, written, versioned and audited as every setting is |

**Pros:** no new kind; tighter is adding a name, as `approve:tiers` is.
**Cons:** the verdicts' order (`deny`, `ask`, `narrow`) is fixed in code, not settable.

### Option B: One setting mapping each name to a verdict

**Pros:** one key.
**Cons:** a new kind of value, narrowed by verdict order, in grantr's store, its wire type and portalr's control.

### Option C: Verdicts by tier alone

**Pros:** smaller.
**Cons:** `sends_out` on a `write` capability, such as a message, couldn't be asked for, though RFC-0011 maps effects too.

## Trade-off analysis

A is the only option that needs no new kind of setting anywhere, so grantr's store, its audit and portalr's page carry it as they carry `approve:tiers`. Its fixed order costs little: a tighter verdict is always the one asked for more.

## Consequences

- A workspace can ask for more after taint and never for less; the operator's lists are the least any layer holds.
- Nothing changes in a deployment yet: no application builds its enforcer with `SettingsTaint`. From when one does, its tainted runs ask a person before reaching outside, running code or sending data out, and its untainted runs are unchanged.
- Whoever applies `narrow` (egress, the gateway) reads the taint's `seen_hosts`; this policy only says so.

## Action items

1. [x] The settings and `SettingsTaint` in lattice-core, with tests.
2. [ ] stackr's template builds its enforcer with `SettingsTaint`.
3. [ ] The gateway and egress proxy apply `narrow` ([#943](https://github.com/alexnodeland/lattice/issues/943)).
