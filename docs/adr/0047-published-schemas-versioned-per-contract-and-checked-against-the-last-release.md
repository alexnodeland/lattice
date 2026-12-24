# ADR-0047: Published schemas, versioned per contract and checked against the last release

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

## Context

v0.3 adds contracts that applications, adapters and outside clients depend on without importing lattice's Python: the command catalog, the neutral event types, the port and connector protocols, portr's tools ([RFC-0016](../rfcs/0016-connectors-connections-actions-and-neutral-event-types.md)). Each is published as a checked-in file in a package's `schemas/`: a JSON Schema (`*.v1.json`), an OpenAPI document (`*.openapi.json`) or a command catalog (`*.commands.json`).

[ADR-0012](0012-title-checks-the-breaks-in-the-public-apis.md) holds each break in a package's Python API to its marking. It reads the code through griffe, so a break in a published file, a field removed from a schema, passes unseen. A client written against 0.3's schemas gets no warning that 0.4 dropped what it reads, and no rule says how long what is deprecated stays.

## Decision

- **Each contract has a version of its own, in its file's name.** `<name>.v1.json` is the first major version of that contract, whatever version its package is at. An incompatible change is a new file, `<name>.v2.json`, published beside the old one; each package's release notes say which contracts it carries. A contract without a version in its name (an OpenAPI document, a command catalog) is versioned by its package's.
- **Breaking** is a change that makes something a client of the last release did, or read, no longer work:
  - a removed property, command, OpenAPI path or method of one;
  - a property that is newly required, or an optional one made required, in what a client sends;
  - a `type` that no longer admits a type it did, or an `enum` a value it did;
  - a removed file;
  - a changed meaning, which no tool can see: the author marks it.
- **Not breaking:** an added optional property, type, enum value, command, path or event type; a new required property in what the library sends (a command's `output_schema`, a response); a changed description. A consumer ignores what it doesn't know, as reflexr's `UnknownEvent` already does for an event type it doesn't know.
- **A deprecated name stays for one minor release of its package** after the release that deprecates it, with its description saying so and what replaces it. Its removal is a break, marked as the next section says. Before 1.0, a break raises a package's minor version.
- **The check.** [`scripts/breaks.py`](https://github.com/alexnodeland/lattice/blob/main/scripts/breaks.py), which ADR-0012 runs, also compares each package's `schemas/*.json` with the same files at the package's last release tag, as [`scripts/schema_breaks.py`](https://github.com/alexnodeland/lattice/blob/main/scripts/schema_breaks.py) reads them, and charges a pull request only for the breaks it adds to the base's. It is marked as ADR-0012's are: `!` after the title's type or scope, or a `BREAKING CHANGE:` footer. A file the release didn't have is new and passes; a package with no release is skipped. Files that aren't contracts (fixtures, lists of data) are skipped: a contract is a JSON object with `$schema`, `openapi` or `commands`.
- **`moon run lattice:breaks`** runs it with the Python check, against `origin/main`.
- **What is left to the author:** unions (`anyOf`, `oneOf`), lists such as an OpenAPI operation's parameters, `$ref` targets and `additionalProperties` aren't compared. A narrowed union is a break to mark by judgement, as ADR-0012 leaves a changed type alias.

[Versioning rules](../versioning.md) says the same for people who build on the contracts.

## Options considered

| Option | Finds a removed field | False alarms |
|---|---|---|
| **A structural diff of each file against the last release (chosen)** | Yes, with the file and path | A new required response field, unless it is in `output_schema` or `responses` |
| An off-the-shelf schema diff tool | Yes | Fewer, but each is a dependency, and none reads a command catalog |
| The drift tests alone | No: they hold a file to its code, not to the release | None |
| Python's API check alone (ADR-0012) | No | None |

## Consequences

- Easier: a removed or narrowed field in a published contract fails the pull request that makes it, with the file and path, until it is marked.
- Easier: an adapter author or an outside client has a rule for how long a deprecated name lasts.
- Harder: a change a tool can't see, such as a union narrowed or a field's meaning changed, needs the author's judgement.
- Harder: a new required property in an OpenAPI schema that both a request and a response use reads as a break, and is marked.
- Not here: `upgrading-to-0.3.md` and its upgrade test, adapters declaring the protocol versions they support, and reflexr's tolerance of added fields in events are separate changes under [#946](https://github.com/alexnodeland/lattice/issues/946).
- Rollback: remove the schema step from `scripts/breaks.py` and `scripts/schema_breaks.py`.
