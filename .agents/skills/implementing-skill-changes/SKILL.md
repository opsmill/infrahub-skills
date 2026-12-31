---
name: implementing-skill-changes
description: >-
  Implements the fix for a skill change whose failing test already exists, runs
  the repository's gates, sweeps the layers the change contradicts, has
  independent reviewers read the diff, and pushes the branch, updating the
  pull request when one exists.
  Follow the workflow in the body; the description does not summarize it. TRIGGER when: a .skill-change-<key>.md handoff file and
  a failing test both exist and you are ready to make the test pass; you are at
  the final step of the skill-change pipeline. DO NOT TRIGGER when: no failing
  test exists yet, use test-driving-skill-changes; no analysis or design brief
  exists, use analyzing-skill-bugs or grilling-skill-features; you are changing
  Infrahub the product rather than this repository's guidance.
argument-hint: <key>
compatibility: >-
  Requires this repository checked out on the pipeline branch. `gh` and a GitHub
  remote are needed only for the PR path. `skillgrade` is needed for the
  targeted eval run and the discrimination proof on guidance-class changes.
  Node.js with `npm`, and network access for `npm ci`, are needed to build the
  docs when the change adds a new skill.
user-invocable: true
metadata:
  internal: true
  pipeline: "skill-change (stage 3 of 3: analyze or grill, then test-drive, then implement)"
  version: 0.1.0
  author: OpsMill
---

# Skill change implementer

## User Input

```text
$ARGUMENTS
```

## Your role

Make the failing test pass by fixing what the analysis or design brief says is
wrong, not by editing the test until it stops complaining. The test is the
validation criterion the prior stage proved fails; the handoff's root cause or
design brief is what drives the fix. Those are not the same thing, and
collapsing them, by weakening a grader check or patching whatever the test
happens to touch, is the failure this stage exists to prevent.

## Tool usage

- Use the `Read` tool to read files and the `Glob` tool to find them, rather
  than `cat`, `find`, or `ls -R`.
- Use the `Grep` tool when you are searching the tree yourself. That covers
  exploration, not the commands this pipeline prints: where this skill or a
  file it links gives a literal `grep`, `head`, or `tail`, run it as given.
  The sweep and the ground-truth reads are those commands.
- Reserve Bash for git, `gh`, the snippets this skill gives you, and anything
  else that needs a shell.
- Shell state does not persist across separate Bash calls. Variables and `cd`
  are gone by the next call, so re-derive or restate anything a later snippet
  needs.

## Input and setup

Parse `$ARGUMENTS` for `<key>`, then read `.skill-change-<key>.md` and take
`BRANCH` from its `Branch` field. Re-deriving the branch name here drifts from
the name the entrance stage recorded, which is why the handoff carries it.

```bash
BRANCH="<the Branch field from .skill-change-<key>.md>"
gh pr list --head "$BRANCH" --json number,body,headRefName --jq '.[0]'
```

Two guards, both hard stops, checked in this order before anything else runs:

- The body does not contain `AGENT_EVAL_COMPLETE`: the failing-test stage
  never ran. Tell the user to run `test-driving-skill-changes` first, and
  stop.
- The body already contains `AGENT_IMPL_COMPLETE`: this stage already ran
  against this change. Say so, and stop.

For provisional guidance, require the test stage's check results in
`Test plan` before editing, with or without a PR. Verify five valid
1.0 scores for every prompt and claim against the current check.
Rubric scores alone cannot qualify. Rerun the four check cases.
Stop if the rule is already present, the check or evidence has changed,
or any case fails. In local mode this replaces the failing-test guard
below. Keep the PR marker guards whenever a PR exists.

No PR found for `$BRANCH`: proceed in local mode instead of failing closed.
Skip the two body guards, since there is no PR body to read; verify instead
that the failing test the prior stage wrote still exists, and run it before
touching anything else. Say plainly that no PR was found.

If that test already passes, stop: say the fix appears to have already been
applied on this branch, and do not proceed. A PR carries `AGENT_IMPL_COMPLETE`
as its idempotency guard against a second run; local mode has no PR body to
check, so a test that is already green is the only equivalent signal
available, and it means the same thing.

Back to the handoff file. Missing file: stop and say so, since this stage has
nothing to implement without it. Pull `Minimum change rung`, `Rule path`,
`Eval task`, `Sweep terms`, `Do NOT`, and `Defect class`. Read the prior
stage's test. For verified unscorable guidance also read `Probe`,
`Grader` and `Test plan`.

## Implement

State the reasoning before editing anything: name the file, the change, and
why it addresses the diagnosis rather than the symptom the test happens to
touch.

Respect the recorded `Minimum change rung`. Rung 3 or lower: refuse to add a
new rule file, and say which rung blocked it. A stage that quietly upgrades
the change defeats the ladder the earlier stages already climbed.

Then branch on `Defect class`:

- `guidance`: write or edit the rule at the handoff's `Rule path`,
  `skills/<skill>/rules/<category>-<concern>.md`. Link it from `SKILL.md` at
  the workflow step that needs it, saying when to read it, because a rule
  reachable only from `_sections.md` gets read after the mistake, which is the
  same as not writing it down. A new category prefix also touches
  `_sections.md`, the `Rule Categories` table, and any ladder or severity
  legend the skill keeps.
- `grader`: fix the check function in `graders/<skill>/lib.py`, or the eval
  task, so it asserts what the handoff's `Test plan` describes.
- `script`: fix the bundled script, or write the `scripts/check-*.py` the test
  demands.

The handoff's `Do NOT` list names artifacts the minimum-change rung already
ruled out. Treat it as binding, not as a suggestion to reconsider.

## Registration

Only when the change adds a new skill: wire every surface listed in
[`../../../dev/guidelines/skill-registration.md`](../../../dev/guidelines/skill-registration.md),
and write the skills-reference page in the shape that file gives. Link the
table rather than restating it here; a second copy is the exact drift the
guideline warns about. It comes before Verify so that `uv run invoke lint`
and the docs build there run against the wired surfaces: lint fails a skill
missing from any surface it checks, and the scenarios and pair tables are
yours to judge. In your report, name each surface you added to and what
you added: the check's output only names the surfaces a skill is missing
from.

## Verify

Use the [feature evidence](../skill-pipeline-common/handoff-format.md#feature-evidence) table for features.
For verified unscorable guidance, rerun the four check cases after
editing. Confirm the rule matches the verified claims and update the
[exceptions record](../../../dev/knowledges/rule-test-exceptions.md)
with the trial evidence. Link the entry in the PR or local report. Skip both
skillgrade runs. Report that the prose's effect remains unmeasured.
Keep all other gates.

```bash
uv run skillgrade --eval=<task> --trials=1 --output=.skill-change-<key>-evidence/green-<n>   # scored guidance only, must score 1.0
uv run invoke test
uv run invoke lint
if ! uv run python scripts/sync-evals.py; then
  echo "GATE FAILED: sync-evals.py exited non-zero; the diff below means nothing"
elif git diff --quiet -- evaluations/; then
  echo "evals in sync"
else
  echo "STALE: evaluations/ regenerated, commit the result"
  git diff --stat -- evaluations/
fi
```

When the change adds a new skill, also build the docs. It runs with
`onBrokenLinks: 'throw'`, and `uv run invoke lint` does not run it:

```bash
(cd docs && npm ci && npm run build)
```

Then, for scored guidance only, prove the task measures the skill rather than the
model. The green run above scored 1.0 with the skill read. Delete the task's
`Read the skill at ...` line and run the same task again. Delete, not comment:
`instruction:` is a block scalar, so a `#` leaves the pointer in the prompt.

```bash
uv run skillgrade --eval=<task> --trials=1 --output=.skill-change-<key>-evidence/discrimination-<n>   # skill unread, expect below 1.0
# then restore the line
```

Run both the green run and this one with the Infrahub and SDK source hidden,
and run `void_trials.py` on each result file before reading its score, as
`dev/guides/running-evals.md` § "Prove the task discriminates" shows. A trial
that read the grader or that source, or gave no answer, is void at any score.
Record how many trials were void, per reason, in the pull request body. On a
trial that counts, below 1.0 and the proof lands. A 1.0 does not mean the task
is broken: the line is a pointer and the sandbox still ships the skill, so read
the three readings in `dev/guides/running-evals.md` and report which one this
is rather than hardening a prompt that was never the problem. This proof only carries
signal now that the rule exists, which is why
`test-driving-skill-changes` leaves it to this stage: with the rule absent the
task scores below 1.0 either way.

Record the green run and the discrimination run in the handoff's
`### Eval evidence` section, next to the red run that
`test-driving-skill-changes` recorded, one entry per run in the shape
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
§ "Eval evidence" gives: the run kind, the exact command, the path of the
kept results JSON, the score, and the grader output copied from that file.
`<n>` counts the runs of that kind, so a re-run keeps the earlier results.
Mark a run `void: <reason>` if the agent failed to run (such as a login or
rate-limit error), read the grader, timed out or hit a grader fault.
Exclude it from the proof regardless of score.
For the `grader` and `script` classes, record the passing
pytest command and its result line as the `green` entry.

Escalate to `--trials=3` only when a single run is ambiguous, and say why in
the report. Never report an interrupted or timed-out `skillgrade` run as a
pass; an interruption is not evidence of anything.

## Sweep

For every term in the handoff's `Sweep terms`, run the sweep command in
[`../../../dev/guides/adding-a-rule.md`](../../../dev/guides/adding-a-rule.md)
§6, then read every rule the changed one links to and every rule linking to it.

Skip `evaluations/`, which `sync-evals.py` regenerates from `eval.yaml`. Fix
every hit, and delete what the change makes wrong. An impact or severity label
bumped in a rule has to move in the skill's index too, or the index now
disagrees with the rule it indexes.

Then update every surface the handoff's `Docs impact` field names. Those pages
describe behavior this change just altered, so leaving them is worse than
having written nothing: a reader trusts a stale page and search finds it.
[`../../../dev/guidelines/skill-registration.md`](../../../dev/guidelines/skill-registration.md)
§ "When behavior changes" lists what goes stale and when. A `Docs impact` of
`none` needs no edit, and the report says so rather than passing over it in
silence.

## Changelog

```bash
uv run towncrier create -c "<one sentence describing the change>" <issue>.<type>.md
# With no issue number, use a descriptive slug prefixed with +:
uv run towncrier create -c "<one sentence>" +<slug>.<type>.md
```

Apply the matching `changes/*` label to the PR; it drives the version bump.
Never edit `CHANGELOG.md` by hand and never run `towncrier build`. Pick
`<type>` with the rule in `AGENTS.md` § Changelog.

## Scope check

Read `git diff` against the base branch. Nothing unrelated widened, and no
file changed that the handoff did not name. A fix that grew past the
handoff's `Target` needs a fresh diagnosis, not a bigger commit.

When the handoff names an issue, first read its `Alignment with the issue`
section if present. Run the check in
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
§ "Checking alignment with the issue" on the diff and report the result at
close out. Fix any difference introduced by your own diff. After each fix,
run Verify and Sweep again, then repeat the scope check on the revised diff.

For a difference inherited from the root cause or brief, check whether the
approved handoff lists that same difference with a `Kept because` reason. If so, copy the
entry and its reason into the report and continue. Otherwise, stop and name
the entrance stage to run again, `analyzing-skill-bugs` or
`grilling-skill-features`.

## Independent review

The gates in Verify prove that the test passes. They do not prove that the
change is right: a wrong claim in a rule, or a grader check weakened to make
the test pass, goes through every gate. Before close-out, have the diff read
by reviewers who did not write it.

Commit the changes under review first, including new files. Leave the
handoff file and eval workspaces untracked.

Start one reviewer per lens below, in parallel, each with a clean context:
the reviewer gets no history from this session. Give each one the handoff
file and the diff against the base branch, working tree included
(`git diff --merge-base "origin/$DEFAULT_BRANCH"`, with
`DEFAULT_BRANCH` derived as in
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)),
and nothing else. A reviewer returns findings only and changes no file.

- **`content`**: every claim about Infrahub, checked against the source at
  the version in the handoff's `Ground truth` field, as
  [`../skill-pipeline-common/ground-truth.md`](../skill-pipeline-common/ground-truth.md)
  describes. With `Ground truth: n/a`, the diff must make no such claim.
- **`graders`**: no grader check weakened, no fixture dropped, and no eval
  prompt loosened, compared with the base branch. A check that parsed the
  answer and now matches its text is weakened.
- **`docs`**: every surface in the handoff's `Docs impact` field updated,
  and every link to and from the changed skill still true.
- **`wording`**: the new text against the rest of the skill,
  [`../../../dev/guidelines/skill-authoring.md`](../../../dev/guidelines/skill-authoring.md),
  and
  [`../../../dev/knowledges/skill-writing-guide.md`](../../../dev/knowledges/skill-writing-guide.md).

When no tool can start a subagent, run the four lenses in turn in this
session, each from the handoff file and the diff alone, and say so where the
findings are recorded.

Each finding names its lens, a severity, the file, and what is wrong. A
wrong claim, a weakened check, a dropped fixture, a loosened eval prompt,
and a stale surface are `high`; the rest are `low`. Fix every high-severity
finding, then rerun each Verify gate the fix affects. A high-severity
finding you cannot fix is `deferred`. Record its reason and stop after
publishing the findings below, before Close out.

Record the findings under a `## Review findings` heading, one per line, each
with its lens, severity, file, what is wrong, and status: `fixed`, or
`deferred` with a one-line reason. With no findings, the heading holds the
line `none`.

```markdown
## Review findings

- graders: high: graders/<skill>/lib.py: `<check>` matches text instead of parsing the YAML: fixed
- wording: low: skills/<skill>/rules/<rule>.md: the title repeats the heading: deferred, the other rules do the same
```

Commit any review fixes after rerunning the affected gates.
Write the section to `/tmp/review-findings.md`. With a PR, add it to the
body after pushing the branch, even if a high finding remains open. Replace
any earlier findings section and keep the other sections intact:

```bash
BRANCH="<the Branch field from .skill-change-<key>.md>"
PR_NUMBER=$(gh pr list --head "$BRANCH" --json number --jq '.[0].number')
git push -u origin "$BRANCH" || exit 1
gh pr view "$PR_NUMBER" --json body --jq .body > /tmp/current-"$PR_NUMBER".md || exit 1
awk '
  /^##?[[:space:]]/ { skip = /^## Review findings[[:space:]]*$/ }
  skip { next }
  /^[[:space:]]*$/ { blanks++; next }
  { while (blanks > 0) { print ""; blanks-- } print }
' /tmp/current-"$PR_NUMBER".md > /tmp/pr-body-"$PR_NUMBER".md || exit 1
printf '\n%s\n' "$(cat /tmp/review-findings.md)" >> /tmp/pr-body-"$PR_NUMBER".md || exit 1
gh pr edit "$PR_NUMBER" --body-file /tmp/pr-body-"$PR_NUMBER".md
```

In local mode, put the section in your report instead.

## Close out

Close out only after Verify, Sweep and Scope check pass, Independent
review has left no high-severity finding open, and the handoff
meets the applicable red and green [evidence requirements](../skill-pipeline-common/handoff-format.md#eval-evidence)
for its defect class. Never commit the `.skill-change-<key>-evidence/`
directory.

In local mode there is no PR body to update, so push the branch, report its
name, and say plainly that the change still needs a pull request opened. Do
not run `gh pr edit`: `PR_NUMBER` is empty by construction on this path, and
this skill never opens the PR itself.

With a PR, the branch is already pushed. Append `AGENT_IMPL_COMPLETE`:

```bash
BRANCH="<the Branch field from .skill-change-<key>.md>"
PR_NUMBER=$(gh pr list --head "$BRANCH" --json number --jq '.[0].number')
gh pr view "$PR_NUMBER" --json body --jq .body > /tmp/pr-body-"$PR_NUMBER".md
printf '\n\nAGENT_IMPL_COMPLETE\n' >> /tmp/pr-body-"$PR_NUMBER".md
gh pr edit "$PR_NUMBER" --body-file /tmp/pr-body-"$PR_NUMBER".md
```

`--body` replaces the whole body, so the marker has to be appended to the
body that is already there. Reading it back first is what keeps the stage's
own `AGENT_EVAL_COMPLETE` gate — and the description — from being
overwritten.

Report what ran and what it printed for every gate in Verify, and point to
the `### Eval evidence` entries for the skillgrade runs. Then offer a
full `uv run skillgrade --smoke` run as an opt-in the user can decline; never run it
automatically.

## Escalation

Stop and report rather than guessing forward, when:

- the handoff file is missing or missing a required field
- the PR body is missing `AGENT_EVAL_COMPLETE`
- the PR body already contains `AGENT_IMPL_COMPLETE`
- local mode, and a required failing test already passes before the fix
- the fix the diagnosis calls for needs an artifact the recorded rung forbids
- the handoff lacks a required red or green entry under the
  [evidence requirements](../skill-pipeline-common/handoff-format.md#eval-evidence) for its class
- the targeted eval will not reach 1.0 after reasonable rewording
- the discrimination run scores 1.0 with the skill unread and none of the
  readings in `dev/guides/running-evals.md` accounts for it
- three discrimination trials in a row, counted across runs, are void for any reason, the re-run limit in
  `dev/guides/running-evals.md` § "Prove the task discriminates"
- a gate fails for a reason outside the handoff's scope

## Common mistakes

| Mistake | Why it breaks the pipeline |
| --- | --- |
| Weakening the grader instead of fixing the cause | The test passes, but the defect the handoff diagnosed is still there |
| Adding a rule file when the rung said edit an existing one | Splits one concern across two files and pays a second grader and eval forever |
| Linking the rule only from `_sections.md` | The rule is read after the mistake, which is the same as not writing it down |
| Skipping the discrimination proof | An unread run scoring 1.0 is unexplained until one of the readings in `dev/guides/running-evals.md` accounts for it |
| Skipping the sweep | An old claim the change makes wrong survives next to the new one |
| Closing out on green gates without the independent review | A wrong claim or a weakened check passes every gate and reaches the human reviewers |
| Committing `eval.yaml` without the regenerated JSON | `evaluations/*.json` silently diverges from the source it was built from |
| Editing `CHANGELOG.md` by hand | Bypasses the fragment system that assembles the release notes |
| Claiming a timed-out eval run passed | An interruption is not a score; the next reader trusts a result that never happened |

## Boundaries

Follow the repository-wide boundaries in [`../../../AGENTS.md`](../../../AGENTS.md) § Boundaries.
