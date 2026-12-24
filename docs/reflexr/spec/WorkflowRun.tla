---------------------------- MODULE WorkflowRun ----------------------------
\* reflexr's workflow runs (RFC-0012), as the executor will run them: a run is a sequence of steps
\* that executors claim under a lease and an epoch, checkpoint after every step, retry, park on a
\* wait, an approval or a budget ask, split into sub-runs (`parallel` and `map`, one sub-run for
\* each branch), cancel and replan, and that crash or lose their lease at any step. The executor
\* does not exist yet: this is the spec it is built to, so README.md maps each action to what it
\* will be, and to the code that exists (ADR-0066's epoch) today.
\*
\* Each property is one of the six that issue 967 lists, named I1 to I6 in its order; RFC-0012
\* states the rules they check, and numbers none of them. scripts/check_spec.py fails when this table, the .cfg files and the
\* README disagree. A test column of "-" means no test of the code holds it yet; the executor's
\* conformance traces (#967's later part) will fill it.
\*
\* Property                  | RFC-0012 | Test
\* I1_EffectOnceByKey        | I1       | -
\* I2_OutboundIsApproved     | I2       | -
\* I3_CancelledStartsNothing | I3       | -
\* I4_ReplanKeepsDoneSteps   | I4       | -
\* I5_WaitIsNamed            | I5       | -
\* I5_RunsSettle             | I5       | -
\* I6_BudgetIsAsked          | I6       | -
\*
\* Not modelled: the withdrawal of a cancelled run's pending approvals (RFC-0012: cancelling
\* "withdraws its pending approvals"; here a cancel leaves them, so a stale attempt may still send
\* under a granted one), an operator's retry or skip of a run (a dead run is final here), a step's `when`,
\* `branch` and `loop`, code steps, and what a step's effect is. Also left out: a sub-run nested
\* more than two deep, a replan that adds or removes steps, a replan of a sub-run alone, the
\* cancellation of one sub-run's descendants one at a time (it is one write here), and the
\* backoff between a failed attempt and its retry (the retry is immediately possible).
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS
    Workers,      \* the executors: model values
    Order,          \* each run's steps in order; the runs are its domain, and "r0" is the root
    Kind,         \* each step's kind: "work", "outbound", "wait" or "fork"
    Kids,         \* each fork step's sub-runs, one for each branch; {} for any other step
    Changed,      \* the root's steps whose definition version 2 changes (steps after one change too)
    Cost,         \* what an attempt of a work or outbound step spends
    Cap,          \* each run's budget, before any extension
    Ext,          \* what a granted budget extension adds
    MaxAttempts,  \* a step's attempts before its run is dead-lettered
    MaxCrashes,   \* executor crashes, at most
    MaxStalls,    \* leases that lapse under a live holder, at most
    MaxCancels,   \* cancellations, at most
    CanReplan,    \* whether the root may be replanned, once
    CanPrePlan,   \* whether a plan's approval pre-approves its outbound steps
    Timeout,      \* a wait step's timeout, in ticks
    Deadline,     \* how long an approval, or a budget ask, stays open, in ticks
    Window,       \* how long a plan's pre-approval lasts, in ticks
    MaxTime,      \* the clock's last tick that a deadline can fall on
    Broken        \* "none", or the one change to the spec that a property must catch (README)

Root == "r0"
Runs == DOMAIN Order
StepsOf(r) == {Order[r][i] : i \in 1..Len(Order[r])}
Steps == UNION {StepsOf(r) : r \in Runs}
RunOf(s) == CHOOSE r \in Runs : s \in StepsOf(r)
Sub(r) == UNION {Kids[s] : s \in StepsOf(r)}
Desc(r) == {r} \cup Sub(r) \cup UNION {Sub(c) : c \in Sub(r)}
Top(s) == IF RunOf(s) = Root THEN s ELSE CHOOSE f \in Steps : RunOf(s) \in Kids[f]
Idx(s) == CHOOSE i \in 1..Len(Order[Root]) : Order[Root][i] = s
Horizon == MaxTime + 1

ASSUME /\ Root \in Runs /\ Workers # {}
       /\ \A s \in Steps : Kind[s] \in {"work", "outbound", "wait", "fork"}
       /\ \A s \in Steps : (Kind[s] = "fork") <=> (Kids[s] # {})
       /\ \A r \in Runs \ {Root} : \E f \in Steps : r \in Kids[f] /\ RunOf(f) = Root
       /\ Changed \subseteq StepsOf(Root)
       /\ Cost \in Nat \ {0} /\ Ext \in Nat \ {0} /\ Cap \in Nat
       /\ MaxAttempts \in Nat \ {0} /\ Timeout \in Nat /\ Deadline \in Nat /\ Window \in Nat
       /\ Broken \in {"none", "key", "recheck", "fence", "replan", "budget", "named",
                     "timeout"}

\* A step's definition at a plan version: a changed step, and each step after it, differs in 2.
Dig(v, s) == IF v = 2 /\ \E i \in 1..Idx(Top(s)) : Order[Root][i] \in Changed THEN 2 ELSE 1

VARIABLES
    \* What is durable: the runs, their steps and their asks.
    rst,        \* each run's status: "none" (not spawned), "pending", "running", "waiting",
                \* "done", "dead" (dead-lettered) or "cancelled"
    epoch,      \* each run's epoch: attempts started, which fences a stale attempt (ADR-0066)
    lease,      \* each run's lease: its holder, or "none"
    waitOn,     \* what a waiting run waits on: <<"signal", s>>, <<"approval", s>>, <<"budget">>,
                \* <<"children">>; "none" when it does not wait
    st,         \* each step's status: "pending", "running", "waiting", "done" or "failed"
    att,        \* each step's attempts in its retry budget
    doneDig,    \* the definition each done step finished under, 0 if not done
    ver,        \* the root's plan version, 1 or 2 (a replan)
    spent,      \* what each run's attempts have spent
    grants,     \* how many budget extensions each run was granted
    bud,        \* each run's open budget ask: its status and when it lapses
    ap,         \* each outbound step's own approval: its status, the definition it is bound to,
                \* and when it lapses; "none", "asked", "granted", "denied", "expired", "invalidated"
    pre,        \* the plan's approval: the version it covers, each step's definition it covers
                \* (0 for none), and when it lapses
    wdl,        \* each wait step's deadline
    sig,        \* whether each wait step's event arrived
    now,        \* the clock
    \* What each executor holds in memory, which a crash loses.
    wrun,       \* the run it holds, or "none"
    wep,        \* the epoch it claimed it at
    wph,        \* "none", "idle" (holds a run), "exec" (an attempt began) or "sent" (its effect was sent)
    wstep,      \* the step of its attempt
    wdig,       \* the definition the attempt began under
    dead,       \* whether it crashed and has not started again
    \* What happened, for the properties.
    applied,    \* for each effect (step, definition), how many times it took effect
    seen,       \* the idempotency keys the outside system has seen
    unauth,     \* the effects an outbound step sent without a valid approval
    bad,        \* the steps begun again under a definition they had completed
    completed,  \* each (step, definition) that completed
    crashes, stalls, cancels, replanned

vars == <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig,
          now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed, crashes,
          stalls, cancels, replanned>>

Terminal(r) == rst[r] \in {"done", "dead", "cancelled"}
Done(r) == Cardinality({s \in StepsOf(r) : st[s] = "done"})
Cur(r) == Order[r][Done(r) + 1]
LastStep(r, s) == s = Order[r][Len(Order[r])]
Budget(r) == Cap + Ext * grants[r]
Min(a, b) == IF a < b THEN a ELSE b
Quiet == UNCHANGED <<crashes, stalls, cancels, replanned>>

\* An approval of s for definition d that is granted and open, or a plan's that covers it.
Valid(s, d) == \/ ap[s].st = "granted" /\ ap[s].dig = d /\ now <= ap[s].end
               \/ pre.dig[s] = d /\ now <= pre.end
\* The step's own approval is for this definition, and is not stale.
Current(s, d) == ap[s].dig = d /\ ap[s].st \in {"asked", "granted", "denied", "expired"}
BudgetOk(r, s) == \/ spent[r] + Cost <= Budget(r)
                  \/ Broken = "budget" /\ att[s] > 0     \* BROKEN: a retry spends unasked

\* The executor holds its run at its epoch, and the run is still running (ADR-0066's fence).
Fenced(w) == /\ wrun[w] # "none" /\ epoch[wrun[w]] = wep[w] /\ rst[wrun[w]] = "running"
\* What a new step's start checks. BROKEN "fence": the epoch alone, which a cancel does not change.
StartFenced(w) == IF Broken = "fence"
                  THEN wrun[w] # "none" /\ epoch[wrun[w]] = wep[w] /\ rst[wrun[w]] # "dead"
                  ELSE Fenced(w)

\* The steps done are a prefix of the run's steps, so Cur names the next step.
DonePrefix == \A r \in Runs : \A i \in 1..Len(Order[r]) :
    st[Order[r][i]] = "done" => \A j \in 1..i : st[Order[r][j]] = "done"

\* The types of the variables, and the steps done being a prefix of each run's (DonePrefix).
TypeOK ==
    /\ rst \in [Runs -> {"none", "pending", "running", "waiting", "done", "dead", "cancelled"}]
    /\ epoch \in [Runs -> Nat] /\ lease \in [Runs -> Workers \cup {"none"}]
    /\ st \in [Steps -> {"pending", "running", "waiting", "done", "failed"}]
    /\ att \in [Steps -> 0..MaxAttempts] /\ doneDig \in [Steps -> 0..2] /\ ver \in 1..2
    /\ spent \in [Runs -> Nat] /\ grants \in [Runs -> Nat]
    /\ now \in 0..Horizon /\ wph \in [Workers -> {"none", "idle", "exec", "sent"}]
    /\ \A s \in Steps : ap[s].st \in {"none", "asked", "granted", "denied", "expired", "invalidated"}
    /\ \A r \in Runs : bud[r].st \in {"none", "asked", "granted", "denied", "expired"}
    /\ DonePrefix

Init ==
    /\ rst = [r \in Runs |-> IF r = Root THEN "pending" ELSE "none"]
    /\ epoch = [r \in Runs |-> 0] /\ lease = [r \in Runs |-> "none"]
    /\ waitOn = [r \in Runs |-> "none"]
    /\ st = [s \in Steps |-> "pending"] /\ att = [s \in Steps |-> 0]
    /\ doneDig = [s \in Steps |-> 0] /\ ver = 1
    /\ spent = [r \in Runs |-> 0] /\ grants = [r \in Runs |-> 0]
    /\ bud = [r \in Runs |-> [st |-> "none", end |-> 0]]
    /\ ap = [s \in Steps |-> [st |-> "none", dig |-> 0, end |-> 0]]
    /\ pre = [ver |-> 0, dig |-> [s \in Steps |-> 0], end |-> 0]
    /\ wdl = [s \in Steps |-> 0] /\ sig = [s \in Steps |-> FALSE] /\ now = 0
    /\ wrun = [w \in Workers |-> "none"] /\ wep = [w \in Workers |-> 0]
    /\ wph = [w \in Workers |-> "none"] /\ wstep = [w \in Workers |-> "none"]
    /\ wdig = [w \in Workers |-> 0] /\ dead = [w \in Workers |-> FALSE]
    /\ applied = [l \in {} |-> 0] /\ seen = {} /\ unauth = {} /\ bad = {} /\ completed = {}
    /\ crashes = 0 /\ stalls = 0 /\ cancels = 0 /\ replanned = FALSE

\* ---- An executor claims a run, and an attempt begins ------------------------------------------

\* The lease, and the run's next epoch. A step a dead attempt left running starts over.
Claim(w, r) ==
    /\ ~dead[w] /\ wrun[w] = "none" /\ rst[r] = "pending" /\ lease[r] = "none"
    /\ rst' = [rst EXCEPT ![r] = "running"]
    /\ epoch' = [epoch EXCEPT ![r] = @ + 1]
    /\ lease' = [lease EXCEPT ![r] = w]
    /\ st' = [st EXCEPT ![Cur(r)] = IF @ = "running" THEN "pending" ELSE @]
    /\ wrun' = [wrun EXCEPT ![w] = r] /\ wep' = [wep EXCEPT ![w] = epoch[r] + 1]
    /\ wph' = [wph EXCEPT ![w] = "idle"] /\ wstep' = [wstep EXCEPT ![w] = "none"]
    /\ UNCHANGED <<waitOn, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now, wdig,
                   dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* The executor lets go of the run, which waits on something (RFC-0012 W5: no lease while it waits).
Park(w, r, on) ==
    /\ rst' = [rst EXCEPT ![r] = "waiting"] /\ waitOn' = [waitOn EXCEPT ![r] = on]
    /\ lease' = [lease EXCEPT ![r] = "none"]
    /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
    /\ wstep' = [wstep EXCEPT ![w] = "none"]

\* The next step is a work step, or an outbound one whose approval is valid, within the budget.
BeginWork(w) ==
    LET r == wrun[w] s == Cur(r) d == Dig(ver, s)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] \in {"work", "outbound"}
       /\ Kind[s] = "outbound" => Valid(s, d)
       /\ BudgetOk(r, s) /\ att[s] < MaxAttempts
       /\ st' = [st EXCEPT ![s] = "running"] /\ att' = [att EXCEPT ![s] = @ + 1]
       /\ spent' = [spent EXCEPT ![r] = @ + Cost]
       /\ wph' = [wph EXCEPT ![w] = "exec"] /\ wstep' = [wstep EXCEPT ![w] = s]
       /\ wdig' = [wdig EXCEPT ![w] = d]
       /\ bad' = IF <<s, d>> \in completed THEN bad \cup {s} ELSE bad
       /\ UNCHANGED <<rst, epoch, lease, waitOn, doneDig, ver, grants, bud, ap, pre, wdl, sig, now,
                      wrun, wep, dead, applied, seen, unauth, completed>>
       /\ Quiet

\* The attempt would overspend: the run asks, and waits on the answer (I6).
AskBudget(w) ==
    LET r == wrun[w] s == Cur(r)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] \in {"work", "outbound"}
       /\ ~BudgetOk(r, s) /\ bud[r].st = "none"
       /\ bud' = [bud EXCEPT ![r] = [st |-> "asked", end |-> Min(now + Deadline, MaxTime)]]
       /\ Park(w, r, <<"budget">>)
       /\ UNCHANGED <<epoch, st, att, doneDig, ver, spent, grants, ap, pre, wdl, sig, now, wep, wdig,
                      dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* An outbound step without a valid approval: ask for one, or keep waiting on the one asked.
AskApproval(w) ==
    LET r == wrun[w] s == Cur(r) d == Dig(ver, s)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] = "outbound"
       /\ BudgetOk(r, s) /\ ~Valid(s, d)
       /\ (~Current(s, d) \/ ap[s].st = "asked")
       /\ ap' = IF Broken = "named" THEN ap     \* BROKEN: the run parks, and nothing was asked
                 ELSE [ap EXCEPT ![s] = IF Current(s, d) THEN @
                                        ELSE [st |-> "asked", dig |-> d,
                                              end |-> Min(now + Deadline, MaxTime)]]
       /\ Park(w, r, <<"approval", s>>)
       /\ UNCHANGED <<epoch, st, att, doneDig, ver, spent, grants, bud, pre, wdl, sig, now, wep, wdig,
                      dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* The step's approval was denied, or lapsed: the run is dead-lettered.
RefuseApproval(w) ==
    LET r == wrun[w] s == Cur(r) d == Dig(ver, s)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] = "outbound"
       /\ BudgetOk(r, s) /\ ~Valid(s, d) /\ Current(s, d) /\ ap[s].st \in {"denied", "expired"}
       /\ st' = [st EXCEPT ![s] = "failed"] /\ rst' = [rst EXCEPT ![r] = "dead"]
       /\ lease' = [lease EXCEPT ![r] = "none"]
       /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ UNCHANGED <<epoch, waitOn, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                      wep, wdig, dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* A step's attempts are spent, by failures or by crashes: the run is dead-lettered.
Exhaust(w) ==
    LET r == wrun[w] s == Cur(r)
    IN /\ wph[w] = "idle" /\ Fenced(w) /\ st[s] = "pending" /\ Kind[s] \in {"work", "outbound"}
       /\ att[s] = MaxAttempts /\ BudgetOk(r, s)
       /\ st' = [st EXCEPT ![s] = "failed"] /\ rst' = [rst EXCEPT ![r] = "dead"]
       /\ lease' = [lease EXCEPT ![r] = "none"]
       /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ UNCHANGED <<epoch, waitOn, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                      wep, wdig, dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* A wait step: the run parks until the event arrives or the timeout passes.
BeginWait(w) ==
    LET r == wrun[w] s == Cur(r)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] = "wait"
       /\ st' = [st EXCEPT ![s] = "waiting"]
       /\ wdl' = [wdl EXCEPT ![s] = Min(now + Timeout, MaxTime)]
       /\ sig' = [sig EXCEPT ![s] = FALSE]
       /\ Park(w, r, <<"signal", s>>)
       /\ bad' = IF <<s, Dig(ver, s)>> \in completed THEN bad \cup {s} ELSE bad
       /\ UNCHANGED <<epoch, att, doneDig, ver, spent, grants, bud, ap, pre, now, wep, wdig, dead,
                      applied, seen, unauth, completed>>
       /\ Quiet

\* A fork step: each branch becomes a sub-run of its own, and the run parks until they end.
BeginFork(w) ==
    LET r == wrun[w] s == Cur(r)
    IN /\ wph[w] = "idle" /\ StartFenced(w) /\ st[s] = "pending" /\ Kind[s] = "fork"
       /\ st' = [st EXCEPT ![s] = "waiting"]
       /\ rst' = [k \in Runs |-> IF r = k THEN "waiting"
                                 ELSE IF k \in Kids[s] /\ rst[k] = "none" THEN "pending" ELSE rst[k]]
       /\ waitOn' = [waitOn EXCEPT ![r] = <<"children">>]
       /\ lease' = [lease EXCEPT ![r] = "none"]
       /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ bad' = IF <<s, Dig(ver, s)>> \in completed THEN bad \cup {s} ELSE bad
       /\ UNCHANGED <<epoch, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now, wep, wdig,
                      dead, applied, seen, unauth, completed>>
       /\ Quiet

\* ---- An attempt's effect, its checkpoint, and its failure ---------------------------------------

\* The effect reaches the outside system, which deduplicates by the idempotency key. No fence: an
\* attempt whose epoch is stale can still send. An outbound call is checked again, by the enforcer.
SendEffect(w) ==
    LET s == wstep[w] d == wdig[w] l == <<s, d>>
        wire == IF Broken = "key" THEN <<s, d, wep[w]>> ELSE l   \* BROKEN: a key for each attempt
    IN /\ wph[w] = "exec"
       /\ (Kind[s] = "outbound" => (Valid(s, d) \/ Broken = "recheck"))   \* BROKEN: not checked again
       /\ applied' = IF wire \in seen THEN applied
                     ELSE IF l \in DOMAIN applied THEN [applied EXCEPT ![l] = @ + 1]
                     ELSE applied @@ (l :> 1)
       /\ seen' = seen \cup {wire}
       /\ unauth' = IF Kind[s] = "outbound" /\ ~Valid(s, d) THEN unauth \cup {l} ELSE unauth
       /\ wph' = [wph EXCEPT ![w] = "sent"]
       /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre,
                      wdl, sig, now, wrun, wep, wstep, wdig, dead, bad, completed>>
       /\ Quiet

\* The outbound call is refused: the approval lapsed or was invalidated since the attempt began.
RefuseCall(w) ==
    LET s == wstep[w] r == wrun[w]
    IN /\ wph[w] = "exec" /\ Kind[s] = "outbound" /\ ~Valid(s, wdig[w]) /\ Fenced(w)
       /\ st' = [st EXCEPT ![s] = "failed"] /\ rst' = [rst EXCEPT ![r] = "dead"]
       /\ lease' = [lease EXCEPT ![r] = "none"]
       /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ UNCHANGED <<epoch, waitOn, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                      wep, wdig, dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* The step's checkpoint, fenced by the epoch: the step is done, and so is the run if it was last.
Finish(w) ==
    LET r == wrun[w] s == wstep[w] d == wdig[w]
    IN /\ wph[w] = "sent" /\ Fenced(w)
       /\ st' = [st EXCEPT ![s] = "done"] /\ doneDig' = [doneDig EXCEPT ![s] = d]
       /\ completed' = completed \cup {<<s, d>>}
       /\ IF LastStep(r, s)
          THEN /\ rst' = [rst EXCEPT ![r] = "done"] /\ lease' = [lease EXCEPT ![r] = "none"]
               /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
          ELSE /\ UNCHANGED <<rst, lease, wrun>> /\ wph' = [wph EXCEPT ![w] = "idle"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ UNCHANGED <<epoch, waitOn, att, ver, spent, grants, bud, ap, pre, wdl, sig, now, wep, wdig,
                      dead, applied, seen, unauth, bad>>
       /\ Quiet

\* An attempt fails, before or after its effect: a retry, or the run is dead-lettered.
FailAttempt(w) ==
    LET r == wrun[w] s == wstep[w]
    IN /\ wph[w] \in {"exec", "sent"} /\ Fenced(w)
       /\ IF att[s] < MaxAttempts
          THEN /\ st' = [st EXCEPT ![s] = "pending"] /\ wph' = [wph EXCEPT ![w] = "idle"]
               /\ UNCHANGED <<rst, lease, wrun>>
          ELSE /\ st' = [st EXCEPT ![s] = "failed"] /\ rst' = [rst EXCEPT ![r] = "dead"]
               /\ lease' = [lease EXCEPT ![r] = "none"]
               /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
       /\ wstep' = [wstep EXCEPT ![w] = "none"]
       /\ UNCHANGED <<epoch, waitOn, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                      wep, wdig, dead, applied, seen, unauth, bad, completed>>
       /\ Quiet

\* A write is refused, because the run moved on: the executor finds its epoch stale and lets go.
Drop(w) ==
    /\ wrun[w] # "none" /\ ~Fenced(w)
    /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
    /\ wstep' = [wstep EXCEPT ![w] = "none"]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl,
                   sig, now, wep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* ---- Crashes and lapsed leases ------------------------------------------------------------------

Crash(w) ==
    /\ ~dead[w] /\ crashes < MaxCrashes
    /\ dead' = [dead EXCEPT ![w] = TRUE] /\ crashes' = crashes + 1
    /\ wrun' = [wrun EXCEPT ![w] = "none"] /\ wph' = [wph EXCEPT ![w] = "none"]
    /\ wstep' = [wstep EXCEPT ![w] = "none"]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl,
                   sig, now, wep, wdig, applied, seen, unauth, bad, completed, stalls, cancels,
                   replanned>>

Restart(w) ==
    /\ dead[w] /\ dead' = [dead EXCEPT ![w] = FALSE]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl,
                   sig, now, wrun, wep, wph, wstep, wdig, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* A lease whose holder forgot it lapses, and the run is claimed again, under a new epoch.
Lapse(r) ==
    /\ lease[r] # "none" /\ wrun[lease[r]] # r
    /\ lease' = [lease EXCEPT ![r] = "none"]
    /\ rst' = [rst EXCEPT ![r] = IF @ = "running" THEN "pending" ELSE @]
    /\ UNCHANGED <<epoch, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                   wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* A lease lapses under a live holder, which carries on until a write finds its epoch stale.
Stall(r) ==
    /\ lease[r] # "none" /\ stalls < MaxStalls /\ wrun[lease[r]] = r
    /\ lease' = [lease EXCEPT ![r] = "none"]
    /\ rst' = [rst EXCEPT ![r] = IF @ = "running" THEN "pending" ELSE @]
    /\ stalls' = stalls + 1
    /\ UNCHANGED <<epoch, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now,
                   wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed, crashes,
                   cancels, replanned>>

\* ---- Approvals, budget asks and wait events -----------------------------------------------------

AnswerApproval(s, answer) ==
    /\ ap[s].st = "asked" /\ now <= ap[s].end
    /\ ap' = [ap EXCEPT ![s].st = answer]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, pre, wdl, sig,
                   now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* An approval, granted or not, lapses at its deadline.
ExpireApproval(s) ==
    /\ ap[s].st \in {"asked", "granted"} /\ now > ap[s].end
    /\ ap' = [ap EXCEPT ![s].st = "expired"]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, pre, wdl, sig,
                   now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* A plan's approval pre-approves each of its outbound steps, as the version defines them.
ApprovePlan ==
    /\ CanPrePlan /\ pre.ver < ver
    /\ pre' = [ver |-> ver, end |-> Min(now + Window, MaxTime),
               dig |-> [s \in Steps |-> IF Kind[s] = "outbound" THEN Dig(ver, s) ELSE 0]]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, wdl, sig,
                   now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

AnswerBudget(r, answer) ==
    /\ bud[r].st = "asked" /\ now <= bud[r].end
    /\ IF answer = "granted"
       THEN /\ grants' = [grants EXCEPT ![r] = @ + 1]
            /\ bud' = [bud EXCEPT ![r].st = "granted"]
       ELSE /\ bud' = [bud EXCEPT ![r].st = "denied"] /\ UNCHANGED grants
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, ap, pre, wdl, sig, now,
                   wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

ExpireBudget(r) ==
    /\ bud[r].st = "asked" /\ now > bud[r].end
    /\ bud' = [bud EXCEPT ![r].st = "expired"]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, ap, pre, wdl, sig,
                   now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

Signal(s) ==
    /\ Kind[s] = "wait" /\ st[s] = "waiting" /\ ~sig[s]
    /\ sig' = [sig EXCEPT ![s] = TRUE]
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl,
                   now, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* ---- A waiting run resumes (resume_run, and its backstop) ---------------------------------------

\* The step a run waited on is done, and the run goes on, or is done if the step was its last.
Resolve(r, s, d) ==
    /\ st' = [st EXCEPT ![s] = "done"] /\ doneDig' = [doneDig EXCEPT ![s] = d]
    /\ completed' = completed \cup {<<s, d>>}
    /\ rst' = [rst EXCEPT ![r] = IF LastStep(r, s) THEN "done" ELSE "pending"]
    /\ waitOn' = [waitOn EXCEPT ![r] = "none"]

Wake(r) ==
    /\ rst[r] = "waiting"
    /\ LET on == waitOn[r] IN
       \/ /\ on[1] = "signal" /\ (sig[on[2]] \/ (now >= wdl[on[2]] /\ Broken # "timeout"))
          /\ Resolve(r, on[2], Dig(ver, on[2])) /\ UNCHANGED <<lease, bud>>
       \/ /\ on[1] = "approval" /\ ap[on[2]].st # "asked"
          /\ rst' = [rst EXCEPT ![r] = "pending"] /\ waitOn' = [waitOn EXCEPT ![r] = "none"]
          /\ UNCHANGED <<st, doneDig, completed, lease, bud>>
       \/ /\ on[1] = "budget" /\ bud[r].st # "asked"
          /\ rst' = [rst EXCEPT ![r] = IF bud[r].st = "granted" THEN "pending" ELSE "dead"]
          /\ waitOn' = [waitOn EXCEPT ![r] = "none"]
          /\ bud' = [bud EXCEPT ![r] = [st |-> "none", end |-> 0]]
          /\ UNCHANGED <<st, doneDig, completed, lease>>
       \/ /\ on[1] = "children"
          /\ LET f == Cur(r) IN
             /\ \A k \in Kids[f] : Terminal(k)
             /\ IF \A k \in Kids[f] : rst[k] = "done"
                THEN Resolve(r, f, Dig(ver, f)) /\ UNCHANGED <<lease, bud>>
                ELSE \* a branch failed: the run is dead-lettered, and the other branches cancelled
                     /\ rst' = [k \in Runs |-> IF k = r THEN "dead"
                                               ELSE IF k \in Kids[f] /\ ~Terminal(k) THEN "cancelled"
                                               ELSE rst[k]]
                     /\ waitOn' = [k \in Runs |-> IF k = r \/ k \in Kids[f] THEN "none" ELSE waitOn[k]]
                     /\ lease' = [k \in Runs |-> IF k \in Kids[f] THEN "none" ELSE lease[k]]
                     /\ UNCHANGED <<st, doneDig, completed, bud>>
    /\ UNCHANGED <<epoch, att, ver, spent, grants, ap, pre, wdl, sig, now, wrun, wep, wph, wstep,
                   wdig, dead, applied, seen, unauth, bad>>
    /\ Quiet

\* ---- Cancellation, replanning and the clock -----------------------------------------------------

\* A cancelled run, and its sub-runs, stop at once. A write in flight may still reach the outside.
CancelRun(r) ==
    /\ cancels < MaxCancels /\ rst[r] \notin {"none", "done", "dead", "cancelled"}
    /\ rst' = [k \in Runs |-> IF k \in Desc(r) /\ rst[k] \notin {"none", "done", "dead", "cancelled"}
                              THEN "cancelled" ELSE rst[k]]
    /\ lease' = [k \in Runs |-> IF k \in Desc(r) THEN "none" ELSE lease[k]]
    /\ waitOn' = [k \in Runs |-> IF k \in Desc(r) THEN "none" ELSE waitOn[k]]
    /\ cancels' = cancels + 1
    /\ UNCHANGED <<epoch, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl, sig, now, wrun, wep,
                   wph, wstep, wdig, dead, applied, seen, unauth, bad, completed, crashes, stalls,
                   replanned>>

\* The root's new version: a done step whose definition is unchanged stays done, a changed step
\* starts again under its new definition, and what a changed step had asked is invalidated.
\* BROKEN "replan": every step starts again.
Replan ==
    LET changed == {s \in Steps : (Broken = "replan" /\ RunOf(s) = Root) \/ Dig(2, s) # Dig(1, s)}
        reset == {k \in Runs \ {Root} : rst[k] # "none" /\ \E f \in changed : k \in Kids[f]}
        waited == IF rst[Root] = "waiting" /\ waitOn[Root][1] # "budget"
                  THEN (IF waitOn[Root] = <<"children">> THEN Cur(Root) ELSE waitOn[Root][2])
                  ELSE "none"
        pends == rst[Root] = "running" \/ waited \in changed
    IN /\ CanReplan /\ ~replanned /\ ver = 1 /\ rst[Root] \notin {"none", "done", "dead", "cancelled"}
       /\ ver' = 2 /\ replanned' = TRUE
       /\ st' = [s \in Steps |-> IF s \in changed \/ RunOf(s) \in reset THEN "pending" ELSE st[s]]
       /\ att' = [s \in Steps |-> IF s \in changed \/ RunOf(s) \in reset THEN 0 ELSE att[s]]
       /\ ap' = [s \in Steps |-> IF ap[s].dig # Dig(2, s) /\ ap[s].st \in {"asked", "granted"}
                                 THEN [ap[s] EXCEPT !.st = "invalidated"] ELSE ap[s]]
       /\ rst' = [r \in Runs |-> IF r \in reset THEN "none"
                                 ELSE IF r = Root /\ pends THEN "pending" ELSE rst[r]]
       /\ waitOn' = [r \in Runs |-> IF r \in reset \/ (r = Root /\ pends) THEN "none" ELSE waitOn[r]]
       /\ lease' = [r \in Runs |-> IF r \in reset \/ r = Root THEN "none" ELSE lease[r]]
       /\ epoch' = [r \in Runs |-> IF r \in reset \/ r = Root THEN epoch[r] + 1 ELSE epoch[r]]
       /\ UNCHANGED <<doneDig, spent, grants, bud, pre, wdl, sig, now, wrun, wep, wph, wstep, wdig,
                      dead, applied, seen, unauth, bad, completed, crashes, stalls, cancels>>

Tick ==
    /\ now < Horizon /\ now' = now + 1
    /\ UNCHANGED <<rst, epoch, lease, waitOn, st, att, doneDig, ver, spent, grants, bud, ap, pre, wdl,
                   sig, wrun, wep, wph, wstep, wdig, dead, applied, seen, unauth, bad, completed>>
    /\ Quiet

\* ---- The specification ----------------------------------------------------------------------

\* Every run has ended and the clock is out: the behaviour stops, so any other stop is a deadlock.
Ended == /\ now = Horizon /\ (\A r \in Runs : Terminal(r) \/ rst[r] = "none") /\ UNCHANGED vars

WorkerStep(w) ==
    \/ BeginWork(w) \/ AskBudget(w) \/ AskApproval(w) \/ RefuseApproval(w) \/ BeginWait(w)
    \/ BeginFork(w) \/ Exhaust(w) \/ SendEffect(w) \/ RefuseCall(w) \/ Finish(w) \/ FailAttempt(w) \/ Drop(w)
    \/ Crash(w) \/ Restart(w) \/ \E r \in Runs : Claim(w, r)

Next ==
    \/ \E w \in Workers : WorkerStep(w)
    \/ \E r \in Runs : Lapse(r) \/ Stall(r) \/ Wake(r) \/ CancelRun(r) \/ ExpireBudget(r)
                       \/ AnswerBudget(r, "granted") \/ AnswerBudget(r, "denied")
    \/ \E s \in Steps : AnswerApproval(s, "granted") \/ AnswerApproval(s, "denied")
                        \/ ExpireApproval(s) \/ Signal(s)
    \/ ApprovePlan \/ Replan \/ Tick \/ Ended

\* What the system does on its own is fair; what the world does (crashes, answers, cancels) is not.
WorkerFair(w) ==
    /\ WF_vars(BeginWork(w)) /\ WF_vars(AskBudget(w)) /\ WF_vars(AskApproval(w))
    /\ WF_vars(RefuseApproval(w)) /\ WF_vars(BeginWait(w)) /\ WF_vars(BeginFork(w)) /\ WF_vars(Exhaust(w))
    /\ WF_vars(SendEffect(w)) /\ WF_vars(RefuseCall(w)) /\ WF_vars(Finish(w)) /\ WF_vars(Drop(w))
    /\ WF_vars(Restart(w)) /\ \A r \in Runs : WF_vars(Claim(w, r))

Fair ==
    /\ \A w \in Workers : WorkerFair(w)
    /\ \A r \in Runs : WF_vars(Lapse(r)) /\ WF_vars(Wake(r)) /\ WF_vars(ExpireBudget(r))
    /\ \A s \in Steps : WF_vars(ExpireApproval(s))
    /\ WF_vars(Tick)

Spec == Init /\ [][Next]_vars /\ Fair

\* ---- The shapes of run a configuration checks --------------------------------------------------

\* A work step, then an outbound one.
PipeSeq == "r0" :> <<"a", "o">>
PipeKind == ("a" :> "work") @@ ("o" :> "outbound")
PipeKids == ("a" :> {}) @@ ("o" :> {})

\* A work step, then a fork: one sub-run that works, one that sends.
ForkSeq == ("r0" :> <<"a", "f">>) @@ ("r1" :> <<"k1">>) @@ ("r2" :> <<"k2">>)
ForkKind == ("a" :> "work") @@ ("f" :> "fork") @@ ("k1" :> "work") @@ ("k2" :> "outbound")
ForkKids == ("a" :> {}) @@ ("f" :> {"r1", "r2"}) @@ ("k1" :> {}) @@ ("k2" :> {})

\* A wait with a timeout, then an outbound step.
WaitSeq == "r0" :> <<"w", "o">>
WaitKind == ("w" :> "wait") @@ ("o" :> "outbound")
WaitKids == ("w" :> {}) @@ ("o" :> {})

\* A fork of two sub-runs that work, then an outbound step: a replan that changes only the last
\* step keeps the fork, and its sub-runs, done.
JoinSeq == ("r0" :> <<"f", "o">>) @@ ("r1" :> <<"k1">>) @@ ("r2" :> <<"k2">>)
JoinKind == ("f" :> "fork") @@ ("o" :> "outbound") @@ ("k1" :> "work") @@ ("k2" :> "work")
JoinKids == ("f" :> {"r1", "r2"}) @@ ("o" :> {}) @@ ("k1" :> {}) @@ ("k2" :> {})

\* ---- The properties ------------------------------------------------------------------------

\* I1: an effect takes effect at most once, though an attempt may send it again: the outside
\* system deduplicates by the idempotency key, which a retry, a resume and a stale attempt share.
I1_EffectOnceByKey == \A l \in DOMAIN applied : applied[l] <= 1

\* I2: an outbound step's effect is sent only under an approval of its own, granted and open, or a
\* plan's pre-approval that covers it, as of the step's definition, when it is sent.
I2_OutboundIsApproved == unauth = {}

\* I3: a step leaves pending (to running, waiting or done) only while its run is not
\* cancelled. A run's park on an approval or a budget ask changes no step, so it is not checked
\* here; those parks are guarded by the fence (StartFenced).
I3_CancelledStartsNothing ==
    [][\A s \in Steps : st[s] = "pending" /\ st'[s] # "pending" /\ st'[s] # "failed"
                        => rst'[RunOf(s)] # "cancelled"]_vars

\* I4: a step that completed under a definition does not begin again under it, whatever replans.
I4_ReplanKeepsDoneSteps == bad = {}

\* I5: a waiting run names what it waits on, and that thing exists.
Names(r) ==
    \/ waitOn[r][1] = "signal" /\ st[waitOn[r][2]] = "waiting"
    \/ waitOn[r][1] = "approval" /\ ap[waitOn[r][2]].st # "none"
    \/ waitOn[r] = <<"budget">> /\ bud[r].st # "none"
    \/ waitOn[r] = <<"children">> /\ \A k \in Kids[Cur(r)] : rst[k] # "none"

I5_WaitIsNamed ==
    \A r \in Runs : IF rst[r] = "waiting" THEN Names(r) ELSE waitOn[r] = "none"

\* I5: and a run ends, once the world stops crashing, cancelling and replanning: every run is done,
\* dead-lettered or cancelled, or was never spawned because its parent ended first.
I5_RunsSettle ==
    <>(\A r \in Runs : Terminal(r) \/ rst[r] = "none")

\* I6: a run spends no more than its budget, and a granted extension is the only way past it.
I6_BudgetIsAsked == \A r \in Runs : spent[r] <= Budget(r)

\* ---- What the checks need to be true ------------------------------------------------------------

\* Witnesses: each claims something never happens, and TLC finds that it does (README).
NeverRetried == \A s \in Steps : att[s] < 2
NeverDeadLettered == \A r \in Runs : rst[r] # "dead"
NeverCancelled == \A r \in Runs : rst[r] # "cancelled"
NeverCarriedOver == \A s \in Steps : ~(replanned /\ st[s] = "done" /\ doneDig[s] = 1)
NeverExtended == \A r \in Runs : grants[r] = 0
NeverStale == \A w \in Workers : wrun[w] = "none" \/ epoch[wrun[w]] = wep[w]
NeverSignalled == \A s \in Steps : ~sig[s]
NeverTimedOut == \A s \in Steps : Kind[s] # "wait" \/ st[s] # "done" \/ sig[s]
NeverJoined == \A s \in Steps : Kind[s] # "fork" \/ st[s] # "done"
NeverExpired == \A s \in Steps : ap[s].st # "expired"
NeverInvalidated == \A s \in Steps : ap[s].st # "invalidated"
NeverBeganOnPlan == \A s \in Steps : Kind[s] # "outbound" \/ st[s] # "running" \/ ap[s].st # "none"
NeverCompleted == rst[Root] # "done"
NeverKeptBranches == \A r \in Runs \ {Root} : ~(replanned /\ rst[r] = "done")
=============================================================================
