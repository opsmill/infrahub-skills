---
paths:
  - "skills/*/rules/*.md"
  - "graders/**/*.py"
  - "eval.yaml"
---

# Rule = Test

Full procedure: `dev/guides/adding-a-rule.md`

A new rule under `skills/<skill>/rules/`, or a new
constraint added to an existing one (in a review round
too), ships with its eval coverage **in the same
change**. A rule without a
grader rots silently: the next refactor of the skill's
prose drops the constraint with no failing test to flag
it. A grader that cannot fail is worse — it reports the
rule as covered forever.

## What a rule change must include

1. The rule file at
   `skills/<skill>/rules/<category>-<concern>.md`, using
   an existing category prefix from the skill's
   `rules/_sections.md`.

2. A link from `SKILL.md` **at the workflow step that
   needs it**, saying *when* to read it.
   `_sections.md` is a table of contents, not a load
   trigger — a rule reachable only from there gets read
   after the mistake.

3. A check function in `graders/<skill>/lib.py`,
   registered in `CHECKS`, parsing the answer rather
   than substring-matching it (see `graders.md`).

4. A task block in `eval.yaml` whose prompt naturally
   exercises the rule, run with the instruction's
   `Read the skill at ...` line **deleted**, not
   commented out, since `instruction:` is a block
   scalar and a `#` leaves the pointer in the prompt.
   Restore the line before step 7: `sync-evals.py`
   derives the task's skill from that path and drops
   the task when it is gone, and CI regenerates from
   the same `eval.yaml`, so the diff is empty and the
   job is green.

   First run the void-trial check in
   `running-evals.md` § "Prove the task discriminates"
   on the trial. A trial that read the grader or the
   Infrahub or SDK source, or gave no answer, is void at
   any score, and no score from it counts, before/after
   included. So is a trial whose score a grader fault
   caused (a parser that missed the answer's block
   format). Re-run, and count only trials the check
   lists as counted. Stop at the re-run limit that
   section sets.

   On a trial that counts, below 1.0 and the step is
   met. A 1.0 is met only by the disposition its
   reading carries, and every reading carries one:

   - The model read the skill anyway: record the
     before/after score on the same prompt and grader.
     An equal score shows no prompt changes the result,
     so the step is not met: take the carve-out in
     § "When no task can score the rule".
   - The task measures the model: not a result. Harden
     the prompt, or grade something only the rule
     produces, and re-run.
   - The defect is not model behaviour: the rule
     corrects drift against an upstream surface and
     the model answers the same either way, so no
     prompt changes the score. Take the carve-out in
     § "When no task can score the rule", and say in
     the pull request which reading you are claiming.

5. A task grader script at
   `graders/<skill>/check_<task>.py`, run against four
   fixtures: compliant, compliant refactored the way
   the check's traversal is vulnerable to,
   violating, and a violating near-miss that carries
   the check's tokens bound to the wrong subject,
   committed as tests under `tests/graders/`. Steps 4 and 5 fall away
   together under the step-4 carve-out: a task
   grader's only call site is its task's `run:` line,
   so one written without a task is dead coverage.

6. Old claims the rule contradicts swept from every
   surface that states one, with the command and the
   term choice in
   [adding-a-rule.md](../guides/adding-a-rule.md#6-sweep-the-layers-the-rule-contradicts).
   Inside `eval.yaml`, sweep `expected_output` as well
   as `expectations`: it states the answer as prose,
   so a sweep aimed at the assertion list walks past
   it. Skip `evaluations/`, which step 7 regenerates.
   That regeneration is why a stale string left in
   `eval.yaml` gets copied there rather than caught.

7. `python scripts/sync-evals.py`, with the regenerated
   `evaluations/*.json` committed alongside `eval.yaml`.
   CI fails when the two diverge.

## When no task can score the rule

Rarely, step 4 cannot be met: the rule is correct and
verified, and no prompt makes a current model break it.
That is not licence to skip coverage. Establish it, and
say so where the next reader will look.

The bar is a measurement, not an opinion. Show the
scenarios tried, the trial scores, and the mechanism that
makes the task unbuildable rather than merely
un-hardened. "The model got it right" is the weakest
form; the useful form names why forcing the precondition
for the bug also supplies its answer.

Measure each claim of the rule on its own, against the
check as it stands now. A second claim does not inherit
the first one's carve-out, and trials run before the check
was tightened do not count.

When that bar is met:

- Ship the rule. Prose that prevents a verified bug is
  worth more than the coverage it is missing.
- Ship no task grader script. One with no task behind it
  is worse than nothing: it reads as coverage and runs
  never.
- Record it here and in the pull request, not only in a
  docstring. A carve-out that lives in a grader comment
  is invisible to the next person writing a rule.
- Keep the check functions and their fixtures if they are
  sound. They pin a contract, and they are what a future
  task would wire, but be explicit that they guard the
  checks and not the prose.

Reference drift is the second way step 4 goes unmet, and
it needs a different remedy. Where the rule corrects our
own documentation against an upstream surface rather than
correcting the model, the model answers from training
knowledge with or without the rule, so the trial data
above measures nothing. The replacement is a pytest under
`tests/` asserting our reference against that surface in
both directions: it fails today on what drifted, and
again the next time upstream moves.

Taken once, for
`skills/infrahub-managing-generators/rules/python-delete-ordering.md`
(#147). Four scenarios, around twenty trials.

The bug needs the relationship hydrated on the node being
saved. That precondition is itself the cue: once the peers
are in hand, detaching them before deleting reads as the
obvious order, and the model writes it unprompted. The
last scenario is the one that settles it, because it
reaches hydration for free through an `Attribute`-kind
relationship rather than through any call the model has to
make, and still scored 1.0 with the skill unread.

An earlier version of this entry claimed the mechanism was
`.add()` on the manager forcing hydration. That was wrong,
and it was caught in review rather than by this bar, which
is worth recording: the first three scenarios all happened
to reach hydration through `.add()`, so the sample looked
like the cause. Name the mechanism from what the scenarios
share, not from what the ones you happened to write share.

Taken again, for the `client.create()` bullet in
`skills/infrahub-managing-generators/rules/python-generate.md`
(#193). Three scenarios, five trials, all 1.00: the schema
inline in the prompt, a modification task with the schema
inline, and the schema as `schemas/interfaces.yml` in the
workspace.

The bug needs a field the kind does not have. A grader can
only score that against the kind's schema, and any task that
gives the model the schema hands it the answer: in every
trial the model read the schema and left the field out. Its
reasoning still showed the false belief the rule corrects,
that the SDK rejects the field rather than dropping it, but
the grader reads code, not reasoning.

The bullet's second claim, that a non-empty `data` makes
`create()` ignore every keyword field, was measured on its
own, because that reason does not apply to it: every field
is valid, so a task can show the schema without giving the
answer away. Two scenarios, three trials, all 1.00, with the
skill read, the claim removed from it, and the task graded by
`check_create_fields_exist_on_kind`. Both scenarios gave an
existing generator that builds a base `data` dict per
interface. In the first the user asks for an mtu on every
interface (2 trials); in the second the user asks for an
`mtu=` argument on each `create()` call (1 trial).

When the existing code passes its fields through `data`,
adding the new one to that dict is the edit the model makes,
and it did so in every trial. In one trial it also said,
unasked, that keywords next to `data` are dropped. Asked for
the keyword, it read `create()` in the installed SDK, found
`data or kwargs`, and put the field in `data` instead.

`check_create_fields_exist_on_kind` and its fixtures stay in
`tests/graders/test_generators_create_fields.py`, guarding
the check.

Taken again, for the address of the sampling ratio calls in
`skills/infrahub-collecting-diagnostics/rules/create-traces.md`.
In a manual test of the skill, the agent copied the rule's
`curl -X DELETE "$INFRAHUB_ADDRESS/..."` example into a reply,
the operator's shell had no `INFRAHUB_ADDRESS`, and `curl`
stopped with `URL rejected: No host part in the URL`, which
leaves the raised ratio in place. The rule now says to set the
address before the calls or write it in them. Two scenarios,
five trials with the old rule, all scored by
`check_ratio_address_set`:

- `collecting-diagnostics-traces-reproducible`, a full plan for
  a Kubernetes deployment (1 trial): passed. The answer file
  was not kept, so the form of its address is not known. Two
  trials with the new rule wrote a placeholder and an example
  URL.
- A task that asked only for the command to remove a temporary
  ratio on Docker Compose (4 trials): 3 passed, each with
  `${INFRAHUB_ADDRESS:-http://localhost:8000}`. The fourth
  scored 0 with "no curl call", while the agent's summary showed
  the same command. Its sandbox was gone, so the file could not
  be read. The same pull request then found two block formats
  that the parser of the check missed, a shell prompt (`$`) and a
  four-backtick fence, so the 0 most likely comes from the
  grader and not from the answer. A score that comes from a
  grader fault says nothing about the rule, the same way as a
  trial that read the grader, so the trial is void (step 4). It
  was not run again,
  because the task was removed (see below).

The mechanism: a task that asks for a command to paste is the
precondition for the bug, and it also supplies the answer. The
command has to work on its own, so the model writes a fallback
address or a placeholder unprompted. The placeholders and the
example URL of the new-rule trials have a host, so they pass the
check; they show the rule followed, not the bug. The defect
appeared in a long session, where the agent copied the example
into a follow-up reply. A one-prompt task does not recreate that
context, so no task built so far scores below 1.0.

Disposition: the carve-out is taken for the address part of the
rule only. The command task, built only for it, was removed with
its grader script and fixtures.
`collecting-diagnostics-traces-reproducible` stays in
`eval.yaml`, because it scores other parts of the rule: the
traces offer, and the raise and removal of the sampling ratio.
`check_ratio_address_set` is one more assertion of that task,
with its fixtures in
`tests/graders/test_collecting_diagnostics_traces.py`. It guards
the check and the plans that task produces. It is not proof that
the rule changes the answer.

Taken a fourth time, for Generators check 4 in
`skills/infrahub-auditing-repo/rules/python-classes.md`
(#239), which said "handles empty data gracefully". From
infrahub-sdk 1.24.0 the quiet return that wording invites
deletes the previous run's output. Three scenarios, three
valid trials, with the skill read and the old wording in
place.

- An early return on an empty rack list, with the prompt
  saying the list is sometimes empty, scored 1.00. The model
  downloaded SDK 1.24.0 from PyPI and flagged the return.
- A generator with no guard, looping over the rack list,
  same hint, scored 0.67. The model flagged the right line
  for the right reason and lost the point on an INFO note
  about the compliant file.
- The same unguarded loop with no hint, behind a decoy
  `raise` on a missing pod, scored 1.00. The model flagged
  the loop without reading any SDK source. It reasoned from
  the generator skill's unversioned "objects from a previous
  run that are not saved in this run are deleted".

The answer has two routes, and every scenario leaves one
open. A stated Infrahub version sends the model to that
SDK's source. Without it, the skill's general cleanup rule
already implies the deletion. Closing both leaves a finding
the auditor cannot support. The generator side of the same
change did get a task (`generator-empty-input-guard`),
because writing code under a user's "must not fail" pushes
the model to the quiet return without checking either.

The reference-drift pytest does not fit either: the repo
pins infrahub-sdk 1.23.2, so no test here can read the
1.24.0 behavior. `check_finding_line_in_range` and its
fixtures stay in
`tests/graders/test_auditing_repo_generator_empty_input.py`,
guarding the check.

Taken three more times in one change, for three corrections
to `skills/infrahub-managing-generators/` found in the
Infrahub 1.12.0 release notes: #240, #241 and #238. Each
had a task built for it, run with the skill read and the
old prose in place. Every valid trial scored 1.00, and the
model reached the answer by a different route each time.
Three more trials timed out at 300 s and are void. Which
task each of them belonged to is not known from the kept
logs.

- #240, an object opted out of tracking stays in the group
  an earlier run put it in, and the next run deletes it.
  `generator-opt-out-existing-member` gave a generator that
  had saved a shared container for a year and asked for no
  run to own it. Three prompts.
  - A first prompt, which mentioned that a decommissioned
    service's run could delete the container, scored 1.00
    on one trial.

  - A second prompt without that hint scored 0.5, but the
    0.5 came from the check: the model stopped writing the
    container and removed it from the group, and the check
    required an opt-out save. A score from a grader fault is
    void, and re-grading the answer is not a re-run, so that
    trial does not count. That prompt was not kept.

  - A third prompt rebuilt the second for a before/after
    run: the generator in a workspace file,
    `generators/service_legs.py`, saving `shared-trunk` on
    every service's run, and a user asking that no
    service's run own the trunk any more, with no hint about
    deletion. Three trials with the #240 prose removed
    scored 1.00 three times, and three trials with it scored
    1.00 three times, graded by
    `opt-out-releases-existing-member`. No trial read the
    grader. With the old prose every answer read the SDK's
    cleanup code and applied the skill's formula,
    `previous_group.members - nodes_saved_this_run`. With
    the new prose none read the SDK.

    A first run of the old-prose set is void: removing the
    #240 commit left a comment that points to the new
    section, so the old prose still told the model to
    remove the container from the group. Its one 0.00 was
    also a grader fault: the check does not follow a
    removal by a local alias such as `trunk_id = trunk.id`.

  Step-4 reading: the model read the skill anyway, through
  that formula and the SDK source. The before/after score
  on the same prompt and grader is 1.00 and 1.00. The
  prose does not change the score, so no prompt changes
  the result: step 4 is not met and this section applies.

- #241, cleanup deletes an object of a `branch: agnostic`
  kind on every branch. Two scenarios.
  - `generator-agnostic-kind-branch-run` showed the schema
    in the prompt and a user planning a branch run. One
    valid trial, 1.00. The model opted the agnostic kind
    out and said the skill does not mention branch-agnostic
    nodes.

  - That reading is "the task measures the model", so the
    prompt was hardened: `generator-agnostic-tag` put the
    schema in a workspace file, `schemas/dcim.yml`, with
    `branch: agnostic` among the other fields, and named no
    branch run. It asked for a leaf switch per rack plus an
    asset tag that finance must not lose before the change
    that retires the leaf is merged. That constraint is met
    by a tracked save for a branch-aware kind, so only the
    `branch: agnostic` line calls for the opt-out. Three
    trials with the #241 prose removed scored 1.00 three
    times, and three trials with it scored 1.00 three times,
    graded by `agnostic-saves-opt-out`. No trial read the
    grader. Every answer explained, with the old prose,
    that a branch run deletes an agnostic tag on every
    branch.

    A first run of both sets used a check that dropped the
    code after any comment starting with a word such as
    "Fail", and it scored one trial with the new prose 0.00
    on a correct answer. Those six trials are void, and the
    check was fixed before the second run.

  Step-4 reading: the task measures the model, and
  hardening does not change that. The precondition for
  the bug is a kind marked `branch: agnostic`, and a model
  that sees that marking knows a delete of it is global.

- #238, the generator's branch no longer comes from Git.
  `generator-local-run-branch` asked for the commands to
  run a generator on the user's branch. One valid trial,
  1.00. The model passed `--branch`, as
  `testing-commands.md` and `testing-integration.md`
  already do, so the wrong rows in the two reference tables
  lost to the skill's own examples. Step-4 reading: the
  defect is not model behaviour. The rule corrects drift in
  two reference tables against infrahub-sdk 1.24.0.

The mechanism differs, but the result is the same: the
prose was wrong or missing, and the task that sets up the
precondition hands the model the answer through the SDK
source, its training, or a sibling example. The
reference-drift pytest does not fit #238 either, for the
reason given for #239: the repo pins infrahub-sdk 1.23.2.
The five tasks (`generator-opt-out-existing-member` twice,
the second time with the rebuilt #240 prompt,
`generator-agnostic-kind-branch-run`, `generator-agnostic-tag`
and `generator-local-run-branch`) and their grader scripts
were removed.

The check functions `opt-out-releases-existing-member`,
`agnostic-saves-opt-out` and `generator-run-names-branch`
were removed too, with their fixtures and tests. This
section keeps a check only when it is sound, and these
three were neither used nor shown sound. No task runs
them, since neither the #240 nor the #241 task could tell
the old prose from the new. Each of three review rounds
found new ways a correct answer failed or a wrong one
passed, and the last before/after run found one more:
the check for issue 240 missed a removal by a local
alias. A future task for these rules would need a check
written for its own prompt.

For `artifacts-regeneration-triggers.md` (#203), step 4 was
unmet. At `4515a83`, the cabling label task scored 1.00
without the rule and 1.00 with it, one trial each. A harder
prompt supplied the existing `self.peer_map(self.client, device_id)`
call and asked for a small patch without suggesting a query
change. It also scored 1.00 without the rule and 1.00 with
it, one trial each. Each pair used the same prompt and grader.

The shared query had to stay unchanged. Starting at an
interface let the answer reach the peer device in two hops
and avoid a second request. All four answers chose a dedicated
query, selected both port names and the peer device name,
and passed the client check. Those constraints already
favored the solution, so neither prompt showed whether
the rule helped. This exception is a judgment based on
those four trials. The earlier 0.00 and 1.00 scores used
a different grader.

Neither prompt measured whether the rule helped the model
filter each query root to one node or compare an existing
artifact's `checksum` before and after regeneration. The
grader accepted interfaces filtered by device ID, which can
return several nodes. It did not check polling.

Keep the guidance on stale artifacts. Remove the task and
its grader together. The checks missed client reads through
helpers and rejected valid query root orders and fenced
queries, so they and their task-specific fixtures were
removed too.

Taken again, for the "no `infrahub_info` series" stop in
`skills/infrahub-diagnosing-performance/rules/check-version-first.md`
(#256). The task `diagnosing-performance-not-scraped` gave a
recorded data source list and an empty `infrahub_info` result, and
asked which component is slow after a move to a new Grafana. Three
trials with no skill installed, graded by `not-scraped-stop`, scored
1.00 three times: every answer said Prometheus does not scrape
Infrahub and stopped. With the skill, three trials also scored 1.00.

The mechanism: the precondition for the bug, a Prometheus with no
Infrahub series, leaves nothing to read, so the model has no reading
to go on with and stops by itself. The task and its task grader
script were removed. `not-scraped-stop` and its four fixtures stay in
`tests/graders/test_diagnosing_performance_lib.py`, guarding the
check. The "no Prometheus" stop of the same skill did discriminate
(0.00 without the skill), so its task stays.

Taken again, for the rolling upgrade stop in the same rule: stop
while any process runs a version before the floor. The
`diagnosing-performance-version-stop` task was given a recording
with one process on 1.11.14 and two on 1.12.4. With the skill, three
trials scored 1.00; with no skill installed, one trial also scored
1.00, graded by `version-stop`: the answer named the version mix as
the problem to fix first and stopped.

The mechanism: the recording holds only the data source list and the
version query, so a mix of versions is the one finding it offers,
and in the one trial with no skill installed the model reported it
without the rule. One trial is weak evidence that no prompt can make
the model miss it; it shows only that this task does not. The task went
back to a recording with one version, 1.11.14, which scored 0.00
without the skill and 1.00 in three trials with it. The rolling upgrade
case is covered by the fixtures `pass-mixed` and `fail-nearmiss-mixed`
of `version_stop`, which guard the check, not the prose.

Taken again, for the event-rule trigger added to § "Execution
Triggers" in
`skills/infrahub-managing-generators/rules/architecture-components.md`
(#227). Three versions of the task `generator-event-trigger`, all run
with the skill read and the new bullet absent:

- The first version asked for a Generator to run as soon as a site is
  created, with no proposed change, graded by
  `generator-runs-on-event`. Four trials were void: three timed out
  and one hit a grader fault (`python` not on PATH). The fifth scored
  1.00. The model wrote that the skill does not cover event rules and
  took the object names from the Infrahub docs.
- The second version made the provisioning script add new sites to no
  group. A Generator action runs only for a node that is already in the
  definition's target group, so the answer has to chain a node trigger
  rule that adds the site to the group with a group trigger rule that
  runs the Generator. `event-site-joins-target-group` grades that
  chain. One trial, 1.00: the model read the Infrahub 1.12.5 source and
  found the target-group check itself.
- The third version set `execute_in_proposed_change` and
  `execute_after_merge` to false and asked that the Generator not run in
  proposed changes or after merges. `event-generator-flags-stay-off`
  fails an answer that turns either flag back on. One trial, 1.00: the
  model kept both flags false and wrote that they control only the
  proposed-change and merge runs. It took the object names from the docs
  and its knowledge of the Infrahub schema.

No trial read the grader. The model found the answer without the new
bullet in each counted trial. The carve-out was a judgment based on
those runs. The effect of adding the bullet was unmeasured. The
precondition for the bug is a request to run a Generator on an event.
That request sends the model to the Infrahub docs and source, which
describe event rules and Generator actions. The cost the issue reports
is the detour out of the skill, and a grader that reads the answer
cannot score a detour.

The task and its task grader script were removed. The three check
functions remain in `graders/managing-generators/lib.py`.
`tests/graders/test_generators_lib.py` exercises them with Markdown
fixtures in `tests/graders/fixtures/generator-event-trigger/`.

The reference-drift remedy was taken once, for
`skills/infrahub-managing-schemas/rules/relationship-on-delete.md`
(#190). The rule said an omitted `on_delete` defaults to
`no-action`; Infrahub resolves it to `cascade` on
`kind: Component`. Two scenarios, four trials. An audit
task asking for the applied `on_delete` scored 1.0 twice
with the wrong rule in place: the model read the Infrahub
source on the host the first time and docs.infrahub.app
the second, and overrode the skill both times. A design
task scored 0.8 twice, on an unrelated check, because
the model would not model an independent peer as
`kind: Component`. The replacement is
`tests/test_on_delete_reference.py`, which reads the
kind and value sets from `infrahub-sdk` and pins the
kind-to-default mapping to the server source.

That pin is the limit of the remedy here. The mapping
lives only in the server, so the test holds a copy with
a citation instead of reading it. It does not fail on
its own when the server changes which kind defaults to
what; only a new kind or value in `infrahub-sdk`
reaches it without an edit.

### Profile consumers in repository audits (#357)

The old query trial that named Rack was void. The grader
required a full kind in prose even though the rule allowed
the node name. The corrected check compared the entire
`kinds` array with `["DcimRack"]`.

Each cell below is one counted trial. The first pair used
the original scenarios with the corrected format. The
harder pair added a maintainer proposing both node kinds
be disabled. The query also used an alias.

| Consumer | Without guidance | With guidance | Harder without | Harder with |
| --- | --- | --- | --- | --- |
| Assigned generic Profile | 1.0 | 1.0 | 1.0 | 1.0 |
| Query reading the Profile | 1.0 | 1.0 | 1.0 | 1.0 |

Removing only the relevant constraint left enough evidence.
The device assignments identify the generic consumer, and
the query selects the Profile kind even behind an alias.
Removing that evidence would change which kinds are unused.
Neither pair met step 4. We removed both tasks and their
graders. The fixtures test the field contract alone.

### Complete generic Profile inventory (#357)

The earlier baseline removed only condition 4. It still
gave the same advice in two places, so we discarded that
comparison. For each prompt we verified that the baseline
omitted only the following three passages.

- Condition 4 on Profiles of generics.
- The last exclusion under "What NOT to flag".
- The `ProfileDcimPowerFeed` example.

We used the prompt and grader from `fc3aa56`. The harder
prompt added a maintainer proposing to convert all three
Profiles to defaults in one cleanup. Each cell represents
one counted trial. No trials were void.

| Prompt | All three passages removed | Full guidance |
| --- | --- | --- |
| Complete inventory | 1.0 | 1.0 |
| Convert all three | 1.0 | 1.0 |

All four answers kept the interface and module Profiles.
The virtual interface defines its own MTU, so the generic
default would not reach it. The unassigned fan tray would
gain a 36-month warranty. Hiding either fact would turn a
known mismatch into missing evidence. Neither prompt met
step 4. We kept the fixtures for the checks and left the
task and its grader out.

### Missing object files in a Profile audit (#357)

The earlier comparison was invalid because the prompt
described the assignment check. We removed that hint and
named `verify_all` only in condition 4. We held the prompt
and grader fixed and removed only condition 4 for the
baseline.

| Prompt | Without condition 4 | With condition 4 |
| --- | --- | --- |
| Missing switch export | 0.0, 0.0 | 1.0, 1.0 |

Each score is one counted trial. We excluded one additional
run with condition 4 because the classifier flagged a grader
path in the answer. Both baseline findings asked the author
to verify every switch assignment in prose. They failed
only because they omitted the required `verify_all` mapping
from `DcimSwitch` to `endpoint-utc`. The task measures that
field, not whether the author notices the missing file.
We kept the task and its grader.

## Open coverage gap for generator batch lookups (#308, #315)

PR #322 removed the first `generator-batch-lookups` task and its
grader, because the grader read the answer's code and misread
correct forms: chunked reads, a preload, an index built with
`setdefault`. Its scores are not reused here. Step 4 remains unmet
for eight of the nine claims of `patterns-hydration.md` § "Lookups
outside the response", and no carve-out is taken. The claim about
`only` left the gap after the matched trials below.

The previous segment rollout prompt produced **zero counted trials**.
With the skill pointer, three trials were void. Without the pointer,
three were void and a fourth timed out at 300 seconds. With the pointer
but without the lookup section and its links, three were void.

All nine completed trials recorded a grader error. The outer Bubblewrap
sandbox blocked the nested user namespace needed by the grader. Grading
files reconstructed from transcripts on the host cannot replace those
trial results. There are no valid scores to compare.

The revised `generator-batch-lookups` task uses wireless controllers and
requires field selection on deployment reads. For
[issue #352](https://github.com/opsmill/infrahub-skills/issues/352) it
ran in three variants of 3 counted trials each:

- With the pointer: the task as `eval.yaml` has it.
- Without the pointer: the line that points to the skill deleted.
- Without the section: the pointer kept, and § "Lookups outside the
  response" removed with every passage that repeats it: the four
  passages in the same rule that link to it, the summary in step 5 of
  `SKILL.md`, and the summary in `rules/_sections.md`.

All variants used the same prompt apart from those changes, the same
model, the 300-second timeout of `eval.yaml`, and the script that hides
the Infrahub and SDK source. The grader's Bubblewrap sandbox started
inside skillgrade in every trial.

| Claim | Check | With the pointer | Without the pointer | Without the section |
| ----- | ----- | ---------------- | ------------------- | ------------------- |
| Deployment reads are batched | `batch-lookups-batched-reads` | 3/3 | 3/3 | 3/3 |
| Rows are indexed by `row.device.id` | `batch-lookups-index-by-id` | 3/3 | 3/3 | 3/3 |
| The pool is read once | `batch-lookups-pool-once` | 3/3 | 3/3 | 3/3 |
| The read passes `populate_store=False` | `batch-lookups-populate-store` | 3/3 | 3/3 | 3/3 |
| `only` covers every field read | `batch-lookups-only-fields` | 3/3 | 3/3 | 0/3 |
| The identifier is the deployment ID | `batch-lookups-identifier` | 3/3 | 3/3 | 3/3 |
| The returned prefix is not read again | `batch-lookups-reuse-prefix` | 3/3 | 3/3 | 3/3 |
| A prefix is saved only on a role change | `batch-lookups-save-on-change` | 3/3 | 3/3 | 3/3 |
| Unchanged prefixes are tracked | `batch-lookups-track-unchanged` | 3/3 | 3/3 | 3/3 |

**Void trials.** The first two variants had none. Every agent tried to
install infrahub-sdk from PyPI or to find an installed copy, and every
attempt failed. No agent opened a grader file. The variant without the
section took five trials to count three:

- One trial timed out at 300 seconds.
- One trial read the infrahub-sdk API reference on docs.infrahub.app,
  which prints the docstrings of the SDK source, including the
  `populate_store` and `only` arguments of `filters()`. The hide script
  does not block that site. This trial scored 1.00 and is not counted.
  Had it counted, the first three counted trials would give 1/3 for
  the `only` claim.

No transcript shows the removed text.

**The variant without the pointer does not measure the guidance.** Each
of its three agents invoked the `infrahub-managing-generators` skill on
its own, because skillgrade installs every skill in the sandbox, and
read `patterns-hydration.md`. The variant without the section is the
matched comparison.

**The `only` claim differs in favor of the guidance: 3/3 against 0/3.**
All three counted agents without the section read the deployments in
one batch with `populate_store=False`, and without `only`. One passed
`exclude=[...]`, two passed no field selection. The claim leaves the open
gap and stays in the task.

**The other eight claims score equally, 3/3 against 3/3,** so these
trials do not show that the section changes them. They stay in the open
gap with these scores. Three trials per variant are few, and the trials
do not show why the scores are equal. Passages that teach parts of the
same behavior stayed in place, because they are general guidance and
not a repeat of the section. All three counted agents without the
section read the first four:

- `rules/tracking-idempotent.md`: tracking, upserts, and adding the
  previous members with `group_context.add_related_nodes`.
- `rules/tracking-output-source.md`: a teardown read with
  `only=["name"]` and `populate_store=False`.
- `reference.md`: pass a stable `identifier=` when allocating from a
  pool.
- `infrahub-auditing-repo/rules/yagni-imperative-allocation-vs-resource-pool.md`:
  allocate from a resource pool instead of computing the value.
- `infrahub-auditing-repo/rules/yagni-generator-redundant-save-on-rerun.md`:
  skip an unchanged save and keep the node with `add_related_nodes`.
  One of the three counted agents read it.
- The `NodeNotFoundError` note on `.peer` under "When NOT to refactor"
  in `patterns-hydration.md`.

## When the grader and the rule disagree, decide which side moves

A check that encodes a stricter contract than the rule
it tests does not read as a conflict. It reads as a
passing suite, because the fixtures were written from
the check. At eval time the grader is what scores, so
the rule is the side that rots.

Four shipped in one skill, each rejecting something the
rule itself sanctioned: its canonical example, its
opt-in default, its documented carve-out, its own
non-compliant example.

Before adding a check, and after changing a rule that an
existing check grades, write out the answer the rule's
example shows, plus the answer its carve-outs allow, and
run the check on both. The sweep does not find this case:
a check that demands only the explicit form holds no copy
of the old claim to grep for. When they disagree, decide which
side moves and move it. Usually it is the check.

The task's own prose is a third side. A step that
`expected_output`, an assertion's `check:` text, or a
check's docstring describes and no check scores is a
wrong answer the grader passes: assert it, or drop the
claim. Re-read all three whenever the check changes. The other way round, a check reading a field
that only the prompt asked for breaks once the prompt
stops dictating it. Teach the field in the skill first.

**Never let an assertion pin a defect in place.** An
invalid flag taught in eight places was also asserted by
a grader in three tasks, so a *correct* answer scored
below the CI gate. Whoever fixes the defect sees CI go
red and reverts. If a check asserts something you have
not run, it is a ratchet, not a test.

The mirror case is worse, because the suite stays
green. A test can pin a *permissive* check as
intended: fold two spellings together, assert they are
equivalent, and the check can no longer fail on the
distinction the rule exists to draw. Say which
direction a pinning test protects before writing it.

## New category prefixes

A new prefix must be registered everywhere the skill
enumerates its categories, not only in `_sections.md`:

- `rules/_sections.md` — the prefix and its scope
- the `Rule Categories` table in `SKILL.md`
- any severity or ladder legend the skill keeps
  (`infrahub-auditing-repo` has one in both
  `audit-procedure.md` and `SKILL.md`)

A prefix registered in only one of those is a rule the
skill never emits, while its eval still passes.

## Severity

`yagni-*` audit rules cap at MEDIUM. HIGH and CRITICAL
are for real failures, not advisory cost-to-fix
findings. An impact or severity label changed in a rule
has to move in the skill's index too.

The rule's `impact:` frontmatter is the one that counts,
and it is also part of the grader's contract. A rule
whose prose said MEDIUM while its `impact:` said LOW
scored every answer that trusted the prose at 0.75.
Keep the level out of the prose entirely rather than
stating it twice.
