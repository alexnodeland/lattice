---
title: codr
description: A library for code sessions, a coding agent in a self-hosted sandbox on a repository's clone, behind four ports.
---

# codr

Code sessions for lattice ([lattice RFC-0015](../rfcs/0015-ports-and-adapters-for-code-sessions-forge-coding-agent-ide-and-sandbox.md), [#884](https://github.com/alexnodeland/lattice/issues/884)). A coding agent runs in a self-hosted sandbox on a repository's clone, and lattice turns its work into a branch, a change request and a record. They sit on four ports, each with normalized models, capability flags and a conformance suite: a **forge**, a **coding agent**, an **IDE** and a **sandbox**. lattice owns git state: every push goes through its git gateway.

!!! note "Being built, and empty"

    This is the package alone. It has no functionality yet: `codr` imports and has a version, and nothing else. The ports, the session core, the gateway and the adapters follow, each in its own pull request ([#893](https://github.com/alexnodeland/lattice/issues/893) first).

## Where it sits

codr depends on lattice-core alone, and is distributed as `codr-ai` (`codr` on PyPI is an unrelated project). It never imports artifactr, reflexr or any other library: they reach it through capabilities and events, and the application's composition root binds it ([lattice ADR-0048](../adr/0048-codr-a-library-for-code-sessions-on-lattice-core-importing-no-library.md)). Its layering test asserts it.

```bash
uv add codr-ai      # imported as codr
```
