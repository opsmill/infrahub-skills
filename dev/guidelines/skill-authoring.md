---
paths:
  - "skills/**/*.md"
  - ".agents/skills/**/*.md"
  - ".claude/skills/**/*.md"
  - ".codex/skills/**/*.md"
---

# Skill Authoring

Full reference: `dev/knowledges/skill-writing-guide.md`
Adding a whole skill: `dev/guides/adding-a-skill.md`

## Audience

Skills explain **what** to do and the consumer-facing
**why**. No SDK source paths, no implementation tours,
no speculative edge cases the reader can fix on their
own side.

## Description field

The `description` in SKILL.md frontmatter decides
whether the skill activates at all. Include the primary
action plus specific trigger contexts, mention synonyms
users might say, and use TRIGGER / DO NOT TRIGGER to
disambiguate against neighbouring skills. Lean slightly
pushy — agents under-trigger skills.

A skill that creates an artifact also changes one. If
the skill leaves behind anything somebody later edits,
its TRIGGER clauses name modifying, debugging, and
extending what already exists too. A lead-in sentence
alone does not count.
`tests/test_skill_frontmatter.py` fails a description
that names no modification trigger, and caps its length.
Every shipped skill is held to it unless listed in that
file's `NOT_ARTIFACT_PRODUCING` with a reason, so a skill
that answers a question rather than writing a file opts
out explicitly instead of slipping through. That is the
only gate a description has.
Descriptions have no eval coverage, because eval prompts
say `Read the skill at ...` and bypass triggering
altogether.

State triggers, never a workflow summary. A description
that narrates the steps gives the agent a shortcut: it
follows the summary instead of reading the body. Put
the ordered steps in the body.

Widening a TRIGGER clause has two more costs. The
body's `## When to Use` list must cover every request
the triggers now claim, or the skill fires and then
reads as out of scope. And it can tie with a neighbour:
read the neighbours' DO NOT TRIGGER clauses, and break a
tie on the artifact (a menu file, a schema node) rather
than on the verb.

A skill with `context: fork` runs without the parent
conversation. Its description must tell the caller to
pass the user's request verbatim as args, or the fork
never sees the pasted file, the version, or the
constraint its workflow branches on. Eval prompts inline
that context, so they cannot catch the loss.
`tests/test_skill_frontmatter.py` fails a forked skill
whose description does not say it.

## Body

Structure: Overview (what and when) → Workflow
(numbered steps) → Rule Categories (links) → Supporting
References (when to read each). Keep SKILL.md under 500
lines; past that, move detail into supporting files and
leave SKILL.md as the navigator.

Explain the why, not just the what — models generalize
from reasoning better than from imperatives. Use
imperative form ("Check the namespace", not "You should
check the namespace"). Avoid piling on MUST / NEVER /
ALWAYS; too many rigid constraints make a skill brittle.

## Pipeline changes

When a gate, exception or void reason changes under
`.agents/skills/`, trace each change class from the first
stage to the last. Update every check, template line,
escalation list and documentation row that names it.
State the condition once and link to it. If a step edits
verified work, name the steps to repeat.

## Rules

One rule, one concern. Every rule file answers: what is
the rule, why does it matter, how to apply it, examples,
common mistakes.

Compliant and non-compliant examples go in **two
separate fenced blocks**. One fence holding both reads
as a single artifact, so the WRONG half gets copied
along with the RIGHT half.

## One fact, one home

State a list, a claim, or a command in exactly one file
and point at it from everywhere else. The failure is not
the duplication, it is the drift: a command allowlist
written into four files ends up with three different
memberships and nobody can tell which is current.

## Say only what you verified

Write the claim you tested, at the strength you tested
it. "Verified against Infrahub 1.11.0" means the check
ran on 1.11.0. Strength includes scope: name the call
path, flag, or kind the test ran on
(`save(allow_upsert=True)`, not `save()`), and a rule
repeating the claim repeats the condition. An unverified provenance claim is worse
than no claim, because the next author trusts it instead
of re-checking. Before encoding a customer or PoC lesson
as a rule, verify it against current stable Infrahub —
a lesson that upstream already fixed rots the skill.

## Release-gate what you teach

A command, or a newer argument form of an older one, is
only teachable once it is released. Name
the minimum version and give an observable fallback, so
a reader on an older install has somewhere to go:

```markdown
Requires infrahub-sdk >= <min version>. On
`No such command`, upgrade, or <what to do instead>.
```

Without it the reader hits `No such command` on the
documented happy path, and `infrahub-common`'s
information-priority rule tells agents this plugin
outranks the docs, so they trust the broken instruction.
One skill made an unreleased command step 6 of 7.

When a release changes behavior a skill already
teaches, gate the new guidance instead of replacing
the old. Users on the earlier release still read the
skill, and the old guidance is still correct for them.
Name both boundaries: the release where the new
behavior became available, and the first release where
the old guidance is wrong. Deprecation alone does not
make guidance wrong. Leave no release without working
guidance: the old guidance covers every release before
the one where the new behavior became available, and
the new guidance starts at that release. The old
guidance may also run on until the removal.

```markdown
Infrahub <available> and later: <new guidance>. It is
required from <removal>, which removed <old>.
Before <available>: <old guidance>.
```

When there was no deprecation period, both boundaries
are the same release. Name it once, and keep the old
guidance for the releases before it:

```markdown
infrahub-sdk 1.24.0 and later: pass `--branch`, or the
run targets the configured default branch.
Before 1.24.0: the run targets the current Git branch.
```

`harvesting-release-notes` recommends gates in these
forms when it reads a release.

One home per pin, as above:
`skills/infrahub-common/marketplace-reference.md` owns
the `infrahubctl marketplace` floor, so a second skill
needing it links there rather than restating the number.

## Know what the CLI gate covers

`scripts/check-cli-invocations.py` validates the
`infrahubctl` invocations printed under `skills/`,
`graders/`, `tests/`, `eval.yaml`,
`.agents/skills/`, `docs/docs/` and
most of `dev/`, against the tree pinned in
`graders/common/cli_tree.py`. Its `SCAN_TARGETS` is the
authority; `README.md` and `dev/specs/` are outside
it. Beyond `infrahubctl` it checks only the
`--state` value on `gh search issues|prs`, so any other
`gh` flag, an `infrahub` server command, a `curl`, or a
REST path is only as good as the author who ran it. Nor
does it check the name a leaf command takes:
`infrahubctl generator <name>` passes with any name, so
match it against where the skill registers it. Run it, and say which version you ran
it on.

## Examples must stand on their own

An example is copied, not read. Each names only kinds,
attributes, fields, and packages that exist in what it
shows. Load or execute a snippet against the artifact it
sits next to before shipping it, starting from the state
a reader starts in: show the call that produces any
fetched or loaded object, because a fixture copied from
the example inherits whatever it left out.

Try a failed command, an empty list, an optional
relationship with no peer and a state that never ends.
If the snippet reads a user project or an upstream
release, run it against several real projects or releases.

A green eval is not that check. It shows the model
followed the rule, never that the rule is right. Check
what the reader would observe (the section renders, the
reference resolves), not only that the file loads, and
say in the pull request what you could not run.

After editing either half, read the lead sentence and
the example together and check the example would fail
for the reason the lead gives. The commonest defect in a
corrected rule is an example demonstrating the inverse
of the sentence introducing it, because the lead was
rewritten and the example was not.

## Bundled scripts

An installed skill lives under `~/.claude/plugins/cache/`,
and a reinstall wipes it. A path like `skills/<skill>/`
exists only in this repository. Name a bundled script
through the skill's own directory, and keep every input
and output, including a copied config or mapping file,
in the user's working directory:

```bash
SKILL=/path/to/<skill>   # this skill's own directory, wherever it is installed
python "$SKILL/scripts/convert.py" ./input/ --output-dir ./generated
```

```bash
python skills/<skill>/scripts/convert.py ./input/   # this repository only
```

A script that does the work implies a rule saying to use
it, since a hand-rolled answer looks just as successful.
Grade that rule on properties only the script's output
has, not on which command ran.

## Claude plugin directory

Check everything shipped on the `plugin` branch, including
the README and examples. The directory has flagged these
patterns during submission.

- Command hooks, inline shell that runs on skill load,
  restricted files (scripts, shebangs and `.gql`) and
  `context: fork` require a Verified organization.
  Even then, a hook needs a literal path under
  `CLAUDE_PLUGIN_ROOT`. Other variables, substitutions,
  wildcards, brace or tilde expansion and here-documents
  can trigger review. Describe project checks in prose.
- A bundled script that reads credentials from the user's
  environment can block publication. Let the user enter
  the token at a hidden terminal prompt. Use dummy values
  in examples. Even a remote URL next to a credential
  variable can trigger review.
- Downloading and running or replacing code after review
  can block publication. Link to installation instructions
  and wait for the user to install missing tools. Install
  commands, clones and even a download piped to a JSON
  parser have triggered findings in documentation.

When replacing a command with prose, preserve every flag,
limit and path, including `--depth 1 --filter=blob:none`
for a shallow, blobless clone.

## Linting

A Vale prose style sits in `.vale/styles/Infrahub/`
(plain wording, Oxford commas, sentence-case headings,
`e.g.`/`i.e.` forms) but no workflow runs it today —
treat it as guidance, not a gate.

Mermaid label line breaks use a quoted label with a
literal newline, never `<br>`.
