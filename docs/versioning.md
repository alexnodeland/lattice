# Versioning rules

How lattice's published contracts change, and what an application, an adapter or an outside client can rely on. The rules are [ADR-0047](adr/0047-published-schemas-versioned-per-contract-and-checked-against-the-last-release.md)'s; this page is for the people who build on them.

A package publishes its contracts as files in its `schemas/` folder: JSON Schemas such as `commands.v1.json` in lattice-core, OpenAPI documents (`*.openapi.json`), and command catalogs (`*.commands.json`). They are generated from the code and checked in, so a change to a contract is a change to a file in a pull request.

## Versions

- A JSON Schema's file name carries its major version: `commands.v1.json`. Within `v1`, nothing a client relies on is removed. An incompatible change is a `v2` file, published beside `v1` for the deprecation period below.
- An OpenAPI document or a command catalog is versioned with its package. Before 1.0, a break raises the package's minor version.

## What counts as breaking

| Breaking | Not breaking |
|---|---|
| Removing a property, a command, an OpenAPI path or one of its methods | Adding an optional property, a command, a path or a method |
| A property that is newly required in what a client sends | A new required property in what lattice sends |
| A type no longer admits what it did | A type admits more |
| An enum drops a value | An enum gains a value; a new event type |
| Changing what a field means | Changing a description |

A client should ignore the properties and event types it doesn't know. reflexr already reads an event of an unknown type as an `UnknownEvent`.

## Deprecation

A name that is going away is marked deprecated, with its replacement, in its description. It stays for one minor release of its package after the release that deprecates it. Removing it is a break, and its pull request is marked `!` with a `BREAKING CHANGE:` footer, so the release notes say so.

## How CI holds it

`moon run lattice:breaks` compares each package's `schemas/*.json` with the same files at its last release tag, as it does the public Python API ([ADR-0012](adr/0012-title-checks-the-breaks-in-the-public-apis.md)). The Title check fails a pull request that adds a break without the `!` in its title or a `BREAKING CHANGE:` footer. A file the last release didn't have is new, and passes.

The check reads removed properties, commands, paths and methods, newly required properties, narrowed types and enums, and removed files. It doesn't read unions, lists such as an operation's parameters, or meaning: mark those by judgement.
