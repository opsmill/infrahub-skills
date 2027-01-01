# Skill change handoff file

The pipeline hands work between stages with one file per change, at
`<repo root>/.skill-change-<key>.md`. It is never committed. Every stage after
the one that wrote it reads it before doing anything else.

## Deriving the key

With an issue number, the key is `<issue_number>-<short-slug>`. Without one,
it is the slug alone. The slug is a lowercase hyphenated summary, two to five
words. Whichever entrance stage runs first invents the key once, and it is
canonical from then on: later stages read it from this file instead of
re-deriving a slug that would drift from the original.

## Template

````markdown
## Skill change <key>

**Key:** `<key>`
**Branch:** `ai-skill-pipeline-<key>`
**Track:** bug | feature
**Title:** <one line>
**Based on:** `<SHA of origin/<default branch>>`

**Ground truth:** <rung used> | infrahub `<tag>` `<sha>` | sdk `<version>` | UNVERIFIED | n/a
**Defect class:** guidance | grader | script
**Minimum change rung:** <1-6, and one line saying why it stopped there>
**Docs impact:** <surfaces this change leaves stale, or: none>
**Duplicate check:** <each matching PR with the overlapping files and why they are allowed, or the user's choice and reason, or: none found>

**Target:** skills/<skill>/ | graders/<skill>/ | scripts/
**Rule path:** `skills/<skill>/rules/<category>-<concern>.md` (or: none, edits <existing file>)
**Grader:** `<check name in CHECKS>` parsing `<artifact>` (or: reuses `<existing check>`)
**Eval task:** `<task name>` (or: rides `<existing task>`)
**Probe:** <mean score> over <n> trials | outcome: below 1.0 | reworked | stopped (skill already covers it)
**Critique:** Verdict: <PROCEED | PROCEED WITH UPDATES | RETHINK> after <n> rework rounds | open Must-Address: <findings or none>

### Root cause / Design brief

<track specific body>

### Alignment with the issue

<the result of "Checking alignment with the issue" below: one entry per difference, or: none | n/a: no issue>

### Assumptions

<feature track: each open point settled from the closest existing rule, with
its value and that rule; or: none>

### Test plan

<what the failing test asserts, which surface it lives on, and the four fixtures:>

- compliant: <sketch>
- compliant variant: <sketch, refactored the way the check's traversal is vulnerable to>
- violating: <sketch>
- violating near miss: <sketch carrying the check's tokens, bound to the wrong subject>

### Sweep terms

- `<concept word, opposite wording, or a member of a list the fix extends>`

### Do NOT

- <common wrong approach>
- <unnecessary artifact the minimum change ladder rules out>

### Notes for downstream

<edge cases, risks, registration surfaces if a new skill>

### Eval evidence

- run: red | green | discrimination
- command: `<the exact command, for example uv run skillgrade --eval=<task> --trials=1 --output=.skill-change-<key>-evidence/red-1>`
- results: `.skill-change-<key>-evidence/red-1/<repository directory name>/results/<task>_<timestamp>.json`
- score: <the trial's reward>
- void: <reason, only for a void trial>
- grader output, copied from `grader_results[].details` of the results JSON:

  ```text
  <the grader's details line, then one ✓ or ✗ line per check>
  ```
````

## Eval evidence

The entrance stages leave `### Eval evidence` out: no test exists yet.
`test-driving-skill-changes` adds one entry per red run, and
`implementing-skill-changes` one per green run and discrimination run. Each
`skillgrade` run passes `--output=.skill-change-<key>-evidence/<kind>-<n>`,
where `<n>` counts the runs of that kind, so a re-run after a void trial
does not overwrite the first. skillgrade deletes the trial directory, answer
file included, after grading, and writes its results JSON under `$TMPDIR`
unless `--output` says otherwise. The kept results JSON holds the
instruction, the agent's final text, and each check's pass or fail line,
which is what explains a score after the trial is gone. The evidence
directory is never committed.

Except for provisional guidance, require a red entry before handoff and
both red and green before close-out.
Apply the [void reasons](../../../dev/guides/running-evals.md#prove-the-task-discriminates)
to every trial, including provisional guidance. Void entries never count.
Use the row for the defect class.

| Class | Handoff (red) | Close-out (green) |
| --- | --- | --- |
| Provisional guidance | Four passing fixture cases and five valid 1.0 check scores per prompt for each claim, with results paths in `Test plan` | Verify the same trials against the current check and rerun all four cases. Neither red nor green entries are required. |
| Scored `guidance` | Score below 1.0 with the skill read and the rule absent | Score of 1.0 with the skill read and the rule present |
| `grader` or `script` | A failing pytest command and its failure message | The same pytest command and its passing result line |

For pytest runs, omit the results path, score and grader output.

## Required fields

A stage may not proceed past a handoff file missing any of: `Key`, `Branch`,
`Defect class`, `Minimum change rung`, `Docs impact`, `Duplicate check`,
`Sweep terms`, or a non-empty `Test plan`. Find one missing, name it, and stop
there rather than guessing a value forward. `Eval evidence` is not one of
them: only the two later stages need it, at the points
[§ Eval evidence](#eval-evidence) names.

`Docs impact` and `Sweep terms` are both satisfied by `none`, and `Duplicate
check` by `none found`. An entrance that looked and found nothing has
answered; an entrance that never looked has not, and the two are
indistinguishable once the field is blank.

`Probe` and `Critique` belong to the feature track only, where
`grilling-skill-features` writes them before its Approval gate. A bug-track
handoff has neither, and no later stage requires them.

`Ground truth` is satisfied by `n/a` when the defect lives entirely inside this
repository and makes no claim about how Infrahub behaves. That is not the same
as `UNVERIFIED`, which means there was a claim and no rung could check it.

## Feature evidence

| Feature | Probe | Eval task | Grader | Test plan | Test stage | Implementation |
| --- | --- | --- | --- | --- | --- | --- |
| Scored guidance | Trial mean | Task name | Check | Four fixtures | Red eval | Green and unread evals |
| Provisional guidance | Prompts and rubric scores | n/a | Check | Four fixtures | Four cases then check trials | Verified trials and check pytest |
| Script | n/a | n/a | n/a | Pytest cases | Failing pytest | Passing pytest |

Give a reason for each `n/a`. All three routes require critique.
For provisional guidance, the brief supplies each exact prompt and its
five valid rubric scores in `Probe`, plus verification of each claim and
why a harder prompt would reveal the answer. The grader field names the
planned check. Only the test stage can confirm the
[exception](../../../dev/guidelines/rule-equals-test.md#when-no-task-can-score-the-rule).
It appends the check results separately under `Test plan` after the
fixtures pass. Keep the original rubric scores for comparison.

## Deriving the default branch

```bash
DEFAULT_BRANCH=$(git symbolic-ref refs/remotes/origin/HEAD 2>/dev/null | sed 's@^refs/remotes/origin/@@')
[ -z "$DEFAULT_BRANCH" ] && DEFAULT_BRANCH=$(git remote show origin 2>/dev/null | sed -n 's/.*HEAD branch: //p')
[ "$DEFAULT_BRANCH" = "(unknown)" ] && DEFAULT_BRANCH=""
DEFAULT_BRANCH=${DEFAULT_BRANCH:-main}
git fetch origin "$DEFAULT_BRANCH" || { echo "Cannot fetch origin/$DEFAULT_BRANCH"; exit 1; }
git rev-parse "origin/$DEFAULT_BRANCH"
```

Shell state does not persist between separate Bash calls, so re-derive this in
any snippet that needs it.

## Searching for existing pull requests

Before an entrance stage writes a root cause or a design brief, it searches
for a pull request that already covers the change. The pipeline's other PR
lookups, `gh pr list --head "$BRANCH"`, only find a PR on the pipeline's own
branch. A PR opened by hand, by someone else, or by a run with a different
slug is invisible to them, and the same change gets built twice.

The search runs in two parts, because the stage learns its inputs at two
different points:

- **Part A**, at key derivation, when the input carries an issue number. Pass
  `--issue` and no `--target`.
- **Part B**, as soon as the stage has named the files it will change. Pass a
  `--target` for each path prefix (`skills/<skill>/`, `graders/<skill>/`,
  `scripts/<file>`, `.agents/skills/<skill>/`), and keep `--issue` if there
  is one. Grader directories drop the `infrahub-` prefix: the graders for
  `skills/infrahub-managing-menus/` are under `graders/managing-menus/`. A
  target that names no real directory matches nothing, and the search
  reports `none found` without saying why.

Run the search script from the repository root:

```bash
uv run python .agents/skills/skill-pipeline-common/scripts/find_existing_prs.py \
  --issue "<issue number>" --target "<path prefix>" --target "<another path prefix>"
```

`--issue` takes the bare number, `42`, not `#42`. Leave out `--issue` when
there is no issue number, and `--target` when no files are named yet, but
give at least one of them. Write each target in full rather than from a
shell variable set in an earlier Bash call: an empty `--target` fails the
search.

It prints one line per open PR, and per merged PR whose merge commit is not
in `HEAD` yet, that closes the issue, names `#<issue>` in its title or body,
or changes a file under a target. The `matched:` column says what matched:
`issue`, `files`, `files (shared only)`, or `issue` with a file reason. On a
file match, the `files:` column lists the PR's files under the targets.
`files (shared only)` means each of those files is `eval.yaml`,
`tests/test_eval_wiring.py`, or a file under `evaluations/` or `changelog/`,
which nearly every change edits. Closed, unmerged PRs are left out. The
search reads every PR, not the newest page, and the full file list of large
PRs; the script's docstring states exactly what it checks.

No output and exit status 0: record `Duplicate check: none found` and
continue.

`SEARCH FAILED`, or any other non-zero exit status (from `uv`, for
example): nothing was searched. Report the error and stop. The script has
already run a call that failed with a GitHub server error (HTTP 5xx) once
more, so do not run the search again by hand. A shallow checkout also fails
here; run `git fetch --unshallow` and search again. Never record `none
found` for a search that did not run, because the next stage cannot tell
the two apart.

Exit status 0 with output on stdout: sort the matches in two.

Continue on `ai-skill-pipeline-<key>` without asking when every match is one
of these:

- `matched: files (shared only)`;
- `matched: files`, where each file in the `files:` column is a file this
  change does not edit, one of the files the script labels shared, or a
  file that passes the comparison below.

Rule and reference files always stop the stage when both changes edit them.
For every other file both changes edit, skip files the script labels shared
and read the PR diff for the rest. This includes graders, tests, scripts,
`audit-procedure.md`, `SKILL.md` and pages under `docs/docs/skills-reference/`.
Continue if the changes edit different functions or sections. Stop and ask
if they edit the same function or section.

Record one line per match in `Duplicate check`: its number, the files that
overlap, and why the overlap is allowed.

Stop and ask the user when any match names the issue (`issue` in the
`matched:` column), or edits the same rule file, the same reference file,
or the same function or section of a file compared above. List each such
PR with its number, title, branch, state, the `matched:` column and the
overlapping files, and ask the user to choose one of:

- stop the pipeline here;
- continue on that PR's branch instead of `ai-skill-pipeline-<key>`;
- continue on a new branch, with a one-line reason the PR does not duplicate
  this change.

Do not choose for them on these matches. Only the user can tell a PR doing
the same work from one that overlaps with it. A PR merged into a side branch
that later reached the default branch as one squashed commit is also listed
as merged and not in `HEAD`, on every run, because its own merge commit
never lands there; its changes may already be in `HEAD`. Record each PR and
the choice in `Duplicate check`.

## Checking alignment with the issue

Comments on an issue can add to what the issue asks, narrow it, or change
it. A root cause, a brief, or a diff built from the body alone drops what
the comments added, and nobody notices until the owner asks for it again.

Read the issue with its comments in one call:

```bash
gh issue view <number> --json author,title,body,comments
```

Do not use `gh issue view <number> --comments` as the only read. When stdout
is not a terminal, as in an agent's shell, it prints only the comments and
leaves out the title and the body.

Three stages run the same check, each on its own output:

- `analyzing-skill-bugs`, on the root cause, before it shows the analysis.
- `grilling-skill-features`, on the design brief, before the approval gate.
- `implementing-skill-changes`, on the finished diff, at its scope check.

Read the body and every comment. Compare each comment's `author.login`
with the issue's top-level `author.login`. A later comment supersedes an
earlier request only if the logins match and the issue author explicitly
replaces that request. If requests still conflict, ask the issue author
which applies before classifying the difference. Compare the output only with requests that still apply.
List each difference under one of these kinds:

- `missing`: the issue or a comment asks for something the output does not
  cover.
- `added`: the output does something that neither the issue nor a comment
  asks for.
- `changed`: the output does what was asked in a different way, for example
  another command or another file.
- `dropped`: the output removes or leaves out something the issue or a
  comment explicitly keeps or asks to keep.
- `contradicted`: the output says the opposite of what the issue or a
  comment asks.

Each entry names its source: the issue body, or the comment by its position
and its author (`comment 1 by @<login>`). Rewording the issue's text and
adding detail the issue implies are not differences; leave them out. Write
one bullet per entry:

```markdown
- contradicted: <the difference> (source: comment 1 by @<login>). Kept because <reason>.
```

The entrances write the result under `### Alignment with the issue` in the
handoff file, directly after `### Root cause / Design brief`. When the output
matches the issue and its comments, write `none`, so a reader can tell a
check that found nothing from a check that never ran. Without an issue
number, write `n/a: no issue`.

The check only reports. The stage that wrote the output acts on each entry:

- An entrance either changes its root cause or brief to remove the
  difference, or keeps the entry and writes `Kept because <reason>.`
  in it. For example, "Kept because the user ruled patch panels out of
  scope in Lens 9."
- `implementing-skill-changes` fixes a difference in its own diff.
  For a difference inherited from the root cause or brief, check the
  approved handoff's `Alignment with the issue` section. If it lists the
  same difference with a `Kept because` reason, copy the entry and its reason into the
  report and continue. Otherwise, stop and name the entrance to rerun.

The section is a report, not a required field. A handoff file without it
does not stop a later stage.
