# ADR-0051: A person's own layer, a switch, a number for each name, and what a failed read answers

**Status:** Accepted, amended 2026-12-25 (see Amendment)
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** the owner's decision in [RFC-0018](../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s amendment of 2026-12-24 ([#1423](https://github.com/alexnodeland/lattice/issues/1423)); amends [ADR-0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md)

## Context

Settings are typed, declared in lattice-core and only narrowed below the operator ([ADR-0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md)): three layers under the operator's, the tenant's and a workspace's, each of which may only lower or narrow the one above. Three settings for long chats need more than that:

- **A person's own.** Whether their chat compacts by itself, and how full it gets before it does, are the person's to choose, inside what their tenant and workspace allow.
- **A switch.** `compact:auto` is on or off. An `IntRange` can't say it, and a bool must not pass for a number.
- **A number for each name.** `context-max` is the most tokens a chat may use, for each model the application offers. The models are the application's, not lattice-core's, so the setting can't be an `IntRange` for each of a fixed set of keys, as `connect-per-hour:<app>` is.
- **A failed read.** ADR-0030 answers a read that can't reach its store with the setting's floor. For `compact:at` and `context-max`, the floor is wrong: a chat that can't read its tenant's limit would compact at the lowest percentage or refuse every chat, when the operator's own value is known.

The owner decided all of this in RFC-0018's amendment. This ADR records how lattice-core carries it out.

## Decision

- **`Tier` gains `person`,** below `workspace`: `Tier` is `tenant`, `workspace` or `person`. `Setting.lowest` is the lowest tier that may set it, and `lowest="person"` lets every tier. **Every setting that exists keeps its `lowest`,** so no person can set any of them, and a test holds that for each of `KNOWN_SETTINGS`.
- **`Switch()` is on or off,** and a lower layer may only turn it off: narrowing is `and`, and a value is within a ceiling that is on, or when it is off. Its floor is off. A bool is a bool: an `IntRange` refuses `True`, and a `Switch` refuses `1`, wherever either is read.
- **`Amounts(universe, low, high)` is a number for each name,** in `[low, high]`. A layer says a name or says nothing of it, and a layer that says nothing doesn't raise anything.
  - Narrowing keeps, for each name in either layer, the lower of those that have it.
  - A value is **within** a ceiling for the names the ceiling has: a name the ceiling doesn't say is free to be set, since nothing above limits it.
  - Its value is an immutable, canonical (sorted) and hashable `AmountMap`, and JSON carries an object.
  - Its floor is each name at `low`.
- **A setting says what a failed read answers,** `fails_to`: `"floor"`, the default, as ADR-0030, or `"base"`, which is the operator's value, else the setting's default. `failed_read(setting, operator)` is the rule, which every store uses. `compact:auto` is a floor setting, so a store that can't be read leaves a chat uncompacted; `compact:at` and `context-max` are base settings.
- **A new port, `PersonSettings`,** beside `Settings`: `values(tenant_id, workspace_id, person_id, keys)` answers several settings for a person in one call, so an application that needs three at the start of a turn asks once. `person_id` may be `None`, which is the workspace's value, as a person with no layer has. `SettingsDefaults` implements it, and so does grantr.
- **Three settings, in lattice-core:**

  | Key | Kind | Default | Fails to | Lowest |
  |---|---|---|---|---|
  | `compact:auto` | `Switch` | on | floor | person |
  | `compact:at` | `IntRange(20, 95)` | 80 | base | person |
  | `context-max` | `Amounts`, built by `context_max(models, high=...)` | none | base | person |

  `compact:auto` and `compact:at` are in `KNOWN_SETTINGS`. **`context-max` is not:** its names are the models an application offers, so the application declares it with `context_max(...)`, as artifactr declares `agent-writes:direct` over its kinds.

## Options considered

### Option A: Two kinds and a tier (chosen)

**Pros:** one rule for narrowing each kind, in the one place all of them are decided; an existing setting is unchanged; a person's layer is the same layer as the others.
**Cons:** the kind and the tier are wider for every consumer: an exhaustive `match` over either fails to typecheck until it reads the new members, which is wanted.

### Option B: A number for each name as one `IntRange` setting for each name

**Pros:** nothing new in lattice-core.
**Cons:** the key set is the application's, so it would need a registry entry for each model, and a model added later has no limit until someone adds one.

### Option C: A switch as an `IntRange(0, 1)`

**Pros:** nothing new.
**Cons:** a page would draw a number for a thing that is on or off, and `True` would pass as 1 in a store's JSON.

## Consequences

- **Public API widens:** `Tier`, the `Kind` union and `Value` have new members, and `Setting` a new field. That is checked against the last release; a consumer's exhaustive `match` over them now has to read them.
- **A store must keep a person's layer.** grantr's is [grantr ADR-0044](../grantr/adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md); an application with `access=none` answers every key from `SettingsDefaults`.
- **A setting that a person may set is read for that person.** An application that reads `compact:at` through `Settings.value` gets the workspace's, which is a ceiling for the person; it asks `PersonSettings.values` for the person's own.
- **Left to other work:** the page for a person's own settings, and artifactr's use of the three in a thread.

## Action items

1. [x] lattice-core: the tier, `Switch`, `Amounts`, `fails_to`, `PersonSettings`, and the three settings.
2. [x] grantr: the layer, its table, and `PersonSettings` ([grantr ADR-0044](../grantr/adr/0044-a-persons-own-settings-stored-per-tenant-read-and-set-only-by-the-person.md)).
3. [x] admin's page draws a switch and a number for each name.

## Amendment of ADR-0030

ADR-0030 carries a dated amendment, pointing here: the three layers are four, a setting is one of five kinds, and a failed read answers what the setting declares.

## Amendment (2026-12-25): a failed read says that it is one

A store that can't be read answers `compact:auto` as off, so a chat reads as one whose automatic compaction somebody turned off. That did no harm while it only meant that nothing was compacted. [artifactr ADR-0115](../artifactr/adr/0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md) refuses a message to a full chat where it is off, and an outage would then lock people out.

- **`FailedRead` is a `dict` of the same values,** which `PersonSettings.values` answers while it can't read its store. grantr's does. `PersonSettings`' signature is the same, and a caller that wants only the values reads them as before.
- **A port that answers a plain mapping is taken at its word,** as every one written before this is.
