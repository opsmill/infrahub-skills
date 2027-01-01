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

3. A check in `graders/<skill>/lib.py`, registered in
   `CHECKS`. [Choose what it observes](graders.md#choose-what-the-check-observes)
   before writing it.

4. A task block in `eval.yaml` whose prompt naturally
   exercises the rule, run with the instruction's
   `Read the skill at ...` line **deleted**, not
   commented out, since `instruction:` is a block
   scalar and a `#` leaves the pointer in the prompt.
   Restore the line before step 7. Without it
   `sync-evals.py` drops the task and
   `test_task_skill_path_exists` fails.

   Follow [the discrimination procedure](../guides/running-evals.md#writing-good-eval-prompts)
   for void trials, retries and what to do at each score.
   A grader fault voids the trial even if it returned a
   score. Re-grading the answer is not a re-run.

   If the model read the skill anyway, compare scores
   before and after the change on the same prompt and
   grader. Equal scores leave step 4 unmet. Follow
   [When no task can score the rule](#when-no-task-can-score-the-rule).

5. A task grader at `graders/<skill>/check_<task>.py`.
   Commit at least [four fixtures](graders.md#verify-both-directions)
   under `tests/graders/`. Run them through that script.
   Copying its check list into a test misses wiring errors.

   - Write out the `expected_output` as an answer. Verify
     it passes in every format the prompt allows.
   - Break each requirement of the `instruction`,
     `expected_output`, assertion text and rule, one at
     a time. Each violation must bring the whole task
     below 0.8.
   - Remove each check and each exemption in turn.
     A committed test must fail on each removal.

   The step 4 exception drops the task and its grader
   together. Only the task's `run:` line calls the script.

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
Name the mechanism from what the scenarios share.
Vary incidental details to rule them out as causes.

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
- Record each claim and its evidence in the
  [exceptions record](../knowledges/rule-test-exceptions.md).
  Link to the entry from the pull request and explain
  why step 4 could not be met.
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

Step 4 remains unmet for generator batch lookups ([issue #352](https://github.com/opsmill/infrahub-skills/issues/352)). No exception applies.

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
