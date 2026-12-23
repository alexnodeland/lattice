# ADR-0045: Pull requests run the checks, and the merge queue runs the jobs that build and start

**Status:** Accepted, amended 2026-12-23 (see Amendment)
**Date:** 2026-12-23
**Deciders:** Alex Nodeland

Amends [ADR-0003](0003-ci-on-pull-requests-nightly-on-main-and-a-required-title-check.md), whose `ci.yml` ran every job on every pull request, and [ADR-0024](0024-a-parallel-batched-merge-queue.md), whose batches passed on `CI` alone.

## Context

CI had become what a change waits for. Read with `gh` on 2026-12-23:

- **From the `queue` label to the merge took a median of 74 minutes** over the last 55 labelled pull requests (2026-10-31 to 2026-12-23), 90th percentile 223. The batch's own run, when green, took a median of 21 minutes, 90th percentile 50, so most of the wait was for a turn.
- **Every change ran everything twice,** on its pull request and on its batch. A run is about 40 jobs and 115 runner-minutes.
- **One run fills the runners.** Across 7,773 jobs, no more than 40 ran at once, and for two hours of the sample it was 36 or more. ADR-0024 took the limit to be 20.
- **The jobs that build images or start containers take about three quarters of the minutes,** and rarely fail alone: of 23 failed runs of people's pull requests, 4 failed only in them. In the last 40 batches, 2 did.

Reading the runs also showed that two jobs never ran. `AWS (tier 2)` and `Release images (published to a registry of its own)` had no status function in their `if:`, and Actions skips such a job when any job above it was skipped. `Release pull request`, above both since 2026-10-28, is skipped on every pull request but a release's. Of the last 80 merged batches, 59 needed the first and 48 the second, and all of them skipped it. `CI` stayed green, since it allowed both to skip whatever the reason. Tier 2 passed every night meanwhile.

## Decision

- **A pull request runs the checks:** Check, Check (web), Tests, Specs, Floors, AWS (tier 1), GoTrue, Dependency review and OSV. Lint, types, tests at 100% coverage and the specs still answer on the pull request itself.
- **The merge queue's batch runs those and the full jobs:** Images, Thin images, Native files, Umami retention, Release images, Acceptance, AWS (tier 2), Template and Smoke. They run once, on the tree that will be `main`, before it is.
- **The `full-ci` label runs the full jobs on a pull request,** for a change that only they test, such as stackr's. Affected reads the label as it runs, so label the pull request and re-run CI.
- **The queue merges on a check of its own, `Full CI`.** It exists only on a batch, and passes only when `CI` did with the full jobs run, or with no package affected. `CI` alone wouldn't do: it is green on a pull request without them, and Mergify can check a lone pull request in place, without a draft. A mistake here stops the queue instead of merging what wasn't tested.
- **A job may be skipped only for its own reason.** `CI`'s `allowed-skips` lists tier 2 only when its inputs didn't change, and the publishing job only when no image was built, so the two that never ran would have failed it. Both run again.
- **`tests/test_ci.py` holds the rules.** It evaluates each job's `if:` and `allowed-skips` as Actions does, for each kind of pull request, and compares what runs with what should.

## Options considered

| Option | A pull request waits for | What reaches `main` untested |
|---|---|---|
| **The full jobs on the batch alone (chosen)** | The checks, about a quarter of the minutes | Nothing the queue merges |
| Every job on both, made faster | Every job; the runners stay the limit | Nothing |
| More runners, paid for | Every job, sooner | Nothing |
| The full jobs at night alone | The checks | A day's failures in them |

Runners of our own were ruled out: the repository is public, and a fork's pull request could run code on them.

## Consequences

- Easier: a pull request's run is 12 jobs in place of about 40, so several run at once, and batches wait less for runners.
- Harder: a failure in a full job shows in the queue, after a retry and, in a batch of several, after it is split. On the sample above, that is about one failed pull request in six. Renovate's image updates are tested by little else.
- Harder: **the merge button skips the full jobs.** The ruleset requires `CI` and `Title`, and a pull request's `CI` no longer includes them. Nightly doesn't run Native files, Umami retention, Acceptance, Template or Smoke either, so what merges that way is tested by them in the next batch. The queue is how pull requests merge ([CONTRIBUTING.md](https://github.com/alexnodeland/lattice/blob/main/CONTRIBUTING.md#merging)). A ruleset that lets only Mergify update `main` would close this; that is the owner's setting.
- Revisit: measure the same figures after 40 merges. If batches no longer wait for runners, raise `max_parallel_checks`.
- Rollback: revert the pull request. `ci.yml` and `.mergify.yml` go back together, since the queue would otherwise wait for a check that no longer exists.

## Amendment (2026-12-23)

**Only the queue updates `main`.** Once this had merged and one full batch had passed ([#1432](https://github.com/alexnodeland/lattice/pull/1432), 38 jobs and `Full CI`), the owner had a ruleset added, `main: only the merge queue`: it restricts updates of `main`, and Mergify's app is the only actor that may bypass it. The merge button therefore no longer skips the full jobs, because it no longer merges. It is a ruleset of its own, beside `main`'s, so the exemption covers that restriction alone: `CI`, `Title`, squash merges and a linear history still bind Mergify.

Harder: when Mergify is down, nothing merges until an administrator turns the ruleset off. [ADR-0016](0016-a-merge-queue-on-mergify.md) counted on merging by hand then; that now takes this step first.
