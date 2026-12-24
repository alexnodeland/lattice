# ADR-0046: stackr's images, checked each night against the advisories their projects publish

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

## Context

osv-scanner reads `uv.lock` and `bun.lock` on every pull request and every night. Nothing read the services stackr runs: about 30 images, pinned by tag and digest, that no lockfile names. Renovate proposes their updates, but says nothing of why one matters, holds some back for a person ([ADR-0005](0005-renovate-runs-in-lattices-own-actions.md)), and limits how many it opens. On 2026-12-23 an operator's copy of LiteLLM, Umami and the OpenTelemetry Collector had flaws rated critical, with fixed versions published, and lattice learned of it by a person looking.

The owner asked for the check in 0.3.0, ahead of the rest of [#1053](https://github.com/alexnodeland/lattice/issues/1053).

Two ways to check were replayed on those versions.

- **Scanning the images' packages** (osv-scanner 2.6.0's `scan image`) found one of LiteLLM's four critical flaws, and neither of Umami's. A service is seldom a package of its own image: Umami, Valkey and Plane are files copied into it. It also listed 44 to 280 findings in each image's base system and libraries, which only a new image from its project can fix.
- **The advisories each project publishes** had all of them, with the versions that have the flaw and those that fix it.

## Decision

- **Nightly checks each image's version against what its project publishes.** `scripts/image_advisories.py` finds every image pinned by digest under `packages/stackr`, wherever it is: a compose file, a Dockerfile, the AWS recipe, a script. `image-advisories.toml` names each one's sources: its project's advisories on GitHub, or a package in the OSV database, for a project such as PostgreSQL that publishes none on GitHub.
- **An image with no source fails,** on the pull request that adds it, through lattice's tests. One that can't be checked, or that no deployment runs, says why in the file.
- **A flaw rated high or critical fails the night.** The rest are counted. A range written so that the script can't read it fails too, for a person to read: projects write them by hand.
- **Two entries quiet a finding, each with a reason and a date it lapses.** `[[ignored]]` is one flaw that the image doesn't have. `[[updating]]` is one version of an image whose update is being prepared; it covers no other version. Once an entry has nothing to quiet, the report says so.
- **It doesn't run on pull requests.** A flaw published today would fail a change that has nothing to do with it.

SBOMs, a scan of the images lattice builds, and a policy with deadlines stay with #1053, in 0.4.0.

## Options considered

| Option | Finds a service's own flaws | Noise |
|---|---|---|
| **Projects' advisories, by version (chosen)** | Those its project publishes | A few old advisories with careless ranges |
| A scan of each image's packages | Only where the service is a package | Dozens of findings an image, few of them ours to fix |
| Both | All | As the scan's |
| Renovate's updates alone | None: an update doesn't say what it fixes | None |

## Consequences

- Easier: a new flaw in a service shows within a day, with the version that fixes it.
- Harder: the file is kept by hand. An advisory whose range is wrong needs an entry, and each entry comes back at its date.
- Harder: a flaw that a project fixes without publishing it is missed, and so is one in an image's base system. #1053's scan is for those.
- Harder: the night depends on GitHub's and OSV's APIs. If one can't be read after three tries, the job fails, since the images weren't checked.
- Revisit: when #1053 adds the scan, whether the two report in one place.
- Rollback: remove the job, the script and the file.
