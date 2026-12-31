---
name: test-driving-skill-changes
description: >-
  Writes the failing test for an analysed or grilled skill change, and proves it
  fails, before any fix is written. Chooses the test surface from the defect
  class: an eval.yaml task plus a grader check for guidance, a pytest for
  grader and script defects.
  Follow the workflow in the body; the description does not summarize it. TRIGGER when: a .skill-change-<key>.md handoff
  file exists and the failing test has not been written yet; you are at the
  second step of the skill-change pipeline. DO NOT TRIGGER when: no handoff
  file exists, use analyzing-skill-bugs or grilling-skill-features first; the
  failing test exists and you are implementing the fix, use
  implementing-skill-changes; you are writing tests for a shipped Infrahub
  artifact rather than for this repository.
argument-hint: <key> [pr]
compatibility: >-
  Requires this repository checked out with a clean working tree. `gh` and a
  GitHub remote are needed only for the `pr` path. `skillgrade` is needed for
  the red run on guidance-class changes.
user-invocable: true
metadata:
  internal: true
  pipeline: "skill-change (stage 2 of 3: analyze or grill, then test-drive, then implement)"
  version: 0.1.0
  author: OpsMill
---

# Skill change test-writer

## User Input

```text
$ARGUMENTS
```

## Your role

Write the failing test and nothing else. No fix, no prose edit to the skill
under change. The test is the thing the next stage has to make pass. If you
find yourself editing a rule, a grader's logic beyond the new check, or a
skill's prose, stop: that work belongs to `implementing-skill-changes`.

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

Parse `$ARGUMENTS` for `<key>` and an optional `pr` flag, case-insensitive,
anywhere in the arguments, setting `OPEN_PR`.

Read `.skill-change-<key>.md`. Missing file: tell the user to run
`analyzing-skill-bugs` or `grilling-skill-features` first, and stop. Missing
any field required by
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md):
name the field and stop. Guessing a field forward writes a test against a
diagnosis nobody confirmed.

## Step 0: Branch

Take `BRANCH` from the handoff's `Branch` field. Re-deriving a slug here
drifts from the name the entrance stage recorded, and the later stages would
then be working on a different branch.

```bash
git status --porcelain | grep -q . && { echo "Working tree is dirty. Commit or stash first."; exit 1; }
DEFAULT_BRANCH=$(git symbolic-ref refs/remotes/origin/HEAD 2>/dev/null | sed 's@^refs/remotes/origin/@@')
[ -z "$DEFAULT_BRANCH" ] && DEFAULT_BRANCH=$(git remote show origin 2>/dev/null | sed -n 's/.*HEAD branch: //p')
[ "$DEFAULT_BRANCH" = "(unknown)" ] && DEFAULT_BRANCH=""
DEFAULT_BRANCH=${DEFAULT_BRANCH:-main}
BRANCH="<the Branch field from .skill-change-<key>.md>"
git fetch origin "$DEFAULT_BRANCH"
git fetch origin "$BRANCH" 2>/dev/null || true
git checkout "$BRANCH" || git checkout -b "$BRANCH" "origin/$DEFAULT_BRANCH"
```

Fetching `$BRANCH` first is what lets a re-run pick up work pushed from
another machine or another worktree, instead of quietly branching off the
default branch and losing the failing test already committed there.

The first `git checkout` keeps its error visible on purpose. This repository
is routinely checked out as a git worktree, and a branch already checked out
elsewhere fails with "already used by worktree at ...", which is the message
you need rather than the misleading "already exists" from the fallback.

No refspec reconciliation: this repository is small and is not shallow cloned.

## Route on defect class

Read `Defect class` from the handoff file: `guidance` follows
[## Guidance class](#guidance-class) below; `grader` and `script` follow
[## Grader and script classes](#grader-and-script-classes).

## Guidance class

For provisional guidance, confirm the brief contains the prompts and
rubric scores for each verified claim. Reuse or write and register the
check as in steps 1 to 3. Commit all four fixtures as pytest cases.
Run `uv run --group test pytest tests/graders/test_<skill>_lib.py`.
Require both compliant cases to pass and both violations to be rejected.

After the fixtures pass, while the rule is still absent, rerun every
`Probe` prompt unchanged. For each claim, create a temporary task in
`eval.yaml` and a temporary task grader that scores only that claim's
current check. Run `uv run skillgrade --eval=<temporary task> --trials=5`.
Discard grader reads, errors and incomplete trials. Apply the retry
limit in step 7. Count every valid result, including failures.
Remove the temporary tasks and graders on every exit, before committing.

| Stage | Result | Action |
| --- | --- | --- |
| Four fixtures | Any unexpected result | Stop and fix the check or fixtures |
| Temporary check trials | Any valid score below 1.0 | Return for scored guidance |
| Temporary check trials | Missing, invalid or stale evidence | Stop and rerun |
| Temporary check trials | Five valid 1.0 scores per prompt for every claim | Verify the exception |

If a prompt exposes the gap, return it for a revised scored brief and
approval. Never retry a valid failure away. If valid evidence cannot
be obtained, return for scored guidance. Repeat affected trials if the
check changes. Only on verification, append each claim, prompt, check
version, valid trial count and individual check scores to `Test plan`.
Run step 9 and go to Close out.

For scored guidance:

1. Read [`../../../dev/guides/adding-a-rule.md`](../../../dev/guides/adding-a-rule.md)
   §§2 to 5 and [`../../../dev/guidelines/graders.md`](../../../dev/guidelines/graders.md).
   Both describe the shape a guidance-class test has to take.

2. Read [`../../../dev/guidelines/minimum-change.md`](../../../dev/guidelines/minimum-change.md)
   for the ladder, then answer two coverage questions before writing anything
   new:
   - **Can an existing grader check assert it?** Reuse the function in
     `graders/<skill>/lib.py` and add its name to an existing task's `CHECKS`
     list. Write a new check only when none observes the required
     result.
   - **Can it ride an existing eval task?** Add the assertion to a task whose
     prompt already produces the scenario. A new task costs trials times model
     runs on every regression sweep, forever.

3. Write the check in `graders/<skill>/lib.py` and register it in `CHECKS`.
   Follow [the observation rules](../../../dev/guidelines/graders.md#choose-what-the-check-observes)
   to choose a sandbox effect, a whole value or a syntax check.

4. Write `graders/<skill>/check_<task>.py`, bundling the new assertion with
   related baseline checks so the task also catches regressions in
   neighbouring rules.

5. Add the `eval.yaml` task. Keep `trials: 3` in the file: that is the value
   the weekly regression suite runs against. Every local run in this skill
   still passes `--trials=1` on the command line, because a local check only
   needs one failing trial to prove the point, not a statistically reliable
   rate. The file value and the local flag are different on purpose.

6. Run the [four fixtures](#four-fixtures). Before review, have a
   model write 5 to 10 answers from the prompt and proposed rule. Grade
   them, read every failure and turn each wrongly rejected answer into a
   passing test. After fixing the check, repeat this step.

7. Run the red run: `uv run skillgrade --eval=<task> --trials=1` against the
   branch with the skill read normally and the new rule still absent. Start
   it through `uv run`: a bare `skillgrade` on a host without `python` fails
   every grader with `python: command not found`, as
   `dev/guides/running-evals.md` § "Running Evals Locally" explains. This is the
   failing test, and nothing before it is one. The fixtures prove the grader
   discriminates across four files you wrote by hand, which is not the
   repository as it stands scoring below 1.0. Require a score below 1.0 here.
   A score of 1.0 means the model already produces the wanted behavior
   without the rule, so the rule may be redundant: escalate, do not record it
   as a pass. Run it with the Infrahub and SDK source hidden, the way
   `dev/guides/running-evals.md` § "Prove the task discriminates" shows,
   because an agent that reads that source scores 1.0 without the rule.
   Before reading the score, run `void_trials.py` on the result file, as that
   section says: a trial that read the grader or the Infrahub or SDK source,
   or gave no answer because the agent failed to run (for example, a login or
   rate-limit error), is void at any score. Record it as `void: <reason>` and
   re-run it, up to the re-run limit that section sets. Record how many
   trials were void, per reason, in the handoff file. The discrimination proof, the same task run with the skill
   unread, belongs to `implementing-skill-changes`: while the rule is absent
   the task scores below 1.0 whether the skill is read or not, so running it
   here proves nothing.

   Keep the results of every red run, and record each run in the handoff.
   skillgrade deletes the trial directory after grading, answer file
   included, and by default writes its results JSON under `$TMPDIR`, where
   the next run or a reboot can remove it. Pass `--output` so the results
   JSON lands next to the handoff file:

   ```bash
   uv run skillgrade --eval=<task> --trials=1 --output=.skill-change-<key>-evidence/red-<n>
   ```

   `<n>` counts the red runs, so a re-run after a void trial does not
   overwrite the first one. skillgrade writes the file to
   `<output>/<repository directory name>/results/<task>_<timestamp>.json`.
   If a run already wrote its results somewhere else, copy that results JSON
   into `.skill-change-<key>-evidence/red-<n>/` and record the command as it
   ran. Then add one entry per run to the handoff's `### Eval evidence`
   section, in the shape
   [`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
   gives: the run kind, the exact command, the path of the kept results
   JSON, the score, and the grader output copied from the results JSON in a
   fenced block. Mark the trial `void: <reason>` if the agent failed to run,
   read the grader, timed out or hit a grader fault. Record the full entry
   even when someone asks for the score alone: the score cannot explain a failure once the
   trial directory is gone.

8. Add the four fixtures as accept and reject parameter cases in
   `tests/graders/test_<skill>_lib.py`, as the `grader` class does. Then run
   `uv run python scripts/sync-evals.py` and commit `eval.yaml`, the
   regenerated `evaluations/*.json`, the grader files, and that test together. The
   `evals-sync` job in CI regenerates them and fails the pull request on any
   diff, so skipping this turns into a red build rather than silent drift.

9. Lint and run `uv run invoke test`.

## Four fixtures

Hand-craft four fixtures and run the grader on each. What each fixture is, and
why the second and fourth are the ones that find bugs, is written once in
[`../../../dev/guides/adding-a-rule.md`](../../../dev/guides/adding-a-rule.md)
§ "Verify the Grader Both Ways". Read it there rather than working from memory.

Require both compliant answers to score 1.0 and each violation to score
below 0.8 on the whole task.

```bash
REPO=$(git rev-parse --show-toplevel)
mkdir -p /tmp/skill-fixtures/{pass,pass-variant,fail,fail-nearmiss}
# write the artifact under test (output.yml, or the file the grader reads) in each
for d in pass pass-variant fail fail-nearmiss; do
  echo "--- $d"
  (cd /tmp/skill-fixtures/$d && uv run --project "$REPO" python "$REPO/graders/<skill>/check_<task>.py")
done
```

The `/tmp` run is for iterating. What protects the check from the next
refactor is the same four fixtures committed under `tests/graders/` (step 8).

If the near miss scores 1.0, the check grades vocabulary, not substance:
rewrite it before continuing. Check the failure message too, and confirm it
names the assertion that actually broke. A check that cannot fail is worse
than no check, because it reports the rule as covered forever.

## Grader and script classes

Write a failing pytest under `tests/graders/` or `tests/scripts/`. For drift
defects, the test asserts the behavior of the `scripts/check-*.py` that does
not exist yet, or exists but does not catch the drift. Run it with:

```bash
uv run --group test pytest tests/<path> -k <name> -v
```

It must fail, and fail for the reason the handoff's `Test plan` states,
rather than on an import error or a typo in the test itself. Commit the test.

On the `grader` class the four fixtures in
[## Four fixtures](#four-fixtures) are the pytest's parameter cases: the same
compliant, compliant variant, violating, and near-miss artifacts, asserted
directly against the check function instead of through a `skillgrade` run.

On the `script` class, give every condition the gate decides on a case of its
own: each allowlist key accepted and an unknown value rejected, each conjunct
of an exemption broken on its own, each input shape it parses, and an empty
input rejected. Assert the exact list of findings, not that
some finding contains a substring, so a wrong or duplicated finding fails too.
The separate four-fixture run and the red run do not apply here; the pytest is
the whole test.

Record the failing pytest in the handoff's `### Eval evidence` section as a
`red` entry: the pytest command and its failure line, in place of a results
JSON, which a pytest does not write.

## Close out

Except for verified unscorable guidance, close out only once the red run, the fixture run, or the pytest, whichever the
defect class produced, has actually confirmed the failure, and the handoff's
`### Eval evidence` section records it. See `## Hard gate` below before
pushing anything. Never commit the `.skill-change-<key>-evidence/` directory:
`.gitignore` excludes it, like the handoff file.

With `OPEN_PR`, push and open a draft PR whose body carries
`AGENT_EVAL_COMPLETE`, reusing an existing PR for the branch rather than
opening a duplicate:

```bash
BRANCH="<the Branch field from .skill-change-<key>.md>"
git push -u origin "$BRANCH"
PR=$(gh pr list --head "$BRANCH" --json number --jq '.[0].number')
if [ -z "$PR" ]; then
  gh pr create --draft --title "<type>(<scope>): <title>" \
    --body "$(printf '%s\n\n%s\n' '<one paragraph on the defect or design, linking the issue>' 'AGENT_EVAL_COMPLETE')"
else
  BODY=$(gh pr view "$PR" --json body --jq .body)
  printf '%s' "$BODY" | grep -q 'AGENT_EVAL_COMPLETE' \
    || gh pr edit "$PR" --body "$(printf '%s\n\n%s\n' "$BODY" 'AGENT_EVAL_COMPLETE')"
fi
```

Both halves stamp the marker. An earlier version only stamped it on the create
path, so a branch that already had a pull request, from a re-run or one opened
by hand, reached `implementing-skill-changes` with no marker and hit its hard
stop with no way out: re-running this stage took the same reuse path and still
did not stamp it. The `grep -q` guard keeps a second run from appending it
twice.

When the handoff's `Assumptions` section is not `none`, the pull request body
lists every assumption, so reviewers see each value the brief took from an
existing rule rather than from the user. On the create path, put the list
after the paragraph. On the reuse path, check the body for it, and add it
above the marker when it is missing.

Without `OPEN_PR`, push the branch and report its name.

## Hard gate

For features, follow the [feature evidence](../skill-pipeline-common/handoff-format.md#feature-evidence) table.
For verified unscorable guidance, quote the four passing pytest cases
and record per-claim evidence in the
[exceptions record](../../../dev/knowledges/rule-test-exceptions.md).
Link the entry in the PR or local report. This replaces the failing test only
for that exception. A perfect red run alone never qualifies.

Otherwise, never hand off without a failing test. Scored guidance requires
the red run of step 7,
scoring below 1.0 with the skill read and the rule absent, quoted with its
score, alongside the fixture run. Grader and script: the failing pytest,
quoted with its failure message.
For changes requiring a failing test, check the red entry against the
[evidence requirements](../skill-pipeline-common/handoff-format.md#eval-evidence) for the defect class.
For scored guidance, also verify that the results JSON exists under
`.skill-change-<key>-evidence/` and that the entry copies its grader output.

## Escalation

Stop and report rather than guessing forward, when:

- the handoff file is missing or is missing a required field
- a required red entry is missing or fails the
  [evidence requirements](../skill-pipeline-common/handoff-format.md#eval-evidence) for its class
- the working tree is dirty and cannot be cleaned safely
- a required failing test cannot be made to fail against the current code
- the red run scores 1.0, meaning the model already produces the wanted
  behavior without the rule and the rule may be redundant
- three red-run trials in a row, counted across runs, are void for any reason, the re-run limit in
  `dev/guides/running-evals.md` § "Prove the task discriminates"

## Common mistakes

| Mistake | Why it breaks the pipeline |
| --- | --- |
| Writing the fix in this stage | The next stage has nothing left to implement, and no failing test proves it needed to |
| Substring matching in the check | Passes an answer that mentions the trap and fails one worded differently |
| Skipping the near-miss fixture | The check ships grading vocabulary instead of substance, and nobody notices |
| Treating the fixture run as the failing test | Four files you wrote by hand are not the repository scoring below 1.0 |
| Recording the red run's score alone | The trial directory is gone after grading, so nobody can explain the score later; the kept results JSON and the copied grader output can |
| Committing `eval.yaml` without the regenerated `evaluations/*.json` | The `evals-sync` job regenerates them and fails the pull request on any diff |
| Adding a new task where an existing one would carry the assertion | Every task costs trials times model runs on every regression sweep, forever |

## Boundaries

Follow the repository-wide boundaries in
[`../../../AGENTS.md`](../../../AGENTS.md) § Boundaries.
