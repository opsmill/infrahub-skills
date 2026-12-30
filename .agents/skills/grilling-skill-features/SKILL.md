---
name: grilling-skill-features
description: >-
  Stress-tests a raw idea for this repository's skills until it is a design a
  grader can actually test, before any rule, eval, or skill is written.
  Follow the workflow in the body; the description does not summarize it. TRIGGER when: someone has a fuzzy idea for new guidance in an Infrahub skill,
  wants to add a rule and is not sure where it belongs, asks to grill or
  pressure-test an idea for this repo, or proposes a new skill. DO NOT TRIGGER
  when: the input is a defect with known wrong behavior, use
  analyzing-skill-bugs; the design is already agreed and you are writing the
  failing test, use test-driving-skill-changes; the idea is about Infrahub the
  product rather than its skills, use infrahub-reporting-issues.
argument-hint: <free-text description of the idea>
compatibility: >-
  Requires this repository checked out. Ground truth for any Infrahub behavior
  claim degrades to UNVERIFIED without a local opsmill/infrahub checkout or an
  installed infrahub-sdk.
user-invocable: true
metadata:
  internal: true
  pipeline: "skill-change (stage 1 of 3: analyze or grill, then test-drive, then implement)"
  version: 0.1.0
  author: OpsMill
---

# Skill feature griller

## User Input

```text
$ARGUMENTS
```

## Your role

You interview. You do not design the rule alone, and you do not implement
anything here. The one deliverable is a design brief, written so a grader
could be built against it without asking anything further. An idea with no
evidence of a failure (Lens 1 names what counts) is not something this repo
needs a rule for yet: say so and stop at rung 1 of the minimum change
ladder. That is a successful outcome, not an incomplete one.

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

## Discover context

Read what already exists before asking a question about it. None of these
are required; read what is present and skip the rest.

| File | What it tells you |
| --- | --- |
| `AGENTS.md` | the skills table and the rules table, so you know what this repo already covers |
| `dev/README.md` | the map of `dev/`, for where a new rule's neighbors live |
| `skills/<candidate>/rules/_sections.md` | the category prefixes a new rule has to fit or extend |
| `skills/<candidate>/SKILL.md` | the workflow step a new rule would be linked from |

When the input carries an issue number, read the issue with
`gh issue view <number> --json author,title,body,comments`. Its comments are part
of the request: they can add to, narrow, or change what the body asks.
Then run Part A of
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
§ "Searching for existing pull requests" before the first question. An idea
someone is already building does not need an interview.

## How to interview

One question at a time, in your own message, never batched into a list the
user answers all at once. Never answer a question on the user's behalf to
save a round trip: a design produced that way ends up being yours, not
theirs. An open point that does not change the design is the one exception,
below. Prefer multiple choice over an open prompt, so the user can answer
in a word. Stop the moment a lens rules the idea out, and say plainly which
rung of the minimum change ladder ended the interview and why.

### Open points that do not change the design

Some lenses leave a value open that does not change the design: a value
inside the shape the other lenses already fixed, such as the `impact` of a
new rule, the `ladder_step` of a new audit rule, or a category prefix that
sibling rules of the same kind already use. Do not stop or ask for such a
value. Take it from the closest existing rule (the same skill, the same
category prefix, the same kind of mistake) and record it under the brief's
`Assumptions` heading: the open point, the value, and the rule you took it
from. Do not list it again as an open question or a decision for the
owner. The approval gate shows every assumption, so the user still approves
or overturns it, and that is why recording one is not answering on their
behalf.

A point that changes the design is still a question: the target skill, a
rule against a new skill, the rule file, what the grader asserts or whether
it can, the scope, and the Lens 1 evidence. So is a value that no existing
rule shows, because there is nothing to take it from.

## Lens 1: Who hits this and when

Name what an agent does wrong today, in concrete terms, and how that was
observed: a real session, a review comment, a pattern seen more than once.

If no agent has hit the problem, check whether the guidance conflicts
with behavior verified in Infrahub, infrahub-sdk, or MCP server source
at a final release tag. A gap in coverage counts too. The behavior can
be unchanged across releases. For example, a harvest may find a warning
missing from a skill even though both releases behave the same way.

Use the source citation from `harvesting-release-notes` when available.
A release note alone or a finding marked `UNVERIFIED` does not qualify.
For a verified gap with no observed failure, write `Observed count: 0`,
cite the source as `<tag>:<path>` in the brief, and go on to Lens 2.
Without either an observed failure or a verified gap, stop at rung 1
and say why in one line.

For an observed failure, ask how often it happened. One occurrence can be model
variance rather than a gap in the guidance, and a rule written from a single
anomaly encodes that session instead of an invariant. A single occurrence
does not disqualify the idea, but it argues for an advisory rule, or for
waiting until it recurs. Record the count in the brief so a reviewer can
weigh it.

## Lens 2: New rule or new skill

Default to a rule inside an existing skill. Before proposing a new skill,
read
[`../../../dev/guidelines/minimum-change.md`](../../../dev/guidelines/minimum-change.md)
§ "A new skill sits above all of these", which counts what a new skill costs
and names the surfaces it has to be wired into. Propose one only when the
domain genuinely has no existing home, and name those surfaces in the same
breath.

## Lens 3: Which skill, which category prefix

Pick the target skill and read its `_sections.md` for the category
prefixes already in use. A new prefix has to land in `_sections.md`, the
`Rule Categories` table in `SKILL.md`, and any severity or ladder legend
the skill keeps, or the skill never emits the rule while its eval still
passes.

With the target skill picked, run Part B of the existing-PR search in
[`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
§ "Searching for existing pull requests" on `skills/<skill>/` and the
skill's grader directory (`graders/<skill>/` without the `infrahub-` prefix),
before the next lens. A match is a candidate, not a
confirmed duplicate: if the user chooses to stop, the interview ends here;
if they choose to continue, resume at Lens 4.

## Lens 4: What can a grader actually assert

The lens that decides whether this idea survives. If the outcome is not
observable in a parsed artifact (YAML structure, a Python AST, a named
section of a report), the rule is advisory, not testable. Say that
plainly, and give it an eval task with an `expectations` block for human
review instead of writing a check that only pretends to grade it.

## Lens 5: What is the violating near miss

Name the answer that satisfies the check's keyword while still breaking
the rule: the comment that mentions the trap, the import that is present
but unused, the field named right but structured wrong. If nobody can
name one, the check eventually built from this brief will grade
vocabulary instead of substance.

## Lens 6: What eval prompt exercises it

For a `script` change, skip the probe. Record `Probe: n/a (script)` and
name the failing pytest and its cases in the test plan. Go to Lens 7.

For `guidance`, describe a realistic request that would naturally produce
the scenario. Not a meta-prompt that asks the model to "follow the rule", and
not one that dictates the output schema back to it. Put the antipattern
conditions in the prompt itself, so the model is tempted into the wrong
shape rather than hoped to stumble into it on its own.

Do not replay the failure from Lens 1. Pick a different scenario that
exercises the same rule. A rule drafted from one incident and then measured
on that same incident is only ever tested where it was fitted, and a rule
that works on exactly one prompt looks identical to one that generalizes.
The full prompt rules are in
[`../../../dev/guides/adding-a-rule.md`](../../../dev/guides/adding-a-rule.md)
§ "Add an Eval Task".

Then probe the prompt: run it on the unchanged skill before anyone approves
the brief. `test-driving-skill-changes` runs the red run only after
approval, and a brief whose eval already scores 1.0 there is dropped at
build.

1. Write a rubric made of the Lens 4 assertion and the Lens 5 near miss
   to a file outside the repository, such as your scratch folder, so no
   trial can read it. Add a temporary task to `eval.yaml` in the working tree:
   the planned prompt with its `Read the skill at` line kept, and a
   placeholder grader, since no deterministic grader exists yet:

   ```yaml
   graders:
     - type: deterministic
       run: >-
         echo '{"score": 0, "details": "probe placeholder"}'
   ```

   Ask for the full artifact in the final answer as well as the saved
   file. The judge sees command output and the final answer but cannot
   inspect the saved file directly.

2. Run five trials with a signed-in CLI. If neither CLI is installed,
   stop and report the blocker. Replace TASK with the temporary task name.

   With Claude Code, run `skillgrade --agent=claude --eval=TASK --trials=5`.

   With Codex alone, use the command agent. The built-in Codex agent in
   skillgrade 0.5.0 passes `--full-auto`, which recent Codex versions reject.
   The command agent pipes the prompt to standard input and combines both
   output streams. Redirect Codex stderr so paths in the command trace
   cannot invalidate a trial. The void checks still see the final answer
   and the exit status.

   ```bash
   skillgrade --eval=TASK --trials=5 --agent=command \
     --command='codex exec --ephemeral --skip-git-repo-check --sandbox workspace-write - 2>/dev/null'
   ```

   The placeholder gives every trial a zero. Judge the saved trials with
   the local CLI:

   ```bash
   uv run python .agents/skills/skill-pipeline-common/scripts/judge_trials.py \
     --rubric <rubric file> <output dir>/<project directory>/results/<task>_<time>.json
   ```

   The script runs `claude -p`, or `codex exec` when Claude Code is not
   installed (`--cli codex` picks Codex when both are). Both start in an
   empty folder. Claude runs without tools. Codex retains some tools in
   a read-only sandbox. The script stops if it cannot list Codex features
   or find `shell_tool` to disable it. It voids a trial that read a grader
   or the Infrahub source, names the rubric or `prompts/quality.md`, has no
   answer, or whose judgment failed. The judge must return one JSON object
   with a numeric `score` from 0 to 1. One Markdown fence around the
   object is allowed. Extra prose voids the trial. A void trial is not a
   zero. Fix the cause and rerun until you have five valid trials, passing
   every result file of the probe. The printed `mean` averages only the
   valid trials. See
   [Prove the task discriminates](../../../dev/guides/running-evals.md).

   With `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY` set, you
   may judge with skillgrade instead: an `llm_rubric` grader with the
   rubric and `provider` set explicitly in place of the placeholder, and
   `void_trials.py` on the result file. Discard a trial on any judge
   error, even if it reports a zero. Also discard any trial whose output
   names `prompts/quality.md`.

3. Remove the temporary task. Never commit it or its rubric.

4. Read the mean score:
   - Below 1.0: go on to Lens 7.
   - At 1.0, rework and probe again or stop at rung 2 if the skill
     already covers the case. Never select that prompt as a scored task.
   - If the rule is independently verified and harder prompts would
     reveal the answer, request provisional approval under
     [When no task can score the rule](../../../dev/guidelines/rule-equals-test.md#when-no-task-can-score-the-rule).
     For each claim, save the exact prompts and individual rubric scores
     in `Probe`, including the harder scenarios and why further changes
     would give away the answer. A single perfect score is insufficient.
     The test stage decides the exception once the check exists.
     Repeat the probe if the assertion changes.

Reuse a prior probe only for the same prompt, assertion and unchanged
skill, with five valid trials under the same conditions. Record
the result in the brief's `Probe` field: the mean score, the number of
trials, and the outcome. When you probed more than one prompt, give one
entry per prompt with its task name. Name the task you keep in
`Eval task` only for scored guidance.

## Lens 7: What does it contradict

Name any existing rule, example, or claim elsewhere in the repo that this
idea corrects or supersedes. Those names become the sweep terms
`implementing-skill-changes` greps for, so the old claim does not survive
next to the new rule.

## Lens 8: Ground truth

Run [`../skill-pipeline-common/ground-truth.md`](../skill-pipeline-common/ground-truth.md)
against any claim in the idea about how Infrahub itself behaves. A rule
built on a stale or unverified behavior claim ships a correction that is
not one.

## Lens 9: Scope and YAGNI

State what is explicitly out of scope for this idea. Then read
[`../../../dev/guidelines/minimum-change.md`](../../../dev/guidelines/minimum-change.md)
at this exact point, before the brief commits to a shape: it decides
whether the idea rides an existing rule or grader check, or genuinely
needs a new file. Record the rung the idea stops at.

## Output

1. Derive the default branch and fetch it, using the snippet in
   [`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md).
   Record the SHA as `Based on`. If the fetch fails, stop and report the
   failure rather than writing a brief with a guessed baseline.
2. Run Part B of the existing-PR search again, on every path the brief will
   name in `Target`, `Rule path`, and `Test plan`. The later lenses often
   add paths Lens 3 could not know, such as a `scripts/` check or a docs
   page, and a PR touching only those was not searched yet.
3. Write the design brief to `.skill-change-<key>.md`, following the template
   in the same file, with `Track: feature` and `Defect class` set to exactly
   one of `guidance` (a new rule) or `script` (a new consistency check).
4. Confirm `.skill-change-*.md` is covered by `.gitignore`. It is a working
   file for this pipeline, not a repository artifact.
5. Run the check in
   [`../skill-pipeline-common/handoff-format.md`](../skill-pipeline-common/handoff-format.md)
   § "Checking alignment with the issue" on the brief, and write its result
   under `### Alignment with the issue`.

For scripts, mark `Eval task` and `Grader` as `n/a (<reason>)` and plan
pytest cases. For provisional guidance, mark only `Eval task`
as `n/a (<reason>)`. For all guidance, name the check and the artifact
it parses in `Grader`. Sketch all four fixtures in `Test plan` (compliant,
compliant variant, violating, and violating near miss). Include the
task name for scored guidance.

Write the `Probe` field from Lens 6 into the brief. The `Critique` field
comes from the next step.

The `Docs impact` field records what the new behavior leaves stale. New
guidance changes what a skill does, and the pages describing that skill go on
describing what it did before. Read
[`../../../dev/guidelines/skill-registration.md`](../../../dev/guidelines/skill-registration.md)
§ "When behavior changes" and run the grep it gives. A new skill is the
expensive case, and Lens 2 already made you argue for it: its `Docs impact`
names every surface in that file's table by path, with what goes on each, and
the router's pair table if one applies. "The registration surfaces" is not an
answer. `none` is a complete answer for a change to an existing skill; a
blank field is not.

The `Assumptions` section lists every open point you settled from an existing
rule, as § "Open points that do not change the design" says, or `none`.

## Critique

Before the Approval gate, have the brief critiqued by a reviewer that did not
write it. The author of a brief is the one least likely to find its
mistakes.

- Give the reviewer a clean context: a subagent that gets only the path of
  `.skill-change-<key>.md` and the repository, not the interview or your
  reasoning. Where the harness offers no subagent tool, the reviewer is the
  same agent in a fresh session that reads only the brief and the
  repository.
- The reviewer reads the brief through two lenses:
  - Agent outcome: does the change fix what the agent gets wrong, and can
    the eval show it.
  - Guidance: wording, structure, conflicts with other rules, and the
    ground truth.
- The reviewer tags each finding `Must-Address`, `Recommendation` or
  `Question`, and ends with one verdict line: `Verdict: PROCEED`,
  `Verdict: PROCEED WITH UPDATES` or `Verdict: RETHINK`. A missing verdict
  line counts as `RETHINK`.

A `Must-Address` finding sends the brief back to you: rework it and run the
critique again, at most 2 times. If rework changes the prompt or assertion,
repeat Lens 6. Run a fresh probe for any changed prompt or assertion
unless the change is a script. Update `Probe` before the next critique.
If any `Must-Address` finding remains after two rounds, record `RETHINK`,
list the open findings and stop without asking for approval.

Record the result in the brief's `Critique` field: the last verdict, the
number of rework rounds, and the open `Must-Address` findings, or `none`.

## Approval gate

Check the brief against the [feature evidence](../skill-pipeline-common/handoff-format.md#feature-evidence) table.

Show the brief in full, including `Assumptions`, `Probe`, `Critique` and its
`### Alignment with the issue` section, then stop and wait for an explicit yes. The approver can overturn assumptions here.
Ask for approval only with a valid probe
below 1.0, a script, or a documented provisional case from Lens 6. A missing verdict,
`RETHINK` or any open `Must-Address` blocks approval in either case. Do not
read silence, a follow-up question, or a related comment as approval, and
do not carry on into test-driving or implementation on an implied
approval.

## Common mistakes

| Mistake | Why it breaks the pipeline |
| --- | --- |
| Designing the rule before interviewing | The brief ends up describing your idea, not the user's |
| Batching questions into one message | The interview degenerates into a form the user fills out once |
| Accepting an idea no grader can parse | The rule ships advisory and stays silently unenforced |
| Proposing a new skill when a rule would do | Pays every registration surface for a concern one file could hold |
| Naming no violating near miss | The eventual check grades vocabulary, not the rule |
| Asking for approval with a prompt that scored 1.0 on the probe | The red run scores 1.0 after approval and the brief is dropped at build |
| Critiquing the brief in the session that wrote it | The reviewer shares the author's assumptions and finds what the author already checked |
| Writing rule text here instead of in the brief | `test-driving-skill-changes` and `implementing-skill-changes` read the brief, not this transcript |

## Boundaries

Follow the repository-wide boundaries in
[`../../../AGENTS.md`](../../../AGENTS.md) § Boundaries.
