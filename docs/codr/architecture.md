# Architecture

codr is lattice's library for code sessions ([lattice RFC-0015](../rfcs/0015-ports-and-adapters-for-code-sessions-forge-coding-agent-ide-and-sandbox.md)). It is built in phases: this page describes what is built, and grows with each phase. Today that is the package alone, with no functionality.

## Layers

None yet. RFC-0015's "Where it lives" plans these modules, each behind the extra that carries its dependencies:

| Module | Holds |
|---|---|
| `codr.forge`, `codr.agents`, `codr.ide`, `codr.sandbox` | the four ports, with models, fakes and conformance suites |
| `codr.sessions`, `codr.capabilities` | the session core and git state, and the capability provider |
| `codr.sql`, `codr.gateway`, `codr.fastapi` | storage, the git gateway and the routes, behind extras |
| `codr.github`, `codr.forgejo`, `codr.opencode`, `codr.acp`, `codr.opensandbox`, `codr.docker` | the adapters, behind extras |

## Independence

codr depends on lattice-core alone and imports no library: its layering test fails on an import of artifactr, reflexr, evalr, relayr, grantr, portalr or portr, and on any third-party module that is not a declared dependency. `codr.sandbox` imports nothing else of codr, so the sandbox port can be used alone; the test fails if it does. See [lattice ADR-0048](../adr/0048-codr-a-library-for-code-sessions-on-lattice-core-importing-no-library.md).
