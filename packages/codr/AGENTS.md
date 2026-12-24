# AGENTS.md: codr

Root [AGENTS.md](../../AGENTS.md) applies; this adds what is specific to codr.

codr is the library for code sessions: a coding agent in a self-hosted sandbox on a repository's clone, behind four ports ([lattice RFC-0015](../../docs/rfcs/0015-ports-and-adapters-for-code-sessions-forge-coding-agent-ide-and-sandbox.md)). It has no functionality yet. See [the architecture](../../docs/codr/architecture.md).

## Rules

- **codr imports no library:** never artifactr, reflexr, evalr, relayr, grantr, portalr or portr. It needs only lattice-core, and is reached through capabilities and events ([lattice ADR-0048](../../docs/adr/0048-codr-a-library-for-code-sessions-on-lattice-core-importing-no-library.md)); `tests/test_layering.py` fails otherwise.
- **`codr.sandbox` imports nothing else of codr,** so the sandbox port is importable alone.
- **A new third-party import** needs its dependency declared, behind an extra when it is an adapter's, and its layer's entry in `tests/test_layering.py`.

## Commands

```bash
moon run codr:test           # pytest with the 100% branch-coverage gate
moon run codr:check          # lint, types and tests, as CI runs them
```
