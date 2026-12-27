# Architecture decision records

Each record captures one decision about lattice as a whole: the context that forced it, the options considered, and the consequences we accepted. Records are immutable once accepted; a changed decision gets a new record that amends or supersedes the old one. A decision about one package is recorded in that package's own series, in `docs/<package>/adr/`. The proposal that made lattice is [stackr RFC-0003](../stackr/rfcs/0003-one-repository-lattice.md), and these records begin with what its move decided that the RFC's design didn't.

Outside its own series, a record is named with its package, as in "reflexr ADR-0003", and these as "lattice ADR-0002".

| ADR | Title | Status |
|---|---|---|
| [0001](0001-lattices-brand.md) | lattice's brand | Accepted, amended by [0014](0014-portalrs-and-grantrs-marks.md) |
| [0002](0002-ci-runs-every-affected-project-and-its-dependents.md) | CI runs every affected project and its dependents | Accepted, amended by [stackr ADR-0018](../stackr/adr/0018-the-template-pins-the-libraries-at-its-own-commit.md) |
| [0003](0003-ci-on-pull-requests-nightly-on-main-and-a-required-title-check.md) | CI on pull requests, Nightly on main, and a required Title check | Accepted, amended by [0012](0012-title-checks-the-breaks-in-the-public-apis.md), [0016](0016-a-merge-queue-on-mergify.md), [0017](0017-ci-installs-its-toolchain-from-a-cache-with-retries.md) and [0045](0045-pull-requests-run-the-checks-and-the-merge-queue-runs-the-jobs-that-build-and-start.md) |
| [0004](0004-one-github-app-for-release-please-and-renovate.md) | One GitHub App for release-please and Renovate | Accepted |
| [0005](0005-renovate-runs-in-lattices-own-actions.md) | Renovate runs in lattice's own Actions | Accepted, amended 2026-12-23 |
| [0006](0006-release-please-first-versions-pre-1-0-bumps-and-what-releases.md) | release-please: first versions, pre-1.0 bumps, and what releases | Accepted, amended by [0023](0023-publishing-to-pypi-from-the-release-workflow.md) |
| [0007](0007-a-timeout-on-every-test-and-every-job.md) | A timeout on every test and every job | Accepted; amended by [0028](0028-a-stuck-test-fails-by-a-signal-and-its-worker-carries-on.md) |
| [0008](0008-one-resolution-litellm-held-at-1-83-0.md) | One resolution, with litellm held at 1.83.0 | Accepted, amended 2026-12-23 |
| [0009](0009-one-dev-container-at-the-root.md) | One dev container, at the root | Accepted |
| [0010](0010-every-projects-tests-run-in-a-random-order.md) | Every project's tests run in a random order | Accepted |
| [0011](0011-codeql-and-scorecard.md) | CodeQL on every change, and Scorecard every week | Accepted |
| [0012](0012-title-checks-the-breaks-in-the-public-apis.md) | The Title check holds each break in a public API to its marking | Accepted |
| [0013](0013-pyright-stays-until-ty-can-replace-it.md) | pyright stays until ty can replace it | Accepted |
| [0014](0014-portalrs-and-grantrs-marks.md) | portalr's and grantr's marks | Accepted |
| [0015](0015-acceptance-tests-against-the-reference-applications.md) | Acceptance tests against the reference applications | Accepted, amended by artifactr 0061 and 0063, and reflexr 0060 and 0061 |
| [0016](0016-a-merge-queue-on-mergify.md) | A merge queue on Mergify | Accepted, amended by [0024](0024-a-parallel-batched-merge-queue.md) |
| [0017](0017-ci-installs-its-toolchain-from-a-cache-with-retries.md) | CI installs its toolchain from a cache, with retries | Accepted, amended 2026-12-23 |
| [0018](0018-lattice-core-what-the-libraries-share.md) | lattice-core, what the libraries share | Accepted, amended by [0020](0020-the-telemetry-contract-needs-no-extra.md) and [0021](0021-the-refusal-schema-needs-no-extra.md) |
| [0019](0019-a-tag-for-each-tenants-workspace.md) | A tag for each tenant's workspace | Accepted |
| [0020](0020-the-telemetry-contract-needs-no-extra.md) | The telemetry contract needs no extra | Accepted |
| [0021](0021-the-refusal-schema-needs-no-extra.md) | The refusal schema needs no extra | Accepted |
| [0022](0022-litellm-requests-carry-the-propagated-trace-tags.md) | LiteLLM requests carry the propagated trace tags | Accepted |
| [0023](0023-publishing-to-pypi-from-the-release-workflow.md) | Publishing to PyPI from the release workflow | Accepted, amended by [0026](0026-a-distribution-needs-a-reason-integrations-are-extras.md); approval rule and exact-version check superseded by [0031](0031-one-approval-publishes-every-package-a-release-made.md) |
| [0024](0024-a-parallel-batched-merge-queue.md) | A parallel, batched merge queue | Accepted, amended 2026-10-30; amended by [0045](0045-pull-requests-run-the-checks-and-the-merge-queue-runs-the-jobs-that-build-and-start.md) |
| [0025](0025-formal-specs-in-tla-and-lean.md) | Formal specs in TLA+ and Lean | Accepted, amended 2026-12-24 |
| [0026](0026-a-distribution-needs-a-reason-integrations-are-extras.md) | A distribution needs a reason; integrations are extras | Accepted |
| [0027](0027-integrations-switched-per-workspace-through-one-port.md) | Integrations switched per workspace, through one port | Accepted |
| [0028](0028-a-stuck-test-fails-by-a-signal-and-its-worker-carries-on.md) | A stuck test fails by a signal, and its worker carries on | Accepted |
| [0029](0029-each-wheel-checked-at-its-floors.md) | Each wheel checked at its floors | Accepted |
| [0030](0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md) | Settings: typed, declared in lattice-core, and only narrowed below the operator | Accepted, amended by 0038 and 0051, and amended 2026-12-24 |
| [0031](0031-one-approval-publishes-every-package-a-release-made.md) | One approval publishes every package a release made | Accepted, amended 2026-12-25 |
| [0032](0032-the-capability-registry-in-lattice-core-four-tiers-three-effects-and-entry-points.md) | The capability registry in lattice-core: four tiers, three effects, and entry points | Accepted |
| [0033](0033-egress-pinned-by-an-original-dst-cluster-that-the-authorizer-addresses.md) | Egress pinned by an ORIGINAL_DST cluster that the authorizer addresses | Accepted |
| [0034](0034-two-secrets-stores-in-0-3-0-supabase-vault-where-postgres-can-hold-it-aws-secrets-manager-on-aws.md) | Two secrets stores in 0.3.0: Supabase Vault where Postgres can hold it, AWS Secrets Manager on AWS | Accepted |
| [0035](0035-one-approval-per-call-bound-to-its-arguments-declared-in-lattice-core-and-stored-by-grantr.md) | One approval per call, bound to its arguments, declared in lattice-core and stored by grantr | Accepted |
| [0036](0036-egress-decided-by-one-pure-function-hosts-the-operators-and-internal-destinations-declared-per-purpose.md) | Egress decided by one pure function: hosts the operator's, and internal destinations declared per purpose | Accepted |
| [0037](0037-the-enforcement-path-in-lattice-core-refusals-by-step-approvals-resumed-by-id.md) | The enforcement path in lattice-core: refusals by step, approvals resumed by id | Accepted, amended 2026-10-31 and 2026-12-24 |
| [0038](0038-approval-asked-by-tiers-a-union-resolved-setting-names-and-admin-high-confirmed-by-its-caller.md) | Approval asked by the tiers a union-resolved setting names, and admin_high confirmed by its caller | Accepted |
| [0039](0039-the-conformance-harness-a-suite-per-port-each-check-on-a-fresh-adapter-in-an-owner-of-its-own.md) | The conformance harness: a suite per port, each check on a fresh adapter, in an owner of its own | Accepted |
| [0040](0040-bindings-declared-in-lattice-core-stored-by-grantr-beside-the-operators-layer.md) | Bindings declared in lattice-core, stored by grantr beside the operator's layer | Accepted |
| [0041](0041-the-command-declaration-a-capability-with-its-toolset-exposure-route-and-surfaces-in-a-static-catalog.md) | The command declaration: a capability with its toolset, exposure, route and surfaces, in a static catalog | Accepted |
| [0042](0042-parity-every-operation-names-its-command-and-one-test-holds-the-catalogs-to-grantr.md) | Parity: every operation names its command, and one test holds the catalogs to grantr | Accepted, amended 2026-12-26 |
| [0043](0043-portr-a-package-of-its-own-on-lattice-core-reaching-commands-only-through-the-registry.md) | portr, a package of its own on lattice-core, reaching commands only through the registry | Accepted |
| [0044](0044-tenant-wide-commands-called-with-no-workspace-and-checked-on-the-tenant.md) | Tenant-wide commands, called with no workspace and checked on the tenant | Accepted |
| [0045](0045-pull-requests-run-the-checks-and-the-merge-queue-runs-the-jobs-that-build-and-start.md) | Pull requests run the checks, and the merge queue runs the jobs that build and start | Accepted, amended 2026-12-23 |
| [0046](0046-stackrs-images-checked-each-night-against-the-advisories-their-projects-publish.md) | stackr's images, checked each night against the advisories their projects publish | Accepted |
| [0047](0047-published-schemas-versioned-per-contract-and-checked-against-the-last-release.md) | Published schemas, versioned per contract and checked against the last release | Accepted |
| [0048](0048-codr-a-library-for-code-sessions-on-lattice-core-importing-no-library.md) | codr, a library for code sessions on lattice-core, importing no library | Accepted |
| [0049](0049-a-tainted-callers-calls-decided-by-three-union-resolved-settings-that-name-tiers-and-effects.md) | A tainted caller's calls decided by three union-resolved settings that name tiers and effects | Accepted |
| [0050](0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md) | An agent's own tools go through the enforcer where they run, each named as the capability it is | Accepted, amended 2026-12-24 |
| [0051](0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md) | A person's own layer, a switch, a number for each name, and what a failed read answers | Accepted, amended 2026-12-25 |
| [0052](0052-a-preference-a-setting-the-nearest-layer-decides-since-none-of-its-values-permits-more.md) | A preference: a setting the nearest layer decides, since none of its values permits more | Accepted |
| [0053](0053-a-limit-on-the-size-of-a-requests-body-and-a-websockets-message-set-where-the-application-is-built.md) | A limit on the size of a request's body and a WebSocket's message, set where the application is built | Accepted |

To add a record, copy [`template.md`](template.md) to the next number and add a row above. Each package's series uses the same template.
