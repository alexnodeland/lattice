# reflexr's workflow runs, in TLA+

[`WorkflowRun.tla`](WorkflowRun.tla) is a model of how reflexr will run a workflow ([RFC-0012](../../rfcs/0012-the-six-primitives-and-the-workflow-spec.md)), and TLC checks it ([lattice ADR-0025](../../adr/0025-formal-specs-in-tla-and-lean.md)). It is the second of lattice's formal specs, after [artifactr's thread claim](../../artifactr/spec/README.md), and the first written before the code: the multi-step executor does not exist yet, and the spec comes first so that the executor is built to it ([#967](https://github.com/alexnodeland/lattice/issues/967)). It does not gate 0.3.0, which ships a one-step `agent_task` workflow.

It models one workflow run, and the sub-runs it spawns, over a few executors. A run is a sequence of steps. An executor claims a run under a lease, which gives it the run's next **epoch** ([ADR-0066](../adr/0066-an-epoch-fences-each-attempt.md)), and every write it makes checks that epoch, so a stale attempt is refused. It begins a step, sends the step's effect to an outside system that deduplicates by the step's idempotency key, and checkpoints ([ADR-0043](../adr/0043-graph-checkpoints.md)). A failed attempt retries until the step's attempts are spent, and the run is dead-lettered. The clock ticks as an action of its own, and executors crash, and leases lapse, at every step.

What the model covers, each as the RFC states it:

- **Step states:** `pending`, `running`, `waiting`, `done` and `failed`, with a run's own `pending`, `running`, `waiting`, `done`, `dead` and `cancelled`.
- **Checkpoint and resume:** a step is done only when a fenced write says so; a run resumes under a new epoch after a crash or a lapse, and a step a dead attempt left running starts over.
- **Retries and dead letters:** attempts per step, and a run whose step spent them, or whose approval was refused, or whose budget ask was refused, is dead-lettered.
- **`parallel` and `map` as sub-runs** (Decision Q2): a fork step spawns a sub-run for each branch, parks its run, and resumes when every branch is done. A branch that dies dead-letters the run and cancels the other branches.
- **Waits with timeouts:** a wait step parks its run, without a lease, until its event arrives or its timeout passes (W5).
- **Approvals and pre-approval:** an outbound step has an approval of its own, which is asked, granted, denied, lapses, or is invalidated by a replan; a plan's approval pre-approves each outbound step as the plan's version defines it, for a window.
- **Cancellation,** of a run and its sub-runs, at any time.
- **Replanning:** a new version of the root's steps, where a done step whose definition is unchanged stays done, and a changed step, and each step after it, starts again under its new definition, with the approvals it had invalidated.
- **Budgets:** an attempt spends; one that would overspend asks for an extension, which is granted, denied or lapses (W10).

The [action table](#the-actions-and-the-code-they-model) maps each step of the model to the code it stands for, which for the executor is code not yet written. It is an argument, made by reading the RFC and the code that exists: `scripts/check_spec.py` checks only that each action exists in the spec and each function it names exists in reflexr.

## What a run of TLC shows

TLC explores every behaviour within the bounds each configuration sets, and no other. A property that holds there is a small-scope claim, not a proof: two executors, a run of two steps, one fault of each kind. Nothing beyond the bounds is checked, and the bounds are small so that a pull request waits about four minutes for all of them. Faults are split among configurations, as a crash with a replan and a plan's approval together reaches too many states for a pull request.

| Configuration | Where it runs | Steps and bounds | Checks |
|---|---|---|---|
| [`WorkflowRun.cfg`](WorkflowRun.cfg) | CI, when the spec or what it models changes (about 30 seconds) | A work step, then an outbound one; a crash, a lease that lapses under a live holder, a cancellation, a budget of 2 that a retry exceeds; no replan | I1 to I3, I5's names, I6 |
| [`WorkflowRunPlan.cfg`](WorkflowRunPlan.cfg) | CI, likewise (about 30 seconds) | The same, replanned once, with a plan's approval; no crash, lapse or cancellation | I1 to I6, with a replan and a pre-approval |
| [`WorkflowRunReplan.cfg`](WorkflowRunReplan.cfg) | CI, likewise (about 30 seconds) | The same, replanned once, with a crash | The same, with a stale attempt beside a replan |
| [`WorkflowRunBranches.cfg`](WorkflowRunBranches.cfg) | CI, likewise (about 30 seconds) | A work step, then a fork of two sub-runs (one works, one sends); a crash, a cancellation; one attempt | The same, with sub-runs |
| [`WorkflowRunBranchPlan.cfg`](WorkflowRunBranchPlan.cfg) | CI, likewise (about 30 seconds) | The fork, replanned once | The same, with sub-runs carried over or reset |
| [`WorkflowRunWaits.cfg`](WorkflowRunWaits.cfg) | CI, likewise (a few seconds) | A wait with a timeout, then an outbound step; a crash, a cancellation | The same, with a wait |
| [`WorkflowRunWaitReplan.cfg`](WorkflowRunWaitReplan.cfg) | CI, likewise (a few seconds) | The wait, replanned once | The same, with a wait that a replan resets |
| [`WorkflowRunSettle.cfg`](WorkflowRunSettle.cfg) | CI, likewise (about 10 seconds) | The work and outbound steps; a crash | I5: every run ends |
| [`WorkflowRunSettleWaits.cfg`](WorkflowRunSettleWaits.cfg) | CI, likewise (a few seconds) | The wait and the outbound step; a crash | I5: every run ends |
| [`WorkflowRunSettleBranches.cfg`](WorkflowRunSettleBranches.cfg) | CI, likewise (about 30 seconds) | The fork; a crash | I5: every run ends |

I5's second property is a liveness property, so it has configurations of its own: it holds only under the fairness `Fair` states, that what the system does on its own (claiming, beginning, sending, resuming, a deadline passing, the clock) is done. What the world does (a crash, a cancellation, an answer, a replan) is never assumed to happen.

Each configuration sets what the bounds mean in its constants: `MaxCrashes`, `MaxStalls` (leases that lapse under a live holder), `MaxCancels`, `CanReplan`, `CanPrePlan`, `MaxAttempts`, `Cap` (the budget), and the clock's `MaxTime`. The shapes of run are `PipeSeq`, `ForkSeq` and `WaitSeq` in the spec, which a configuration selects with `Order <- ...`.

## The properties

Each is one of the six properties RFC-0012 and [#967](https://github.com/alexnodeland/lattice/issues/967) say the spec checks, numbered I1 to I6 in their order, and checked by the configurations above. The spec's header table ties each to its number, and `scripts/check_spec.py` fails if that table, these names, the configurations, the tasks and the README disagree.

| Property | RFC-0012 | Test | Kind | At the bounds |
|---|---|---|---|---|
| `I1_EffectOnceByKey` | I1: no step's effect happens twice beyond at-least-once with idempotency keys | none yet | invariant | Holds, with a crash, a lease that lapses under a live holder (a stale attempt still sends), a retry and a replan, since the key is the step and its definition, and not the epoch |
| `I2_OutboundIsApproved` | I2: no outbound action runs without a valid approval or pre-approval | none yet | invariant | Holds, with an approval that lapses or is invalidated between an attempt's start and its send, since the call is checked again when it is sent |
| `I3_CancelledStartsNothing` | I3: a cancelled run starts no new steps | none yet | action property | Holds, since a step starts only under the fence, which a cancel breaks; a write already in flight may still reach the outside |
| `I4_ReplanKeepsDoneSteps` | I4: replanning never re-runs an unchanged completed step | none yet | invariant | Holds, with a crash and a stale attempt beside the replan, and with sub-runs |
| `I5_WaitIsNamed` | I5: every run waits on something named | none yet | invariant | Holds: a run parks only on a signal, an approval, a budget ask or its sub-runs, and each exists |
| `I5_RunsSettle` | I5: every run terminates | none yet | liveness | Holds once the world stops crashing, cancelling and replanning, under `Fair` |
| `I6_BudgetIsAsked` | I6: budgets are never exceeded without an ask | none yet | invariant | Holds: only a granted extension raises a run's budget |

The test column says "none yet": the code that would be held to these properties does not exist. When the executor lands, its conformance traces, generated from this spec, will be replayed against it (the part of #967 that comes after the executor), and each property gets the test that holds the code to it. The `-` in the spec's header table is replaced by that test's name, and `check_spec.py` then holds the name.

What each says exactly:

- **I1.** The outside system is modelled as one that has seen a key or not. An attempt that sends again, after a retry, a resume under a new epoch, or a stale attempt, sends the same key, so the effect is applied once. The key is the step and the definition it ran under, which a replan changes only when the step changes.
- **I2.** Recorded when an outbound effect is sent: it must be covered by the step's own approval (granted, open, bound to this definition) or by a plan's approval that covers this definition and has not lapsed. The enforcer checks again at the call (RFC-0011), which is what makes an approval that lapsed after the step began count.
- **I3.** A step moves from `pending` to `running` or `waiting` only while its run is not cancelled. Cancelling takes a run, and its sub-runs, to `cancelled` in one write.
- **I4.** A step that completed under a definition never begins under that definition again. A replan keeps a done step if the digest of its definition (itself and the steps before it) is the same.
- **I5.** `I5_WaitIsNamed` holds in every state: a waiting run records what it waits on, and that thing exists, and a run that does not wait names nothing. `I5_RunsSettle` says that, given fair execution, every run ends as `done`, `dead` or `cancelled`, or was never spawned because its parent ended first. So no run waits on something that cannot come: an approval lapses, a wait times out, a budget ask lapses, and the backstop resumes the run.
- **I6.** A run's spending never exceeds its cap plus the extensions granted to it.

## How we know the checks can fail

A property that cannot fail checks nothing. Each change below is one value of the spec's `Broken` constant, and a configuration in [`breaks/`](breaks) that checks the property it breaks. `scripts/tlc-fails` runs them in CI, beside the configurations above, and fails unless TLC finds that property violated.

| Change to the spec | Configuration | TLC |
|---|---|---|
| The idempotency key includes the epoch, so an attempt under a new epoch sends under a new key | [`BreakKey.cfg`](breaks/BreakKey.cfg) | `I1_EffectOnceByKey` violated |
| An outbound call is not checked again when it is sent, only when the attempt began | [`BreakRecheck.cfg`](breaks/BreakRecheck.cfg) | `I2_OutboundIsApproved` violated |
| A step starts under the epoch alone, which a cancel does not change | [`BreakFence.cfg`](breaks/BreakFence.cfg) | `I3_CancelledStartsNothing` violated |
| A replan starts every step again, done or not | [`BreakReplan.cfg`](breaks/BreakReplan.cfg) | `I4_ReplanKeepsDoneSteps` violated |
| A run parks on an approval nobody asked | [`BreakNamed.cfg`](breaks/BreakNamed.cfg) | `I5_WaitIsNamed` violated |
| A wait step ignores its timeout, so only its event ends it | [`BreakTimeout.cfg`](breaks/BreakTimeout.cfg) | `I5_RunsSettle` violated (with the deadlock check off, so a run that waits for ever is a behaviour) |
| A retry spends without checking the budget, with a budget of 1 | [`BreakBudget.cfg`](breaks/BreakBudget.cfg) | `I6_BudgetIsAsked` violated |

And the behaviours the properties are checked over are reached. Each witness in the spec claims something never happens, and TLC finds it does, in a configuration in [`witnesses/`](witnesses). `scripts/tlc-fails` runs them at Nightly (the `spec-deep` task):

| Witness | What happens |
|---|---|
| `NeverRetried` | A step has a second attempt |
| `NeverDeadLettered` | A run is dead-lettered |
| `NeverCompleted` | The root run is done |
| `NeverCancelled` | A run is cancelled |
| `NeverStale` | An executor holds a run at an epoch that is no longer the run's |
| `NeverExtended` | A budget extension is granted |
| `NeverExpired` | An approval lapses |
| `NeverInvalidated` | A replan invalidates an approval |
| `NeverCarriedOver` | A replan leaves a step done |
| `NeverBeganOnPlan` | An outbound step begins under a plan's approval alone |
| `NeverSignalled` | A wait's event arrives |
| `NeverTimedOut` | A wait ends by its timeout |
| `NeverJoined` | A fork's sub-runs are all done, and so is the fork |

## The actions, and the code they model

Where the code is not written yet, the right column says what it will be, from the RFC, and names nothing; the functions named are those that exist and that the executor will use.

| Action | Code |
|---|---|
| `Claim` | The executor's claim of a run: `acquire_lease` and `start`, which adds one to the run's epoch; a step the dead attempt left running starts over |
| `Park` | A run that waits releases its lease (W5): `release_lease`, and the run is waiting |
| `BeginWork` | The multi-step executor starts a step's attempt: an agent_task or a capability call, with its idempotency key and its budget checked |
| `AskBudget` | The executor asks for a budget extension, reflexr.extend_budget (W10), and parks |
| `AskApproval`, `RefuseApproval` | A capability that needs approval raises CallDeferred, and the run parks on the approval; one denied or lapsed fails the run |
| `Exhaust` | A step's attempts are spent: `fail`, with the step's retry policy, `RetryPolicy` |
| `BeginWait` | A wait step: the run parks, with a deadline, until the event or the timeout |
| `BeginFork` | A parallel or map step: a sub-run for each branch, with a parent cause (Q2) |
| `SendEffect`, `RefuseCall` | The step's call through the enforcer with its idempotency key; the enforcer checks the approval and the pre-approval (Coverage) when it is called |
| `Finish` | The step's checkpoint, fenced: `checkpoint_run`, and `is_running` |
| `FailAttempt` | `fail`: a retry under the policy, or the run is dead-lettered |
| `Drop` | An attempt whose write is refused by the fence, as `is_running` says, lets go |
| `Crash`, `Restart` | An executor that dies, and starts again with nothing in memory |
| `Lapse`, `Stall` | A lease that lapses: `acquire_lease`'s time-to-live, whether or not its holder lives |
| `AnswerApproval`, `ExpireApproval` | An approval answered, or at its deadline (RFC-0011) |
| `ApprovePlan` | A plan's approval, which pre-approves each listed action (W6) |
| `AnswerBudget`, `ExpireBudget` | The extension granted or denied, or at its deadline |
| `Signal` | The event a wait step waits for arrives |
| `Resolve`, `Wake` | resume_run and its backstop (W5): the run's wait is over, and the run continues, or fails |
| `CancelRun` | `cancel_run`, and its sub-runs |
| `Replan` | A new workflow version for a run: steps whose digest is unchanged stay done (#969) |
| `Tick`, `Ended` | The clock, and a run's end |

## What the spec assumes, and leaves out

- **Sub-runs are runs.** A branch is a run of its own with a parent, under the same lease, epoch, retry and cancel rules; the parent parks, holding no lease, until its branches end. One fork nests no deeper than two levels.
- **An effect has one outcome.** The outside system applies a key once, whatever else happens: the spec does not say what an effect is, or that the capability deduplicates by the key it is given (RFC-0012: "beyond what the key deduplicates"), only that the run gives every attempt of a step the same key.
- **A write is one transaction.** Claiming, a checkpoint, a park, a resume, a cancellation (of a run and every sub-run) and a replan are each one write, as the epoch's fence is one transaction ([ADR-0066](../adr/0066-an-epoch-fences-each-attempt.md)). The effect, the call to the outside, is not fenced: an attempt whose lease lapsed may still send, once, under the key.
- **A digest covers a step and the steps before it,** so a change to a step changes each step after it: the data a step reads is the output of those before it. A step that is done and unchanged is exactly a prefix of the steps, which `DonePrefix` checks.
- **A replan is once, of the root,** and does not add or remove steps, or change a sub-run's steps apart from its fork's. The first plan's approval covers the first version; the replan's plan approval covers the second.
- **An approval is answered by a person,** at any time before its deadline, and the answer is not the model's concern; the spec says only what the run does with each.
- **The clock is a counter** that ticks up to `MaxTime + 1`. A deadline is `MaxTime` at the latest, so everything pending lapses before the clock ends.
- **The retry's backoff is zero:** a failed attempt may be retried at once. A backoff only delays, and the spec has no use of the delay.
- **Left out:** an operator's retry or skip of a dead run (a dead run is final); a step's `when`, `branch` and `loop` (which choose among steps the model has); code steps; the `emit` step; a run's timeout, as a wait's is modelled and the whole run's would be a second clock; and the cancellation of one sub-run's descendants one at a time.

## When the protocol changes

A change to the executor's claim, checkpoint, retry, wait, approval, cancellation, replan or budget changes the spec in the same pull request, and the pull request template asks. When the executor lands, its conformance traces (language-neutral, generated from this spec) are replayed against it, and each property's `-` in the header table becomes the name of the test that holds the code to it.
