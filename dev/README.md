# Developer Documentation

Internal documentation for contributors working on the
skills themselves. For user-facing docs, see
[`docs/`](../docs/) (published to Docusaurus).

## Quick Navigation

| I want to... | Go to |
| ------------ | ----- |
| Understand how the plugin is put together | [`knowledges/architecture.md`](knowledges/architecture.md) |
| Install the plugin and run the workflow | [`guides/getting-started.md`](guides/getting-started.md) |
| Create a new skill | [`guides/adding-a-skill.md`](guides/adding-a-skill.md) |
| Add or tighten a rule | [`guides/adding-a-rule.md`](guides/adding-a-rule.md) |
| Look up a rule test exception | [`knowledges/rule-test-exceptions.md`](knowledges/rule-test-exceptions.md) |
| Run or write evals | [`guides/running-evals.md`](guides/running-evals.md) |
| Write skill prose that works | [`knowledges/skill-writing-guide.md`](knowledges/skill-writing-guide.md) |
| Look up an Infrahub concept | [`knowledges/infrahub-concepts.md`](knowledges/infrahub-concepts.md) |
| See what a past change was designed to do | [`specs/`](specs/) |

## Directory Guide

- **guides/** — step-by-step procedures. How to do a
  specific task.
- **knowledges/** — descriptive reference. How the
  system works and why it is shaped that way.
- **guidelines/** — prescriptive rules, each scoped by a
  `paths:` glob. `.claude/rules` symlinks here, so a rule
  loads when a matching file is in play.
- **specs/** — designs for changes, kept after the work
  lands as a record of intent.
- **commands/** — project-specific AI command
  definitions.

Contributor skills live outside `dev/`, in
[`../.agents/skills/`](../.agents/skills/), which is
where this repo keeps the guidance it writes for its
own agents:
[`harvesting-skill-review`](../.agents/skills/harvesting-skill-review/SKILL.md)
turns a PR's review threads into rules,
[`harvesting-release-notes`](../.agents/skills/harvesting-release-notes/SKILL.md)
reports which skill passages a release or range of
releases changed, with version-gated fixes, and the
skill-change pipeline
([`analyzing-skill-bugs`](../.agents/skills/analyzing-skill-bugs/SKILL.md),
[`grilling-skill-features`](../.agents/skills/grilling-skill-features/SKILL.md),
[`test-driving-skill-changes`](../.agents/skills/test-driving-skill-changes/SKILL.md),
[`implementing-skill-changes`](../.agents/skills/implementing-skill-changes/SKILL.md))
takes a bug or an idea
through a failing test to a pull request.

`.claude/` and `.codex/` hold nothing but symlinks, so each agent finds
those skills and the rules under the path it already looks in. Nothing
routes to the shipped `../skills/`: that is the product, and an agent
working on this repo has no reason to invoke it — doing so loads the
installed plugin, not the working tree. See
[`../AGENTS.md`](../AGENTS.md#rules) for what each link points at.

## Rules

`guidelines/` is the canonical home for path-scoped
rules. Each file declares in frontmatter the globs it
applies to, and `.claude/rules` symlinks to the
directory, so an agent loads a rule when it touches a
matching file rather than when someone remembers to go
looking. The rules are triggers; the depth stays in
`guides/` and `knowledges/`.

The rules and what each constrains are listed once, in
[`AGENTS.md` § Rules](../AGENTS.md#rules). Each rule's
`paths:` frontmatter is the authority on when it loads.
Neither place restates the globs: a second copy drifts,
which is what `guidelines/skill-authoring.md`
§ "One fact, one home" is about.

Another agent is one symlink away: point its rules
directory here too, and check its frontmatter keys — the
`paths:` Claude reads is `globs:` in Cursor and
`applyTo:` in Copilot.

Adding a file here is not the same as adding a *skill*
rule under `skills/<skill>/rules/` — the latter ships
with grader and eval coverage
(see [`guides/adding-a-rule.md`](guides/adding-a-rule.md)).
