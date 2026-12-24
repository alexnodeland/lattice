# ADR-0048: codr, a library for code sessions on lattice-core, importing no library

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Implements:** [RFC-0015](../rfcs/0015-ports-and-adapters-for-code-sessions-forge-coding-agent-ide-and-sandbox.md)'s Decision C1, for #1421

## Context

RFC-0015 puts code sessions in lattice: a coding agent in a self-hosted sandbox on a repository's clone, behind four ports (a forge, a coding agent, an IDE and a sandbox), with a session core, a git gateway and adapters. ADR-0018 keeps lattice-core to what the libraries share word for word, with no domain; ADR-0026 lets a distribution exist only for a dependency set the base must not pull in, or for consumers and a release cadence of its own. artifactr, reflexr and grantr import none of one another. The owner decided where code sessions live on 2026-10-31 (C1): a library of their own, `codr`, after the libraries' `-r`. Nine issues put their work in it, and none created it.

## Decision

- **`packages/codr`, distributed as `codr-ai`** and imported as `codr`, since `codr` on PyPI is an unrelated project. `codr-ai` was free on 2026-12-23. It starts at 0.0.0, and release-please releases it with the others, in the last stage, beside portalr and portr.
- **It meets both of ADR-0026's reasons:** OpenSandbox's SDK, forge clients and git are dependencies no other library should carry, and its consumers (artifactr's chat agent, reflexr's rules, portalr, evalr's scores) are several, none of which may own it.
- **It depends on lattice-core alone.** Its adapters' dependencies are extras, declared with the adapter.
- **It imports no library:** never artifactr, reflexr, evalr, relayr, grantr, portalr or portr. They reach it through capabilities and events, and the application's composition root binds it. Its layering test asserts this.
- **`codr.sandbox` imports nothing else of codr,** so the sandbox port can be used alone. Its layering test asserts this too.
- **Its modules,** as RFC-0015's "Where it lives" plans them: `forge`, `agents`, `ide` and `sandbox` (the ports, models, fakes and suites), `sessions`, `capabilities`, `sql`, `gateway`, `fastapi`, and the adapters, each behind an extra.
- **The first release is the package alone,** with no functionality. The ports follow in #893, without a change to the repository's tooling.
- **Wired in as every package is:**
  - moon's workspace;
  - release-please's configuration and manifest;
  - the release plan's stages;
  - the floors check, which expects codr to pass, since it imports nothing of lattice-core yet;
  - the site's nav, and the README's, AGENTS.md's, CONTRIBUTING.md's and SECURITY.md's lists;
  - the issue templates.

## Options considered

### Option A: A new library, codr, importing no library (chosen)

**Pros:** it meets both of ADR-0026's reasons, and needs only lattice-core. Each consumer reaches it through the registry and events, so none owns it.
**Cons:** a distribution's cost: a pending publisher on PyPI, a release pull request, a place in the release plan, a moon project, and a docs section.

### Option B: The ports in lattice-core, the code in stackr

**Cons:** sessions, forges and agents are domain, which ADR-0018 keeps out of lattice-core; stackr is the stack and its template, not a library applications import.

### Option C: An extra of relayr

**Cons:** relayr imports artifactr and reflexr, so code sessions could never run without artifactr, and relayr's releases would carry the sandbox's.

## Consequences

- Easier: the ports, the gateway and the adapters grow in a package of their own, with a layering test of their own.
- Harder: one more package in every list, and PyPI's trusted publisher for `codr-ai` must exist before release-please's first release of it publishes.
- To revisit: the extras and the layering test's lists, as each module lands.
