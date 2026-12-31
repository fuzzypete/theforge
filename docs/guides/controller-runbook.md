# Controller Runbook — Operating TheForge

This is the operational cheat-sheet for a **controller session**: the operator's
right-hand for running and diagnosing sprints, cutting release candidates, and
filing issues from sprint failures. Read it before you run anything.

It complements — does not restate — two other docs:

- **`CONVENTIONS.md`** holds the *doctrine* (dogfood floor, forward-port model,
  what goes in repo vs. operator memory). Cross-links below point into it.
- **`docs/guides/cli-reference.md`** holds the *full* flag reference. This
  runbook only calls out the operationally load-bearing flags and the traps.

If a fact keeps getting re-learned across sessions, it belongs **here** (or in
`CONVENTIONS.md`), not in one AI's private memory.

---

## 1. Running a sprint

```bash
forge sprint --verbose --issues N,N,N --budget 50 --parallel 3
```

- `--resume` re-enters an existing run. **Always `--resume`** rather than
  deleting worktrees and re-running fresh (unless explicitly asked to start
  clean).
- **`--base-branch <branch>`** overrides `workspace.base_branch` for this run
  without editing `forge.yaml`. Set it to the branch fixes should land on. When
  dogfooding a release line (checkout on `release/vX.Y`), pass
  `--base-branch release/vX.Y` — otherwise fixes land on `main`, and worse (see
  §3).
- **Confirm with the operator per-invocation before launching.** Sprints spend
  money; "fix it" is not authorization to spend.

### PRESERVED — escalated worktree held for re-entry

A sprint can report a story as **PRESERVED** when launch triage finds an
existing escalated worktree from a prior generation and deliberately declines to
reschedule it in this run. On `forge status` the row stays `status=preserved`
with phase `—`; in the run log and launch-time stderr the story is reported as:

Issue-backed story:

```text
escalated worktree preserved for human review; resolve with `forge review --issue 2475`
```

File-backed story:

```text
escalated worktree preserved for human review; resolve with `forge review <story-file>`
```

Treat this as a recoverable halt, not a silent drop. The worktree and resume
record are still on disk; the exit is the command named in the report:
`forge review --issue 2475` for issue-backed stories, or
`forge review <story-file>` for file-backed stories. For file-backed reports,
the runtime substitutes the concrete path when it already knows it; the
placeholder above is schematic. `forge review` triages the existing worktree
and resumes from the correct phase (REVIEW, DEV, or full pipeline) instead of
starting over.

### Auth readiness gate (issue #1952)

Before any story is dispatched, a sprint inspects the credential each
CLI-backed Claude profile will present (`~/.claude/.credentials.json`) —
including the PLAN and PLAN_REVIEW agents when those phases are enabled. If it
holds no usable token, the sprint aborts in seconds with
`SprintAuthUnavailable`, names the credential path, and marks **no** story
failed — nothing about the work was judged.

The credential the `claude` path uses is in the **same OAuth family as an
interactive Claude Code session**. A new interactive sign-in revokes the
previous family server-side, which silently disables the substrate. The
signature is distinctive: `accessToken` and `refreshToken` blanked to empty
strings while `refreshTokenExpiresAt` stays a future date, so the file reads as
valid until token *length* is checked. Remedy: mint a fresh long-lived token
with `claude setup-token` and store it in `.forge/.env`
(`CLAUDE_CODE_OAUTH_TOKEN`) rather than re-running interactive `/login` — an
interactive sign-in revokes the previous family and just points the same
conflict the other way. Same guidance as the auth section of the
[troubleshooting guide](troubleshooting.md).

If the credential is revoked *mid-sprint*, a circuit breaker trips on the first
fatal auth failure: in-flight workers are stopped and no further story is
dispatched, rather than re-presenting the same rejected credential once per
story and per phase. Stories the breaker cancels are recorded **SKIPPED** and
attributed to the credential, not FAILED — the sprint killed them, no model
judged them, and they contribute nothing to adaptive memory.

### Model availability gate (issue #2950)

Beside the auth gate, and at the same moment, a sprint asks the account catalog
whether the credential it holds can actually invoke a model for each required
phase. A model the catalog says the account cannot invoke is excluded from every
candidate pool, with the reason recorded on the routing decision:

```
  ⚠ ROUTING  openai/gpt-5.4/cli excluded — not available to this account under
             ChatGPT-account auth (not in account catalog, checked 2026-09-05)
```

If that leaves a phase with nothing, the run stops **before** dispatching
anything:

```
  ✗ ROUTING  no model available for phase dev: openai/gpt-5.4/cli excluded
             (not available to this account), openai/gpt-5.5/cli excluded
             (not available to this account). Nothing dispatched, $0.00 spent.
```

Read this as a routing outcome, not an agent failure. The story is recorded
**SKIPPED**, not FAILED — nothing judged it — and nothing is written against any
model's capability history or profile, so the stop contributes nothing to
adaptive memory. In a sprint the run then halts: every remaining story would
route the same pool against the same account and reach the same refusal, so
dispatching them only pays to be told again.

The stop names every candidate that is gone **and the rule that removed it**. A
phase can be emptied by more than one at once, and a message that blamed the
account for a candidate the capability record ruled out would send you to fix
the wrong thing:

```
  ✗ ROUTING  no model available for phase code_review: gpt-5.4 excluded (not
             available to this account under ChatGPT-account auth), sonnet
             excluded (tool_structured demonstrated absent (established
             2026-09-01))
```

These properties are worth knowing when diagnosing one:

- **The answer describes the credential that dispatch will present.** A model
  reached over a CLI transport is called with whatever sign-in that CLI holds,
  so the CLI's own sign-in decides which account catalog answers for it. Another
  credential for the same provider held for a *different* transport — typically
  an `OPENAI_API_KEY` configured only for the CLI→API transport fallback — does
  not change that answer. Reading the key first classified a ChatGPT-account
  Codex sign-in as API-key auth, which admitted models that account could not
  call: each was dispatched, refused with `model_not_found`, and the run
  continued on the fallback model while routing recorded the model it never ran
  on (#3078). The environment key is consulted only when the CLI has no readable
  sign-in to classify. The sign-in is located with the environment the dispatch
  itself will run under, so a `CODEX_HOME` set in `.forge/.env` relocates the
  availability answer and the call together; and where the sign-in stores an API
  key of its own that differs from the configured `OPENAI_API_KEY`, no reachable
  catalog describes that dispatch, so the answer is *unverified* rather than a
  confident claim about the other account.
- **A candidate is a dispatch identity, not a model name.** Provider, transport,
  runner and endpoint together decide what the account was asked about. Two
  configured entries naming the same model under different credentials or
  endpoints are two candidates — both are counted, both are named in a stop, and
  both are warned about. Conversely one identity configured twice (as a pool
  agent and as a phase profile) is one candidate and warns once.
- **Only positive evidence stops anything.** A provider that publishes no
  account catalog, or a catalog lookup that fails, yields *unverified* — the
  model stays fully eligible and routes exactly as before. The run warns once
  per model that its availability is unconfirmed, once per **run**: a second
  sprint in the same process gets its own warnings, and parallel stories in one
  sprint share a single line.
- **The answer is read per story, not once at launch.** An account catalog that
  changes mid-sprint changes routing for the stories that follow, with no
  restart.
- **Preflight is gated on what preflight actually dispatches.** It runs before
  routing (routing needs the complexity score preflight produces), so the
  candidate set for that phase is the configured `preflight` profile and its
  fallback, not the adaptive pool. An unavailable primary with an available
  configured fallback reseats onto the fallback and says so; with neither
  invocable, the story stops having spent nothing.
- **Every phase is checked before preflight is paid for.** One pass, before the
  first paid call, asks of each phase: is anything it could dispatch still
  reachable? A phase draws either from the adaptive pool — in which case the
  capability record and any `dev_capable: false` declaration narrow it too, and
  no single rule sees the combination — or from what the operator pinned, in
  which case availability alone applies, because nothing else narrows a set they
  named. Getting that provenance wrong is how a pinned dev outside the pool went
  unchecked until after preflight was charged, and how a story whose configured
  candidates were all reachable got stopped because the registry it never
  consults was not. The pass is deliberately tier-independent: it stops only on a
  phase with nothing left at all, so it never refuses a story tier narrowing
  would have routed, and the router still performs the exact per-phase
  enforcement afterwards.
- **The spend in the message is the real one.** The launch gate and the
  cached/resume paths genuinely cost nothing and say `$0.00 spent`. Where a
  refusal is only reachable after preflight has run, the line reports what that
  story has already cost instead of claiming zero.

Static routing (`assignment.enabled: false`) is covered too, and a reviewer pool
is still a pool there: its unavailable members are dropped and the run proceeds
on what is left, with the stop reserved for a phase that has nothing at all.

A **pinned** reviewer pool behaves the same way. Losing its first member does not
abort the sprint when a later configured reviewer can run, and a member dropped
for unavailability stays in the routing decision as an excluded candidate
carrying `model_unavailable` with its auth mode and timestamp — not omitted, and
not relabelled as an override lock.

In a parallel sprint, sibling stories cancelled by a routing stop are attributed
to that stop, not to the credential: they are recorded SKIPPED with the routing
reason, and never as an authentication failure.

Two more places the answer is consulted, both of which used to let an
unreachable model through:

- **A pinned role is checked on its own identity.** `dev` or `plan` pinned to a
  model that is not also in the adaptive pool gets the same check as everything
  else — a pin the account cannot invoke stops the story before preflight rather
  than reaching dispatch. A pinned role has no pool behind it, so this refuses
  rather than filters.
- **The post-plan checkpoint re-checks the seated model, pinned or not.** That
  checkpoint refreshes availability, so a model that became unreachable between
  preflight and plan-review is caught there — including a pinned one, which the
  earlier check cleared against an earlier answer. An unpinned incumbent reroutes
  onto any reachable candidate (preferring the tier the story was routed to, then
  walking the ladder) and stops only when the whole dev pool is gone; the reroute
  is recorded in the checkpoint block as `incumbent_unavailable`. A pinned one
  has nothing to reroute onto, so it stops.

Under static routing the filtered pool is also recorded: `state.routing_decision`
carries a `candidate_pool` for each configured phase in the same entry shape the
adaptive router writes, so a pool that shrank has the account answer that shrank
it attached. A phase that runs out entirely records its exclusions before the
stop propagates, so the terminal case is explained too.

### Broken baseline recovery

When a sprint aborts with `stopped_reason: broken_baseline` and the baseline
record says `failure_reproduced: true`, route that captured failure into the
ordinary single-story pipeline instead of fixing it by hand:

```bash
forge baseline-fix --run <sprint-run-id> --auto-merge
```

or, when you already have the exact audit file:

```bash
forge baseline-fix --sprint-audit .forge/audits/run-<sprint-run-id>-sprint-audit.yaml --auto-merge
```

The command reads the sprint audit, opens a `bug` issue containing the captured
baseline evidence, fetches that issue back through the normal GitHub story
source, and runs it through the standard dev, validate, review, and landing
path. The derived work item carries the preserved baseline worktree, the gate
output excerpt, and the extracted failing target list from the reproduced
failure.

Use `--run` or `--sprint-audit` whenever more than one sprint audit exists; the
default only selects the latest audit when that choice is unambiguous. If the
repair run cannot land a fix, the command exits nonzero and leaves the
preserved evidence and reproduction worktree intact for the operator.

`forge sprint --force` is **not** the recovery path here. `--force` bypasses
the sprint-entry shape gate; it does not make a knowingly broken merge base safe
to sprint against. Fix and land the baseline first, then resume ordinary
sprints.

### The shape gate could not evaluate an issue (issue #2910)

A query-mode sprint (`--issues`, `--label`, `--milestone`) reads each issue with
`gh issue view` before deciding admission. When that read fails, the gate has no
input and reaches no verdict, so the issue is reported as **unevaluated** and
refused — never admitted on the strength of the failure:

```text
[forge] 1 issue(s) could NOT be shape-checked (issue detail fetch failed) and are
refused pending the check.
  - #2910 (fetch_failure): shape_gate_unevaluated — ...
```

The `gh` error itself is logged at WARNING immediately above the banner; it is
the diagnosis. The common causes are an unauthenticated or unreachable `gh` and
a CLI version that rejects a `--json` field forge asks for. Forge drops a
requested field it can survive without and continues with that capability
degraded (saying so in the log); a field the verdict depends on is a hard fetch
failure.

Two dispositions, both visible in the run: fix the `gh` failure and re-run, or
`forge sprint --force`, which runs the unevaluated issues on your explicit
decision and records that they ran unchecked. Either way the audit, the summary,
and `forge sprint-digest` carry `shape_gate_unevaluated` under the
`gate_could_not_evaluate` category, so an unchecked story is never mistaken for
one that passed.

### Landing precondition — clean project root (issue #2048)

Under a landing workflow (`workspace.on_approve: merge`, or `--auto-merge`), a
sprint refuses at entry when the project root has uncommitted changes, naming
the offending paths:

```
LANDING PRECONDITION: uncommitted changes in project root /path/to/repo:  M forge.yaml.
```

The condition is the same one `_merge_branch` enforces at landing — untracked
files included — moved to the point where it costs nothing. Before this check,
a modified `forge.yaml` in the root let a story run dev and review to approval
and then fail with `MERGE_FAILED`, leaving reviewed work stranded on its feature
branch after the full spend. Remedy: commit, stash, or revert the change in the
project root, then re-run. Each story re-evaluates the condition at its own
entry, so dirtying the root mid-sprint stops the *next* story rather than
costing it — that story escalates in WORKSPACE with the message above instead
of running.

**Forge's own bookkeeping is never grounds for a refusal (issue #2775).** A run
writes its canonical run audit, landing evidence and knowledge summary into the
shared project-root checkout as an ordinary consequence of finishing, and those
files stand uncommitted until the next publish — which is deliberately deferred
while any worker is still active, so under `--parallel N` they can stand for the
rest of the sprint. Paths under `.forge/audits/runs/`, `.forge/audits/landing/`
and `.forge/knowledge/summaries/` are therefore excluded from the blocking
condition at every point it is evaluated: sprint entry, each story's WORKSPACE
entry, resume entry, and the landing itself. They are not the operator's to
commit, stash or revert — they exist only inside a window the operator never
sees, and the run that wrote them is the one that publishes them.

A root carrying *both* forge artifacts and operator changes still refuses, and
the message still lists everything it saw. If you are looking at a
`LANDING PRECONDITION` refusal, the actionable paths are the ones outside those
three directories.

Whether a story lands locally is decided per story, not per config value. A
**dependency parent carried by this sprint** is merged locally to unblock its
child, so those parents carry the precondition even under `on_approve: none` or
`pr` — in sequential mode the parent is eager-merged, and in parallel mode the
scheduler forces the merge after it returns. Two exceptions follow from how that
resolution actually works, and both mean *no* refusal:

- **`on_approve: merge-pr` in parallel mode.** The parent already has its own
  landing, so the scheduler never rewrites it to a local merge; it lands through
  its PR. Sequential mode still eager-merges it, so there the precondition
  applies.
- **`--auto-merge` in parallel mode.** The flag is dropped when
  `max_parallel > 1`, so it cannot cause a local merge and the configured
  landing path stands.

Because of that, the sprint checks twice, and the log line names which pass
refused:

- `[sprint-entry]` — the configuration-level answer (`on_approve: merge` or
  `--auto-merge`). Knowable immediately, so this one costs seconds.
- `[dependency-resolved]` — the dependency-derived answer, asserted once the
  satisfied and resume-triage sets say which parents will actually be
  dispatched. Still ahead of intake remediation, batch preflight, and every
  story dispatch, so nothing has been spent.

A `depends_on` edge imposes nothing when it points at an **external** issue (not
carried by this sprint) or at a parent already **satisfied** — merged into the
base branch, or triaged `skip_merged` on resume. Those parents never run and
never merge, so a PR-landing sprint whose only edges are of that kind runs
against a dirty root untouched. Workflows where nothing merges into the local
checkout are genuinely unaffected.

### Worktree provenance — the story text changed under an existing tree (issue #2288)

When a run finds an existing worktree for a story, it now asks the same question
the resume record already asks about phase records: was what is in there
produced against the story text this run is executing? Editing an issue body
while its story is stopped makes the answer no, and the log says so:

```
↻ WORKSPACE  reusing existing worktree: .../issue-2284
⚠ WORKSPACE  story text changed since this worktree's contents were produced
  produced against story 4f3c1ab90d2e, now running story 9b71c0de4415
```

**The work is kept, never deleted** — a stopped story's tree is usually exactly
what should continue, and discarding it on a wording change would be worse. What
changes is that the fact is stated: the dev agent's first prompt carries an
*Inherited Working Tree* section telling it to inspect what is already there and
say in its handoff what it kept and what it discarded, and the run audit records
`workspace.story_provenance` (`fresh_worktree`, `story_content_match`,
`story_content_changed`, or `unknown`) plus `workspace.inherited_superseded_work`.

Operator call when you see the warning: continuing is fine if the edit was a
clarification; if you rewrote the diagnosis, remove the worktree
(`git worktree remove --force <path>` plus `git branch -D feat/<slug>`) before
re-running so the dev starts clean. `unknown` just means the tree predates the
record — it is not a defect.

### The reuse gate ran out of time, not out of correctness (issue #2796)

Resume triage runs a gate on an existing worktree and routes the story to DEV
when it does not pass. A gate that was **killed at its
`validation.gate_timeout` budget** is now carried into that run as a condition
of its own rather than as an unlabelled "gate fails". The sprint log names it:

```
reuse gate did not finish for issue-2681: killed at its 360s budget after 361.4s
↻ RESUME     entry gate did not finish: `make gate` killed at its 360s budget after 361.4s
```

The dev agent's first prompt opens with the same fact — the gate did not
finish, the configured budget, the measured elapsed time, and an explicit
statement that **no test failed**, since a run that never reached a summary
produces no failing tests to find. The ask is to make the gate complete in
budget (or to report, with measurements, that the suite has outgrown it), not
to hunt for a broken assertion.

The run audit records `workspace.entry_gate` (`outcome`, `command`,
`timeout_s`, `elapsed_s`, `profile`, `output_tail`) and
`workspace.entry_gate_surfaced_to_dev`. `entry_gate: null` means no pre-run
gate decided this run's entry point — the ordinary case.

Operator call: if `elapsed_s` sits just over `timeout_s` on a suite that has
been growing, the budget is the thing to look at; if it is far over, or the
output tail stops in the same place across runs, something is hanging.

### Which attempt a resume proceeds from (issue #2351)

The per-story resume record (`.forge/resume_state/<slug>.json`) keeps the
**best-founded** block for each phase, not the most recent one. A preflight
attempt that was killed by signal — `degraded: true`, `criteria_checked: []` —
no longer displaces a stored block from an attempt that exited cleanly, so
resuming continues from the clean result instead of deterministically replaying
the failure and the higher complexity score it derived while observing nothing.

Two signals decide it, in order: whether the attempt was marked degraded, then
how much it examined (`criteria_checked` for preflight). `routing_decision` and
`complexity_routing_audit` inherit the founding preflight's standing via the
`complexity_source` / `preflight_degraded` provenance already stamped on the
audit. Blocks that record a *decision* rather than an observation
(`plan_review`, `escalation`, `timeout_escalation`, `review_progress`) carry no
foundedness signal and still merge latest-wins.

Every selection is recorded, so this never has to be reconstructed by diffing
run directories:

- `resume_selection` on the record itself — a bounded list of
  `{phase, action, reason, prior_foundation, incoming_foundation, prior_run_id,
  incoming_run_id}`, where `action` is `kept_existing` (a less-founded save was
  refused) or `replaced_existing` (a better-founded save displaced what was
  there).
- `phase_recovery.block_selection` in the run audit and in the `phase_recovery`
  log event — the same list, at the moment a resume reads it.

Where a degraded attempt's derived values are the **only** ones available, they
are still carried forward — a resumed story needs a number — but marked:
`state.complexity_routing_audit` and `story_allocation` carry `unfounded: true`,
`unfounded_reason` (the degraded reason), and `unfounded_source`. Those markers
survive preflight's re-scale and the allocation evaluation, so an allocation or
worker ceiling resting on a phase that observed nothing reads as such on the
story row rather than as a derived figure.

### PREFLIGHT complexity gate — approve the scope or send it back (issue #2681)

Preflight sizes a story for cents; everything after it is where the money goes.
A story whose preflight verdict is PROCEED and whose complexity score reaches
`retry.preflight_complexity_gate_threshold` (shipped: 9) now stops at the end of
PREFLIGHT and asks, before planning, dev, or review is charged:

```
▸ #2541  PREFLIGHT  complexity 9 (impl 9, validation 3)  — awaiting operator
  Threshold 9. Nothing has been spent beyond preflight for this story.

    forge decide 7c1e04b9d3af approve      plan and implement it as scoped
    forge decide 7c1e04b9d3af decompose    return it to be split
```

The decision is keyed by the **story's** run id — the one `forge status` shows on
the story row, not the sprint's. Other stories keep running while one waits.

- **approve** — the run continues exactly as it would have without the gate, and
  the audit records that the story was explicitly approved at that score. A
  large-but-cohesive story is never blocked by its size alone.
- **decompose** — the run ends having spent only preflight. The story is
  reported **returned for decomposition** (`outcome: decomposed`, `⤺` on the
  sprint row), which is not a failure and is not an escalation.
- **no answer** — the run takes `retry.preflight_complexity_gate_no_decision`
  (shipped: `decompose`), and the audit says no operator decision was recorded.
  That key accepts only `approve` or `decompose`; anything else returns the
  story, so a typo cannot spend on an unapproved one.

The gate is anchored to the end of preflight rather than to PLAN, so a story
preflight classified `implementation_ready` — which skips planning — still stops
here. There is no enable switch: raise the threshold above 10 to disable it.
`--until preflight` still stops at preflight without opening the gate.

**An unfounded score still opens it.** A degraded preflight, or one that examined
no criteria, still yields a complexity figure — a deliberately *high*,
conservative one (see "Which attempt a resume proceeds from" above). That figure
opens the gate like any other: a story forge could not size is not a story to
spend on unasked, so the conservative number is a reason to put the question to
you rather than to skip it. What changes is what you are told, not whether you
are asked. The provenance appears with the score in `forge status` and is
recorded as `preflight_complexity_gate.score_provenance_note` on the audit —
`degraded preflight` or `preflight examined no criteria` — so you can weigh how
much the number is worth before answering. `opened: false` therefore means one
thing only: the score was under the threshold (or the gate was disabled).

Where to look afterwards: `preflight_complexity_gate` in the run audit (whether
it opened, both complexity axes, the threshold, the decision and its source, and
any `score_provenance_note`) and `outcome.returned_for_decomposition`.

**The pause shows you a candidate split (issue #2686).** Before you are asked,
the gate spends one bounded read-only invocation turning the evidence preflight
already holds into an assessment, and puts it on the pause:

```
▸ #2686  PREFLIGHT  complexity 9 (impl 9, validation 3)  — awaiting operator

  Decomposition assessment (4 candidate slices):
    1. <title> — scope: <boundary>                       covers AC 1, 2
    2. <title> — scope: <boundary>     depends_on: 1     covers AC 3

  Unsettled:
    - whether AC 5 belongs with slice 3 or its own slice
```

It is an artifact, not a recommendation: it does not tell you which action to
pick, and it changes nothing. **No issue is created, edited, or closed** — the
invocation runs with a read-only tool surface that has no shell, in a read-only
sandbox, against a clean baseline checkout, holding inference credentials only.
The original story is left intact and runnable whichever way you answer.
Producing it changes nothing; **applying** it is a separate action you take
(below).

- **No assessment is a normal outcome.** A story the step judges genuinely
  atomic — and every failure: the agent could not launch, returned failure, or
  produced output that failed validation — gets the pause with its question and
  `No decomposition assessment: <reason>.` in place of the block. The pause is
  answerable exactly as before; the absence never holds a story.
- **A split that would drop an acceptance criterion is never shown.** The parser
  requires every criterion to land in at least one slice and every `depends_on`
  edge to name a declared slice, and turns anything else into a recorded absence
  rather than an artifact you might act on without noticing what it dropped.
- **It is bounded on purpose.** One attempt, no model pool and no cross-review, a
  budget of half the configured planning spend, and a timeout inside a fraction
  of the pause's own wait window — the notification is written *after* the
  assessment returns, so a hung one must not be able to delay the pause.
- **A resume does not re-buy it.** The gate saves its own resume record once the
  assessment exists and again once you answer. An attempt interrupted while the
  pause was open re-asks the question and reuses the recorded artifact; a
  restored cost is kept as provenance and is never charged to the resumed run.

Where to look afterwards: the same `preflight_complexity_gate` audit block now
also carries `assessment` (the slices, edges, coverage, and unsettled items),
`assessment_generated`, `none_produced_reason`, `assessment_cost_usd`,
`assessment_duration_s`, `assessment_model`/`assessment_profile`, and
`assessment_disposition` (`operator_approve`, `operator_decompose`,
`operator_accept`, `operator_decline`, or the `no_decision_*` forms) — the last
being what makes assessment quality measurable later against whether a split
that was acted on actually landed.

### Accepting a proposal applies it (issue #2824)

Where the pause carries a proposal forge could actually apply, it offers two
more actions beside `approve` and `decompose`:

```
  forge decide 7c1e04b9d3af accept     apply the proposal: create the slices, close this one
  forge decide 7c1e04b9d3af decline    return it unsplit; apply nothing
```

`accept` is the only action anywhere in this gate that mutates the tracker:

```
APPLIED   → created #2900  extract the portable diagnosis record
            created #2901  route diagnosis through the record   depends_on #2900
            created #2902  port the CLI surface                 depends_on #2900
            created #2903  cross-project acceptance             depends_on #2901, #2902
            closed  #2541  decomposed
```

- **Each slice is runnable at creation.** It carries the slice title, the scope
  boundary, the original acceptance criteria the proposal mapped onto it, and
  the original's type label and milestone — an issue without a recognized type
  label is skipped by intake, so the label is a precondition of applying rather
  than a nicety.
- **The edges are written where the scheduler reads them.** `depends_on`
  frontmatter in the created body, at creation time. Slices are created in
  dependency order so an edge always names an issue that already exists; a
  cyclic proposal refuses before anything is created. An edge added later by
  comment is invisible to the scheduler, which is why none is.
- **The original closes last, or not at all.** It is closed with `not planned`
  (distinguishable from a completed close) and a comment naming every slice,
  routed through the spike closure guard like every other close path. If any
  create fails, the original stays open, the story is reported as a **failure**
  rather than as a clean split, and the message names the issues that were
  created. Re-running the story re-enters the application from the persisted
  slice map and creates only what is missing — it never files a second copy.
  The close is **verified by reading the issue back**, not by trusting the
  command's exit code: `gh issue close` against an already-closed issue exits
  zero without touching its reason, so a split whose original does not end up
  closed as `not planned` is reported as a failure rather than as decomposed.
- **An original that changed under the pause is not split.** The pause can stand
  for hours. The live issue state is read before the first create, and a story
  someone closed in the meantime — as completed, or by any route other than a
  `not planned` close — refuses with nothing created: the story the proposal
  splits no longer exists to be split. (An original already closed as
  `not planned` is this application's own earlier close, so a re-entry finishes
  the split rather than closing it twice.)
- **An interrupted application is recoverable.** Three things are durable, in
  this order: the *intent* (`status: in_progress`, written before the first
  `gh` call, so a resumed run knows an application started even if nothing was
  created yet); each slice, written to the resume record *as it is created*
  rather than once the application finishes; and the marker in each created
  body (`<!-- forge-decomposition-v1 source=#N slice=M -->`), which a re-entry
  searches the tracker for to recover an issue created in the instant before
  the record was written. So `forge run` on the same story after a kill —
  wherever it landed — finishes the split rather than restarting it.
- **Nothing else can apply a split.** `decline`, `decompose`, `approve`, a
  timeout, and `retry.preflight_complexity_gate_no_decision` all create nothing;
  that key still accepts only `approve` or `decompose`. `accept` is offered only
  for a GitHub-issue-backed story whose type a rendered slice can satisfy
  (`enhancement`, `task`, `spike` — not `bug`, whose shape needs an
  observed/expected/diagnosis body forge has no evidence to write), so an
  action that could not succeed is never on the menu.
- **An expired pause cannot be answered late, by any route.** The deadline is
  checked against the answer's own `decided_at` whenever the answer came off the
  pending record — whether the poller handed it back as a live decision or the
  gate re-read the record after an expiry. An answer written after `timeout_at`
  is not honoured (the story resolves by the no-decision route), and that holds
  for every action, not only `accept`. An answer written *before* the deadline
  that the poller simply did not see in time still counts, which is the race the
  post-expiry record read exists for.
- **A recorded acceptance is re-checked before it mutates anything.** Both routes
  into the mutation — a live answer and one restored from a resume record —
  require the recorded decision source to be `operator` and an assessment to
  exist. A record that says `accept` while saying nobody decided it (a
  hand-edited resume file, a state assembled without the pause) creates nothing
  and is reported as a refusal with the reason, not as a clean split.

If the original's *type label was removed* after intake read it, the created
slices inherit the type intake derived — the type the pause offered `accept`
for, since a removal does not say what they should be instead. Two label cases
refuse instead: two appliable type labels (which type the slices inherit is not
forge's to guess), and a **relabelling** — an issue read as an `enhancement` and
since relabelled `bug` or `epic` is now a different story from the one the
proposal was produced for, and the relabelling outranks it.

An applied `accept` is reported the same way `decompose` is — `outcome:
decomposed`, `⤺` on the sprint row, not a failure. Where to look afterwards:
`preflight_complexity_gate.assessment_application` on the audit record
(`status`, `created`, `source_issue`, `source_issue_closed`, `error`,
`applied_at`).

### A decision you were asked for is never discarded by a resume (issue #2860)

A decision the gate has put to you is answered, resolved to its stated
no-decision action, or asked again. Stopping the run across an open pause is
none of those, so the pause is durable **before** you are polled: the record
carries "opened, undecided" — both complexity axes, the threshold, and which run
is holding it — from the moment the question is written, not from the moment it
is answered.

On the next `--resume`, that outstanding decision is raised again, whatever the
resumed run's own preflight scores the same story. That matters because it does
re-score: a story killed before its first dev commit is triaged as a fresh run
(0 commits ahead of base), so preflight runs live again, and a story that opened
the gate at 9 can come back at 8. Before this, a re-run was a way to obtain the
permissive answer on an expensive story — precisely the stories most likely to
be interrupted.

**The divergence is shown to you, not acted on.** Where the resumed evaluation
disagrees with the one that raised the decision, the pause says so:

```
▸ #2684  PREFLIGHT  complexity 8 (impl 8, validation 1)  — awaiting operator
  unanswered: raised at complexity 9 on an earlier attempt; this attempt scored 8
```

Neither score decides whether you are asked — the outstanding decision does.
The recorded decomposition assessment comes back with the pause and is not
bought a second time.

**The size it was raised at does not drift.** A decision that is re-raised and
interrupted again keeps the score, both axes, and the provenance the attempt
that *first* raised it recorded — so the third attempt is told the decision was
raised at 9, not at whatever the second one happened to score. Only
`score_divergence.resumed_score` moves.

Three things suppress the re-raise, and none of them is a score:

- **You already answered.** A recorded decision is honoured as before; the
  question is not outstanding.
- **The story text changed.** The question was about text that no longer exists,
  so the story gets a fresh evaluation. Matched on the recorded story content
  hash; a record with no hash also declines to re-raise.
- **The gate is off** (`retry.preflight_complexity_gate_threshold` above 10), or
  preflight did not return PROCEED — which ends the run here anyway.

Where to look afterwards: `preflight_complexity_gate.unresolved` on the audit is
True exactly when a run ended with its pause still open and unanswered.
`recovered_score` and `score_divergence` are non-null on a run that raised an
earlier attempt's decision, and carry both evaluations of the identical story
content.

One limit worth knowing: an answer cannot be recorded against a run that has
stopped — `forge decide` sweeps a pending record whose owning process is gone,
so there is no interim answer to recover. The resumed pause is where you answer.

### SPEC_GAP — the dev agent is asking, not guessing (issue #2122)

A dev agent that reaches an acceptance criterion which does not define the case
in front of it can now stop and ask, instead of guessing and letting the guess
become the spec. `forge status` shows the pause as an ordinary pending decision
with `[SPEC_GAP]`; the reason text names the criterion, the undefined case, the
options the agent weighed, and the assumption that takes effect if you say
nothing.

Unlike every other gate, this one takes **free-form text**, not a menu:

```
forge decide <run-id> "leave unmarked; do not attach an uncorrelated session"
```

What happens either way:

- **You answer.** The answer is injected verbatim into the next dev prompt as a
  decision (not a suggestion) and recorded in the audit. The run re-enters DEV
  directly — **no review cycle is spent on the gap**.
- **You do not answer**, or the run has already spent its allowance
  (`retry.max_spec_gap_pauses`, default 1). The run proceeds under the
  assumption the agent recorded, and the audit says which of the two happened
  (`source: no_answer` vs `source: allowance_exhausted`). No gap pause blocks a
  run indefinitely, and none is discarded without a record.

Where to look afterwards: `spec_gaps.events` and `spec_gaps.resolutions` in the
run audit. `resolutions` also persists to
`.forge/resume_state/<slug>.json`, so a resume — or a later fresh run of the
same story — starts with the answer already in the dev context rather than
re-asking. Change the story text and the stored answers no longer apply: they
settle a criterion, and that criterion may no longer be the one in the spec.

An answer here is worth roughly one question's latency. The failure it replaces
(hdp#253) was 3 review cycles, 0/2 APPROVE, $8.80, and nothing merged.

## 2. Branch & forward-port model

- Fixes land on the **base branch**. `forward-port.yml` then auto-carries every
  `release/*` merge into `main` as a real merge-commit PR (GitHub App token,
  auto-merge on green CI). `main` stays a strict **superset** of every release
  line.
- **Never commit directly to `main`.** All changes go through a
  branch/worktree + PR.
- After any *manual* PR intervention, re-arm auto-merge — a force-push clears it:
  ```bash
  gh pr merge <N> --auto --squash --delete-branch
  ```

## 3. The `base_branch` trap (issue #1928, fixed) — historical note

`workspace.base_branch` defaults to `main`. After every merged PR, forge's
"best-effort local cleanup" (`coordinator/completion.py`) fast-forwards the
**project-root checkout** to `origin/<base_branch>`. Before #1928 (closed
2026-07-25) it did so unconditionally: sitting on a release branch while
`base_branch` was still `main` silently dragged the release branch up to
`origin/main` — main's dev version, its `[Unreleased]` changelog, its
forward-port merge commits — with no error (failures were swallowed as
"non-fatal").

Fixed by #1928: `_step_cleanup` now checks the checked-out branch first and
**skips** the fast-forward when it doesn't match the configured base, logging
`skipped local base branch sync after merge because checked-out branch … does
not match configured base …`; fetch/merge failures warn instead of being
swallowed.

Standing hygiene: keep `--base-branch` matching the branch you have checked
out. Forge now refuses sprint launch and end-of-sprint audit publish when the
project-root checkout and configured base branch differ, and still skips the
post-merge local sync if you somehow hit the mismatch in older runs. PR targets
and the collision DAG still follow the configured base. Symptom of the pre-fix
corruption, if auditing old history: `git show
release/vX.Y:pyproject.toml` reads main's dev version instead of the branch's
`rc` version.

## 4. Cutting a release candidate

```bash
scripts/cut-rc.sh X.Y.Z        # RC number computed from origin's vX.Y.Zrc* tags
scripts/cut-rc.sh X.Y.Z n      # explicit override
```

- With no `RC_NUM` argument, cuts one past the highest `vX.Y.ZrcN` tag on
  origin (`rc0` if there are none), and prints which number it picked and why.
  No `git tag --list` lookup needed before a repeat cut.
- Reads the current version on the release branch, **overwrites** it to
  `X.Y.Zrcn`, runs the gate, commits, tags, pushes, and configures branch
  protection so auto-merge works. A stale version on the branch is therefore
  harmless — cut-rc overwrites it.
- `cut-rc.sh` only `pull --ff-only`s the *release* branch and creates it from
  `main` when it doesn't exist yet; it **never** merges `main` into an existing
  release branch. (So cut-rc is never the cause of a release branch picking up
  main's history — see §3 for what was, pre-#1928.)
- `--resume` skips bump/commit/tag/push when the tag already exists on origin.
- **Floor doctrine:** cut when the release is "solid enough to be the dev
  substrate for the next release," not when every issue is closed. Non-floor
  bugs roll to the next minor. See `CONVENTIONS.md` → dogfood floor.

## 5. Merge gate

- **PASS gate + review APPROVE before anything merges to `main`** — even when
  the operator explicitly asks to merge. Surface the gate/review state, then
  merge.

### End-of-sprint audit publish (issue #2006)

The last thing a sprint does is commit `.forge/audits/runs/*` in the project-root
checkout and push the base branch. A push rejected because the base branch moved
— usually the merge of this sprint's *own* story PR — is reconciled (`git fetch`
+ `git rebase origin/<base>`) and retried up to three times before the sprint
fails.

If you find audit commits sitting local, read
`.forge/audit-publish-state.json` in the project root rather than guessing which
of the failure modes you hit — the `state` field says which:

| `state` | Meaning | Remedy |
| --- | --- | --- |
| `published` | Commit reached `origin/<base>`. | none |
| `clean` | Nothing was pending this run. | none |
| `commit_failed` | Audit records could not be inspected, staged, or committed in the base-branch checkout. | inspect `detail`, correct the reported checkout or git failure, then rerun publish |
| `local_only` | Publish deliberately skipped (`auto_push` off on a locally-landing run). | push `<base>` yourself before any run that diffs against `origin/<base>` |
| `committed_unpublished` | The run died between the commit and the push. | fetch, rebase, push |
| `branch_mismatch` | Publish refused because the project-root checkout was on a different branch than `<base>`. | check out `<base>` and rerun publish, or move the pending audit records off the unrelated branch first |
| `push_refused` | Remote refused the push through all retries; `detail` has git's output. | inspect the remote, then fetch/rebase/push |
| `reconcile_failed` | The fetch or rebase itself failed (e.g. conflicting audit records); any partial rebase was aborted. | resolve by hand |
| `verify_failed` | Push reported success but `<base>` is still ahead. | fetch, rebase, push |

A *stale* file (state `published`/`clean`) next to unpushed audit commits means
the run ended before it ever reached the publish step.

### The memory-branch transport (issues #2598, #2818)

A run that reaches the base branch only through pull requests does not commit
its project memory directly. It publishes from the `forge/project-memory` branch
and opens a carrier into the base branch, then **arms that carrier for
auto-merge with the configured `workspace.merge_strategy`** — the same mechanism
and the same strategy as the story carriers the run landed. Arming asserts
nothing over the base branch: GitHub merges only once that branch's own
requirements are satisfied, so a base branch that refuses stays refused.

Those runs record `memory_branch_*` states in the same file:

| `state` | Meaning | Remedy |
| --- | --- | --- |
| `memory_branch_published_armed` | Carrier open and armed; it merges when the base branch's requirements are met. | none |
| `memory_branch_published_unarmed` | Carrier open but **not** armed; `detail` carries `arming_failed=` and the raw error. `arming_failed=True` is a policy refusal (auto-merge disabled on the repository or the branch); `False` is a host failure (`gh` auth, mergeability). | enable auto-merge on the repository, or merge the carrier yourself |
| `memory_branch_pushed_without_pr` | Branch pushed, no carrier — `gh` is absent or `gh pr create` failed. | open a PR from `forge/project-memory` into `<base>` |
| `memory_branch_staged_only` | Publish failed; memory is retained under `.forge/memory-staging/` and the next publish carries it forward. | usually none — check the run log for the transport error |
| `memory_branch_no_remote` | Nothing to publish to. | none |

A run with **no pending memory** publishes no carrier, arms nothing, and records
nothing on this path — so the state you read is always the last run that actually
published, not the last run that finished.

## 6. Dogfood substrate model

- Two runtimes that must stay **disjoint**: the *orchestrator* is the released
  `rc` tag in an isolated venv (plain `forge`), pinned; the *patient* is
  `main`/the working tree with its own deps. Don't editable-install main as the
  orchestrator, and don't cherry-pick schema changes between them.
- Pin dogfood to the **latest tag**; re-cut `rcN` as fixes land or the lag
  returns one version up. See `CONVENTIONS.md` → dogfooding config.

## 7. Filing issues from sprint failures

- **Bugs:** observed behavior + expected behavior only. `EXPECTED` must state a
  **category-level rule that generalizes** beyond the trigger, written as
  flowing prose — no bulleted rule-lists (the preflight parses those as feature
  ACs), no provider/model names, no "Acceptance is…" section. Add a
  **Diagnosis** section whenever you have an RCA: observed symptom, evidence
  (with `file:line`), ruled-out hypotheses, confirmed cause, affected code path,
  fix-success criterion. Symptom bugs don't enter a sprint without that
  diagnosis, and reviewers verify **symptom resolution**, not just
  implementation correctness.
- **Features / enhancements:** need an `## Acceptance criteria` section and a
  concrete example (sample output / before-after). Body = WHAT/WHY, not HOW.
- **Label and milestone at creation** (`gh issue create --label bug --milestone
  vX.Y.Z`) or the shape gate / triage skips it. When reporting a filed issue,
  include full intake state: labels, milestone, sprint-gate readiness.
- **A refusal that cites a standing policy names its provenance class.** If a
  run surfaces a retraction or ratification candidate, decide which it is —
  ratify it with a durable reference, or retract it — per
  [policy assertion provenance](policy-provenance.md). Unmarked policy prose is
  advisory and cannot block chartered work.

## 8. Deciding what to work on

Which command answers which operator question. The last row is the important one:
**no tool decides priority.** That is a standing condition, not a missing feature —
see [ADR-0010](../adr/0010-triage-disposition-shelved.md).

| Question | Command | Limitation |
|---|---|---|
| What is open in the milestone? | `gh issue list --milestone vX.Y.Z --state open --limit 500` | No Forge equivalent. **`--limit` defaults to 30 and truncates silently** — always pass an explicit limit |
| What is ready to sprint? | `forge status --ready --milestone vX.Y.Z` | Shows only issues already `ready` |
| Is this finding still active, and where is the real seam? | `forge diagnose --dry-run --issue A,B --parallel N` | Spends (~$0.5/finding). Read the structured premise-verification fields (`already_resolved`, `absent_premises`, `unchecked_premises`) alongside the narrative |
| Persist that diagnosis into the issue | same, without `--dry-run` | Mutates issue bodies |
| Make an issue structurally runnable | `forge shape`, `forge groom`, `forge diagnose` | Readiness only, never priority |
| Verify a sprint before spending | `forge sprint --dry-run --issues … --budget …` | Requires the work already selected |
| **fix now / fix later / other milestone / close?** | **none — operator decision** | `forge diagnose` supplies evidence for the call; it does not make it |

`forge triage` does **not** answer the last row. Its disposition proposals are shelved
(ADR-0010): a full pass returned 29 `needs_verification` out of 30 findings because the
proposer's evidence is artifact presence and churn, which cannot establish whether a
behavioral claim still holds. Interactive report generation, `--ratify` and `--discard`
still work; the proposal and headless paths are shelved. Do not re-run triage on a
backlog expecting dispositions.

To groom a batch of findings, diagnose them and read the results:

```bash
forge diagnose --verbose --dry-run --parallel 2 --issue 2660,2678
```

Closed issues are refused, by design.

---

## Where knowledge goes

| Kind of fact | Home |
|---|---|
| How the tool works — commands, flags, branch model, traps, procedures | **this runbook** |
| Project doctrine, conventions, architecture, dogfood policy | **`CONVENTIONS.md`** |
| Operator-personal working style — confirm-before-spend, timezone, tone | **AI user memory** (not the repo) |

Repo docs serve every AI (Claude, Codex, Gemini) because each one's context file
(`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`) redirects to `AGENTS.md`, which points
here. A fact that lives only in one AI's private memory does not survive a switch
to another AI — or often to the next session. Put durable operational knowledge
here.
