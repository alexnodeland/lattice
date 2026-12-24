# ADR-0105: A connected app's command is its vetted release's own program, checked where it is installed

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland
**Amends:** [ADR-0085](0085-connected-apps-an-operators-own-freecad-or-blender-through-a-vetted-mcp-server.md), whose operator's `command` was started as given

## Context

A connected app's server is started with a command the operator gives, and lattice adds `--host`, which it holds to loopback or a tailnet. ADR-0085 said that lattice doesn't verify the install. Trying another app through the same code showed what that leaves open:

- **The host rule holds only for a server that reads `--host`.** A bridge that takes its server's address as an argument of its own accepted `--host 127.0.0.1`, ignored it, and connected to the address in the command. Nothing looked at that one.
- **The version check doesn't see the release.** FreeCAD's server reports no version and Blender's reports its MCP library's, so an install of another release passes. The digests catch a tool whose description changed, not one whose code did under the same description.

Both are an operator's mistakes and not an attacker's way in, since whoever writes the command can run anything. But the guide promises both checks, and an operator relies on them.

## Decision

- **A command is one program, with no arguments.** `Connection` refuses anything else as it is made. What the server is told comes from `host`, `port`, the entry's variables and the named secrets.
- **The program must be the vetted release's own.** Before each start, `Connection` looks up the entry's `version`, such as `freecad-mcp==0.1.27`, in the environment the program is in: the installer's metadata beside its `bin` must have that release, and name the program among its console scripts. If not, nothing is started. Links are followed, so a program that `uv tool install` linked works.
- **Nothing is run to find out,** and it is looked up at each start, so an upgrade under a running runner is caught at the next call.
- **The reported version and the digests are still checked,** as before.

This still doesn't contain a hostile server, and a forged install passes. The guide's locked requirement with hashes is what protects the install itself.

## Options considered

### Option A: The release's own program, by its installer's metadata (chosen)

| Dimension | Assessment |
|---|---|
| Complexity | Low: one function on the standard library |
| What it catches | Another release, another program, a launcher, a bridge |
| What it asks of an operator | The install the guide already describes |

**Pros:** One rule closes both gaps; nothing of the server's runs first.
**Cons:** Only for servers installed as Python packages, as both vetted ones are. `uvx` and `python -m` no longer work as commands.

### Option B: Refuse arguments that look like an address

| Dimension | Assessment |
|---|---|
| Complexity | Low, and never finished |
| What it catches | The addresses it knows how to read |

**Pros:** Launchers keep working.
**Cons:** A list of what to refuse misses the next spelling, a configuration file or a variable. It leaves the version unchecked.

### Option C: Ask the program for its version

| Dimension | Assessment |
|---|---|
| Complexity | Medium: each server has its own way, or none |
| What it catches | Another release, if the server says so |

**Cons:** It runs the program to decide whether to run it, and neither vetted server answers with its release.

## Consequences

- **Easier:** the guide's two promises hold for any command an operator writes.
- **Harder:** an operator who started a server through `uvx`, or with options of their own, installs it as the guide says instead. The error says what a command is.
- **Harder:** a server that isn't a Python package needs a way of its own to be recognized before it can be vetted.
