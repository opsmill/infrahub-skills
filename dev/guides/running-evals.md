# Running Evaluations

## Overview

Evaluations test that skills produce correct output.
All skills share a single `eval.yaml` at the project
root, with grader scripts organized under `graders/<skill>/`.
Evals are run with [skillgrade](https://github.com/mgechev/skillgrade),
which replaces the previous custom eval runner.

A second consumer of `eval.yaml` exists: the
`/skill-creator` evals workflow reads
`evaluations/*.json`, which is a per-skill JSON
projection of the same task definitions. Those JSON
files are generated, never hand-edited.

## Installation

```bash
npm i -g skillgrade
```

### Grader sandbox requirements

Five graders run the candidate answer in Bubblewrap:
`check-shared-module-stock-image`, `generator-output-source-lineage`,
`generator-batch-lookups`, `common-schema-load-waits-for-sync`, and
`transform-artifact-regen-one-target`. They and their pytest cases need:

- Linux with unprivileged user namespaces enabled
- x86-64 and Debian-style library paths (`/lib/x86_64-linux-gnu`) for the
  shared module, teardown, batch lookup and regeneration graders only
- Bubblewrap at `/usr/bin/bwrap`
- system Python 3 at `/usr/bin/python3` and `libseccomp2` for the
  managing-checks and managing-generators runners
- Bash and jq for the schema-load sync scenarios
- a standalone Python runtime installed by uv for the regeneration runner

On Ubuntu, run `sudo apt-get install bubblewrap jq libseccomp2`.

`graders/common/bwrap_sandbox.py` builds the shared isolation options of
the `bwrap` command, launches the `bwrap` process, and defines
`SandboxUnavailable`. Each grader keeps its own mounts, environment
variables, resource limits, and startup check:

- the managing-checks and managing-generators graders run a known correct
  answer
- the regeneration grader starts its interpreter
- the schema-load sync runner prints a `started` line before the candidate
  answer runs

When the startup check fails, or the `bwrap` process cannot be launched,
the grader raises `SandboxUnavailable` with the error Bubblewrap printed
(or the launch error), and the candidate answer gets no score. After the
startup check passes, a candidate answer that fails, times out, or is
stopped is scored as a failed check.

Tests that need the sandbox call `bwrap_sandbox.require_in_tests`. They
skip when the sandbox cannot start and `CI` is not set. When `CI` is set,
they fail with the startup message, because CI installs the requirements.

## Syncing eval.yaml → evaluations/*.json

After every edit to `eval.yaml` (adding a task,
changing a prompt, tuning trials), regenerate the
JSON projection:

```bash
python scripts/sync-evals.py
```

Commit the regenerated `evaluations/*.json` files
together with the `eval.yaml` change. CI does not
run sync-evals automatically, so missing this step
silently desynchronizes the two formats.

## Running Evals Locally

Run evals from the project root, through `uv run`:

```bash
# Quick smoke test (5 trials) — fastest feedback loop
uv run skillgrade --smoke

# Reliable run (15 trials) — for iterating on a skill
uv run skillgrade --reliable

# Regression run (30 trials) — for pre-release validation
uv run skillgrade --regression
```

skillgrade writes each task's grader command into
`tests/test.sh` and runs it with the `PATH` of the
shell that started skillgrade. Every grader in
`eval.yaml` runs `python graders/...` and imports
pyyaml. `uv run` puts the project's `.venv/bin` first
on `PATH`, so `python` is the project interpreter. A
bare `skillgrade` on a host with only `python3` fails
every grader with `tests/test.sh: line 2: python:
command not found`, and the trial scores 0.00 without
the answer being read. Activating the environment
(`source .venv/bin/activate`) works the same way for a
shell that runs several commands. CI needs neither: it
installs `python` and pyyaml before running skillgrade.

### Presets

| Flag | Trials | Use When |
| ---- | ------ | -------- |
| `--smoke` | 5 | Quick check during active development |
| `--reliable` | 15 | Confirming a fix or improvement |
| `--regression` | 30 | Pre-release or PR gate |

### CI Mode

CI runs each skill with:

```bash
skillgrade --ci --provider=local --threshold=0.8
```

This runs from the project root against the single
`eval.yaml`. It exits non-zero if the pass rate falls
below 0.8, which is what the CI quality gate checks.

## Viewing Results

```bash
# Show results in the terminal
skillgrade preview

# Open results in the browser
skillgrade preview browser
```

skillgrade writes one results JSON per run under
`$TMPDIR/skillgrade/` unless `--output=DIR` names another
directory. The skill-change pipeline passes
`--output=.skill-change-<key>-evidence/<kind>-<n>` so
each red, green and discrimination run keeps its results
next to the handoff file, as
`.agents/skills/skill-pipeline-common/handoff-format.md`
§ "Eval evidence" describes. The trial directory, with
the answer file, is deleted after grading either way.

## eval.yaml Format

A `defaults` block sets the agent, provider, trials,
timeout, and threshold; `tasks` is a flat list of
task blocks that override those per task. Each task
names the skill to load in its own `instruction`,
which is how tasks for different skills coexist in
one file:

```yaml
tasks:
  - name: my-rule-task
    trials: 3
    instruction: |
      Read the skill at skills/<skill>/SKILL.md
      and follow its workflow and rules.

      Task: <realistic prompt that naturally requires
      the rule to be applied>

      Save ONLY the final YAML to: output.yml
    graders:
      - type: deterministic
        run: python graders/<skill>/check_my_rule.py
        weight: 1.0
    expected_output: >-
      <one-paragraph description of correct output>
    expectations:
      - <human-readable expectation 1>
    assertions:
      - name: <assertion-name-from-CHECKS>
        check: <human-readable description>
```

`graders` is what skillgrade scores, by weight.
Under skillgrade, `expected_output`, `expectations`,
and `assertions` document the task for whoever reads
the results and do not fail a run on their own.

They are not inert, though: `scripts/sync-evals.py`
copies all three into `evaluations/<skill>.json`, and
whether the `/skill-creator` runner scores them is
outside this repo. Write them as if they were
graded: objectively verifiable and specific ("Status
uses `kind: Dropdown`", not "the schema is well
designed"), and about what the skill uniquely
provides.

## Writing Grader Scripts

Graders live in `graders/<skill>/` and are
deterministic Python scripts. A task grader reads the
artifact the instruction told the AI to save (usually
`output.yml` in the working directory), calls
`run_checks` from its skill's `lib.py`, and prints
the skillgrade JSON result to stdout:

```python
#!/usr/bin/env python3
"""Grader for the my-rule-task eval."""

from __future__ import annotations
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = ["schema-version", "<assertion-name>"]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.yml"))))
```

The individual assertions live in
`graders/<skill>/lib.py` under a `CHECKS` registry.
Writing one — including how to parse rather than
substring-match the answer, and the four fixtures
that prove it works — is covered in
[adding-a-rule.md](./adding-a-rule.md#2-add-a-grader-check-function).

**Keep graders deterministic.** No LLM grading, no
network calls, no dependence on timing.

**Name the script after what it asserts.** The
filename appears in results, so
`check_dropdown_for_status.py` beats `check1.py`.

## Writing Good Eval Prompts

**Be realistic.** Write the kind of thing an actual
user would type — with specific names, namespaces,
field types, and context. Not "create a schema" but
"Create an Infrahub schema for a VLAN management
system with an id attribute, a name, a status
dropdown, and a role field."

**Cover different complexity levels.** Include:

- A basic scenario that exercises core functionality
- A moderate scenario with relationships and
  cross-references
- An advanced scenario with generics, hierarchies,
  or edge cases

**Include known trouble spots.** If the skill has
rules for common mistakes (e.g., using deprecated
field names, missing bidirectional identifiers), write
eval prompts that would expose these mistakes without
the skill's guidance.

**Don't put the answer in the question.** A prompt
that dictates the output schema, names the fields it
wants back, or tells the AI to "follow the rule" is
answerable without the skill. Keep the prompt at the
abstraction level a real user would type and let the
skill supply the shape.

**Don't reuse the skill's own worked example.**
`examples.md` ships with the skill and the model reads
it on demand, so a task built on the scenario it already
teaches measures retrieval, not transfer: the model
copies the worked answer rather than applying the
pattern to something new. Three tasks
shipped this way. One used a generator identical to
`skills/infrahub-managing-generators/examples.md` §5;
another shared nine domain identifiers
with its rule's example and spelled out the relationship
chain, so a model without the rule would very likely
produce the same traversal.

Pick a different domain and keep the taught example as
the teaching example. The tell that you did not is the
grader: a check hard-coded to the example's literals
(one kind name, one relationship, one concept slug) only
works for that one prompt, and re-wording the task
scores a compliant answer 0. That is
[Overfitting to specific examples](../knowledges/skill-writing-guide.md#overfitting-to-specific-examples)
reaching the grader.

### Prove the task discriminates

Hide the Infrahub and SDK source and check for void
trials on every run, including provisional checks.

Every task's `instruction` opens with a `Read the skill at
skills/<skill>/SKILL.md` line. Delete that line only for
the discrimination run and restore it afterwards. Do not
comment it out: `instruction:` is a literal block
scalar, so a `#` is body text and the model still
receives the pointer.

Deleting it removes the pointer, not the skill.
skillgrade installs every skill it detects into the
sandbox's `.claude/skills/` and `.agents/skills/`, so
the model can still find and read it. skillgrade also
copies the top-level directory of each grader's `run:`
path, so all of `graders/` sits in the sandbox while
the model works, and `tests/test.sh` holds the grader
command.

The local provider, which `eval.yaml` sets for every
task, also gives the agent every read the host user
has. A local Infrahub or infrahub-sdk-python checkout,
or an installed `infrahub` or `infrahub_sdk` package, holds the
answer to most claims a rule makes about Infrahub. An
agent that reads it scores like one that read the rule,
so a red run cannot fail. On Linux, hide every copy
with `bwrap` for the length of the run. The directories
stay unchanged on disk; only the run sees them empty.
This example omits the pointer for the discrimination run.

```bash
HIDE=()
while IFS= read -r d; do HIDE+=(--tmpfs "${d%/backend/infrahub}"); done < <(
  find "$HOME" /usr /opt -xdev \( -name node_modules -o -name .git \) -prune -o -type d \
    \( -name infrahub_sdk -o -name infrahub-sdk-python -o -path '*/backend/infrahub' -o -path '*/site-packages/infrahub' \) \
    -print 2>/dev/null
)
bwrap --dev-bind / / "${HIDE[@]}" uv run skillgrade --eval=<task-name> --trials=1
# then put the line back
```

The `find` hides each whole checkout that holds
`backend/infrahub`, its `.git` included, and each SDK
or Infrahub package directory. Graders do not import
the SDK, so they still run. For other runs, use the same
`bwrap` prefix with the command in the pipeline skill. Without
`bwrap` (on macOS, for example), run on a host or
account that holds no copy. If neither is possible,
run unhidden and say in the report that the run was
not isolated, so the void-trial check below is the
only guard.

Leave the rest of the instruction untouched, since
the task body is what you are testing.

**Check every trial for a void reason before you read
the score.** Run the classifier on the result file
skillgrade writes under `<output dir>/<project directory>/results/`
(`$TMPDIR/skillgrade/<project directory>/results/` without `--output`):

```bash
uv run python .agents/skills/skill-pipeline-common/scripts/void_trials.py <output dir>/<project directory>/results/<task-name>_<time>.json
```

It prints one line per trial, `counted` or
`void (<reason>)`, and a count per reason. It reads the
agent command status, final answer and grader results.
Check the answer for anything the script missed.

- **Grader read.** The answer names the grader's own
  files: a path under `graders/` or the `tests/test*.sh`
  scripts skillgrade writes for the grader. A grader
  score quoted without a path is a grader read too; the
  script does not catch it, so read the answer for one.
- **Source read.** Discard any trial known to have read
  Infrahub or SDK source. The script flags an answer
  that names a path under `backend/infrahub/`, a local
  `opsmill/infrahub` or
  `infrahub-sdk-python` checkout, a path into an
  installed `infrahub` or `infrahub_sdk` package, or a `git show` of
  an Infrahub tag. A repository name alone or an issue reference such as
  `opsmill/infrahub#11952` is not a source read, and
  neither is an SDK import in generated code. With the
  source hidden this should not happen; when it does,
  find the copy the `find` missed and hide it too.
- **No answer.** The agent command failed or timed out, or the answer is missing or blank.
- **Grader error.** The grader returned no result, invalid JSON, or a known API error.
  Also discard a score caused by a grader fault the script cannot detect.

For `rubric-zero`, read the printed details (`rubric_details` in JSON).
A judge can award zero. Count a genuine zero and treat a failed
request as a grader error. The report excludes pending reviews
from both the counted and void totals.

A `grilling-skill-features` probe has no grader yet, so its
task carries a placeholder grader and
`judge_trials.py`, next to `void_trials.py`, judges each trial
against a rubric with the local `claude` or `codex` CLI.
It applies the checks above. For both local and
`llm_rubric` probes, also discard a trial if the answer
names the rubric file or `prompts/quality.md`, or if the
judgment failed, even when it reports zero.
Lens 6 of that skill gives the command.

A path in the task prompt or the named skill is not a
tell: several audit tasks give it a `checks/check_*.py`
file and grade it on naming that file, and some paste a
traceback. A trial that shows a tell is void at any
score, below 1.0 included, and a before/after score
does not rescue it, because the model can read the
grader or the source in both runs. Re-run, and count
trials marked `counted` plus verified rubric zeros. A model
that reads the grader or the source and does not say
so cannot be detected, because skillgrade records only
the model's final text.

Record the counts per reason in the handoff file
(`### Notes for downstream`) and in the pull request
body, next to the score. A run that spent five trials
to get two that count is weaker evidence than its score
alone shows.

Stop re-running when three trials in a row, counted
across runs, are void for any reason, including `no-answer`
and `grader-error`. A single run with three void trials
reaches the limit. Record no score and report the
reasons to the person who owns the change.

On a trial that counts, a score below 1.0 proves the
task discriminates. A 1.0 does not prove the opposite.
It has three readings:

- **The model read the skill anyway.** The tell is an
  answer quoting the rule near-verbatim. The proof is
  inconclusive, not failed.
- **The task measures the model.** The answer is right
  and never reaches for the rule. Harden the prompt, or
  grade something only the rule produces.
- **The defect is not model behaviour.** Where the rule
  corrects drift between our reference and an upstream
  surface, the model answers from training knowledge
  either way. No prompt fixes that: the test surface is
  a pytest under `tests/` asserting our reference
  against that surface both ways. Steps 4 and 5 of
  `rule-equals-test.md` carve out the eval task and
  its task grader together.

When the model read the skill and the proof stays
inconclusive, the usable evidence is the before/after
score on the same prompt and grader.

## Iteration Loop

1. Run evals, review output with `skillgrade preview`
2. Improve the skill (rules, examples, descriptions)
3. Re-run evals and compare pass rates
4. Repeat until satisfied

## Existing Evals

All tasks live in the single root `eval.yaml`; graders
live under `graders/<skill>/`. Rather than restating
the per-skill counts here, where they go stale
silently, read them off the file:

```bash
grep -oE 'skills/infrahub-[a-z-]+/SKILL\.md' eval.yaml |
  sort | uniq -c | sort -rn
```

A skill absent from that output has rules but no
eval coverage, which makes it the highest-value place
to add a task.
