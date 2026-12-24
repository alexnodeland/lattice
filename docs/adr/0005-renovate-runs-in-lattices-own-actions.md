# ADR-0005: Renovate runs in lattice's own Actions

**Status:** Accepted, amended 2026-12-23 (see Amendment)
**Date:** 2026-09-30
**Deciders:** Alex Nodeland

## Context

[RFC-0003](../stackr/rfcs/0003-one-repository-lattice.md#ci-and-tooling) replaced the repositories' Dependabot with Renovate, configured in `renovate.json`, and assumed Mend's hosted Renovate app, installed on the repository. On the day, Mend's hosted app turned out to require a Mend account, and to hold write access to the repository from a service outside GitHub. The maintainer chose to keep lattice's infrastructure within GitHub.

## Decision

- **Renovate's open-source CLI runs from `renovate.yml`,** through `renovatebot/github-action`, every day at 05:17 UTC and by hand, one run at a time.
- **It acts as lattice's App,** as [ADR-0004](0004-one-github-app-for-release-please-and-renovate.md) records.
- **It commits through GitHub's API** (`RENOVATE_PLATFORM_COMMIT`), so its commits are signed.
- **`renovate.json` is required, and there is no onboarding.** The configuration is RFC-0003's, with Renovate's `pre-commit` manager, which is off by default, turned on, so the hooks' revisions in `.pre-commit-config.yaml` move too.
- **Dependabot's security updates stay off.** The dependency graph and its alerts are on, since the dependency review action needs the graph; what they report that doesn't apply is recorded as [ADR-0008](0008-one-resolution-litellm-held-at-1-83-0.md) says.

## Options considered

| Option | Services outside GitHub | Runs on | Needs |
|---|---|---|---|
| **The CLI in lattice's Actions (chosen)** | None | lattice's runners, free for a public repository | A workflow, and the App |
| Mend's hosted app (RFC-0003) | Mend, with write access | Mend's | A Mend account |

## Consequences

- Easier: nothing outside GitHub holds access to lattice, and Renovate's runs and logs are Actions runs, beside the rest.
- Harder: Renovate runs once a day, not on Mend's schedule or its webhooks; anything asked of it waits for the next run, or a run by hand.
- Harder: a failed run is lattice's to notice, among its own Actions runs, where Mend's app would have reported on it.

## Amendment (2026-12-23)

**Routine updates come in weekly groups, and majors wait to be asked for.** Renovate holds at most ten pull requests open at once by default, and opens no more while they stay open. Ten did: updates from October that nobody had queued. So 135 updates waited on the Dependency Dashboard. Had they opened, each would have come alone, and each merge would have put the others that move `uv.lock` or `bun.lock` in conflict.

- **One pull request a week for each ecosystem,** on Mondays: the Python packages in `uv.lock`, the web packages, the GitHub Actions (each minor and patch versions, and the actions' digests), and the container images' patches and digests. They are opened before any other (`prPriority`).
- **A major version waits on the Dependency Dashboard** until it is ticked there, since it needs work and would hold a place until someone does it.
- **What needs reading on its own still comes alone:** every minor version of an image, since a service can change what it stores, and the groups `renovate.json` already had (Langfuse, Playwright, TanStack Router, Bun), with Plane's images now one of them.
- **Security updates are in no group and wait for no Monday:** Renovate opens them at once.
- **Twenty open at once** (`prConcurrentLimit`), and no limit per hour (`prHourlyLimit: 0`): Renovate runs once a day here, so its default of two an hour would open two of a Monday's four groups.

The limits only help if what is open gets merged: a routine update that is green is queued the week it comes. When one update breaks a group, hold it back with a rule of its own (`allowedVersions`, with the reason in its `description`) or give it a group of its own, and the rest go on. If that happens most weeks, split the group.

## Amendment (2026-12-23): routine updates merge themselves

The owner decided on 2026-12-23 that a routine update merges once every check has passed, with nobody to queue it. The groups above only help if someone queues them each week, and from October to December nobody did.

- **Renovate labels the weekly groups `queue`,** and Mergify does the rest, as for any pull request with that label: its own `CI` and `Title` must pass, and then `CI` and `Full CI` on its batch, which run the jobs that build images and start the stack ([ADR-0045](0045-pull-requests-run-the-checks-and-the-merge-queue-runs-the-jobs-that-build-and-start.md)). TanStack Router's and Playwright's packages, which move together in groups of their own, are web packages and go the same way.
- **One that fails is taken out of the queue** and stays open. A person looks into it, or Renovate's next change to it brings it back to be checked again.
- **These still wait for a person,** each in a group of its own, since Renovate gives a group the labels of everything in it:
  - a major version, and a minor version of an image, as above;
  - an image that may keep data or change a database's tables as it starts, which is every image but the twelve `renovate.json` names. Every check starts it empty, so none can say what an update does to one with data in it;
  - an action that no pull request's checks run, such as the one that publishes to PyPI. `tests/test_renovate.py` fails if the workflows gain one that isn't on the list;
  - a security update, labelled `security`. It comes without the three days' wait;
  - what was in no weekly group before: Bun, proto, the pre-commit hooks and the lockfiles' own refresh.
- **An action's release now waits three days,** as PyPI's and npm's do.

**What this accepts:**

- A dependency that passes every check and is still bad reaches `main`, and the next release, without anyone reading it. The three days give others time to notice first.
- An action's date is its tag's or that commit's, which its author sets, so the wait is no defence against an author who lies about it. A rebuilt image has no wait, since a registry doesn't say when a digest was made.
- GitHub's own `actions/checkout`, `actions/upload-artifact` and `actions/download-artifact` merge themselves, since every pull request runs them, and the release jobs that may write use them too.

To go back, remove `"labels": ["queue"]` from `renovate.json`.

**Corrected the same day,** before the first weekly group: the list of actions that wait was too short. An update to the actions alone touches no package, so CI skips the jobs that build images and test packages, and `Full CI` rightly passes without them. An action that only those jobs use would have merged with nothing having run it. So `actions/setup-java`, `supabase/setup-cli`, `actions/upload-artifact` and `actions/download-artifact` wait for a person too, and the last point above holds for `actions/checkout` alone. `tests/test_renovate.py` now counts an action as checked only where a job that such an update runs uses it, in a step that doesn't wait for a failure.

The weekly groups also have no limit on how many pull requests may be open (`prConcurrentLimit: 0`). Coming first wasn't enough: Renovate's first run under these rules opened twenty updates that wait for a person, which is every place there is, and a Monday's groups couldn't have opened until some were merged.

The list of what merges itself was too short as well. Nine of those twenty were minor versions of images that keep nothing, or of moon, TFLint and uv, which CI runs. An image's minor version waited because a service can change what it stores, and these store nothing. So they join the weekly groups that queue themselves: the images with the container images, and the tools in a group of their own, three days after a release. Still for a person: a minor version of the `python` image, which is a new version of the language, and of `oven/bun`, which moves with `.prototools`; OpenTofu, which writes a deployment's state; and proto, whose digests move by hand.
