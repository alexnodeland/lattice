# ADR-0052: A preference: a setting the nearest layer decides, since none of its values permits more

**Status:** Proposed
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Beside:** [ADR-0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md) and [ADR-0051](0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md), whose rule every other setting keeps ([#1423](https://github.com/alexnodeland/lattice/issues/1423))

## Context

Every setting so far bounds something: how many calls an hour, which tools, how long a chat may get. So a layer may only narrow the one above it, and a value that can't be read is the narrowest there is.

The owner asked for something else in [RFC-0018](../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s amendment on compaction: several ways to compact a long chat, all of them "configurable and switchable", and "You can set how much stays whole". Neither bounds anything:

- **No way of compacting permits more than another.** There is no narrower one, so "a lower layer may only narrow" says nothing about it.
- **How much of a chat stays whole is a number, but not a limit.** If a layer could only lower it, someone who wants more of their chat kept than their workspace chose couldn't have it, though it lets them do nothing more. What a chat may cost is bounded already, by `context-max` and `compact:at`.

## Decision

- **A setting says how its layers decide, `rule`:** `"narrows"`, the default, as ADR-0030; or `"nearest"`, for a preference: the nearest layer that sets one decides, and no layer bounds the one below it. The order is the one there is: a person, their workspace, their tenant, the operator, the default.
- **`Choice(options)` is a new kind: one of some known names,** in the order a page lists them. A choice is always a preference: declaring one that narrows is refused.
- **A preference fails to its base,** the operator's value, else the default (`fails_to="base"`, ADR-0051). It has no floor, and declaring one that would fail to it is refused.
- **What a preference may be stays bounded by its kind,** for every layer alike: a number by its range, a choice by its names. A stored choice the registry no longer has is read as the default, and an admin's read flags it, as it does any stored value that no longer applies.
- **Only a setting none of whose values lets anyone do more, or costs more than another setting bounds, may be one.** That is for whoever declares it to answer, and a test lists every preference in `KNOWN_SETTINGS`, so adding one is seen. A permission never is.
- **grantr's reads say which rule a setting has,** and `ceiling` is, for a preference, what applies where this level sets none.

## Options considered

### Option A: A rule on the setting (chosen)

**Pros:** the one place that decides a setting's layers still does; a number can be a preference without a second kind of number; everything declared today is unchanged.
**Cons:** "a lower layer may only narrow" is no longer true of every setting, so a reader has to look at `rule`.

### Option B: Order the choices and let a layer only go one way

**Pros:** nothing new in how layers decide.
**Cons:** the order would be made up, and a person whose workspace chose the last could choose nothing.

### Option C: Keep preferences out of the settings, in the application's own store

**Pros:** settings stay about limits.
**Cons:** a second store with its own layers, page, audit and API, for the same people and the same places.

## Consequences

- An admin can choose a preference for their tenant or workspace, and can't hold anyone to it. If one ever has to, that is a setting that narrows, or a permission.
- **Public API widens:** `Kind` and `Value` have a new member, `Setting` a new field, and grantr's `SettingKind` a new type and `rule`. A consumer's exhaustive `match` has to read them.
- The first two preferences come with the compaction strategies.
