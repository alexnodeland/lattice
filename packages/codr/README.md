# codr

Code sessions for lattice: a coding agent runs in a self-hosted sandbox on a repository's clone, and lattice turns its work into a branch, a change request and a record. They sit on four ports, each with normalized models, capability flags and a conformance suite: a forge, a coding agent, an IDE and a sandbox ([lattice RFC-0015](https://lattice.alexnodeland.com/rfcs/0015-ports-and-adapters-for-code-sessions-forge-coding-agent-ide-and-sandbox/)).

codr needs only lattice-core. It imports none of artifactr, reflexr or the other libraries; they reach it through capabilities and events.

🚧 **Being built, and empty.** This release is the package alone: it has no functionality yet. The ports, the session core and the adapters follow, each behind its own extra ([#893](https://github.com/alexnodeland/lattice/issues/893)).

```bash
uv add codr-ai      # imported as codr
```

Documentation: <https://lattice.alexnodeland.com/codr/>.
