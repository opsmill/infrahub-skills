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

When the input carries an issue number, run Part A of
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

Describe a realistic user request that would naturally produce the
scenario. Not a meta-prompt that asks the model to "follow the rule", and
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

The `Test plan` section must name the eval task, the grader check and the
artifact it parses, and all four fixtures (compliant, compliant variant,
violating, and violating near miss), because `test-driving-skill-changes`
writes them from exactly this section and nothing else. A brief that skips
any of the four hands the next stage nothing to build.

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

## Approval gate

Show the brief in full, `Assumptions` included, then stop and wait for an
explicit yes. The approver overturns an assumption here, before the
failing test is built on it. Do not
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
| Writing rule text here instead of in the brief | `test-driving-skill-changes` and `implementing-skill-changes` read the brief, not this transcript |

## Boundaries

Follow the repository-wide boundaries in
[`../../../AGENTS.md`](../../../AGENTS.md) § Boundaries.
