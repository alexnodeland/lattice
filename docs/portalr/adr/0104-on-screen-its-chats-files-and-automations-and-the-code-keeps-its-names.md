# ADR-0104: On screen it's chats, files and automations, and the code keeps its names

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland

## Context

The portal's words came from the libraries: artifactr's threads and artifacts, and reflexr's rules. They are exact in the libraries, and they mean little to a person who has not read the docs. A "thread" is a chat to anyone who has used one, an "artifact" is a file, and a "rule" that wakes an agent and runs a graph is an automation. The owner decided that people should see the words they already know.

## Decision

In the app, admin and the kit (`app`, `admin` and `ui`), a person reads **chats**, **files** and **automations**: wherever the portal shows a thread, an artifact or a reflexr rule, in a heading, a label, a page title, an empty state, a confirmation, an error the portal writes itself, a live announcement, the palette and admin's labels. The grammar follows: "a file", "an automation", "Automations' runs", "Chat not found". Where the kind of an artifact is shown as it is stored, the kind `rule` is shown as "automation".

## What stays

- **Everything that is not read by a person.** Routes and addresses, names of files, components, types, props, events, commands and test ids, `aria-*` ids, storage keys, CSS, and action names such as `artifactr:post_message`.
- **What a model reads.** Tool names, tool descriptions and prompts. Changing them would change what the agent is told, and would break the prompt cache.
- **What a server says.** Every message from artifactr, reflexr or grantr, even where the portal shows it. The portal does not rewrite another package's words.
- **The libraries.** Their docs, log lines and audit facts say thread, artifact and rule, as they are written.
- **"Runs", "Turns" and "Proposals"** stay as they are for now.
- **A person's own words in a fixture,** such as the title of a test chat.

## The gate

`client:test` reads every source of `app`, `admin` and `ui` with the TypeScript compiler's parser (`client/scripts/shown-words.ts`) and fails on a shown string that says thread, artifact or rule as a whole word. A shown string is JSX text, the attributes a person meets (`label`, `title`, `aria-label`, `placeholder` and the like), and any other string or template that reads as words. Comments, imports, types, styles, comparisons and test files are not read. The few exceptions are listed in the check, each with its reason; there are none today. The check lives in `client`, whose own TypeScript 6 has the compiler's API that TypeScript 7 does not export yet ([ADR-0007](0007-typescript-7-and-6-only-where-a-tool-needs-its-api.md)); `client:test` already reads the UIs' sources and reruns when they change.

## Consequences

- A person sees one vocabulary, and the screen and the docs of the portal agree.
- The libraries' docs say thread where the screen says chat. The portal's docs say once, where they introduce it, that they are the same thing, and its [guide to the app](../guides/app.md) uses the screen's words.
- Code and screen differ: `threads/$thread.tsx` shows "Chat", and a search for a word on screen does not find its file. The gate keeps the two from drifting back, and a new area is named in the screen's words first.
- A message from a server can still say "thread" inside a page that says "chat". That is a message from another package, and the fix is in that package.
