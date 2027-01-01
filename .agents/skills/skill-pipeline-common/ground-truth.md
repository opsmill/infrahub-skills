# Ground truth ladder

Run this against any claim about how Infrahub behaves, whether that claim sits
in a root cause or in a feature idea. It answers two questions, not one: is
the claim true, and true at which version.

A defect that lives entirely inside this repository, a grader, a script, or a
registration surface, makes no claim about Infrahub, so there is nothing here
to verify: record `Ground truth: n/a` in the handoff and move on.

## Is the claim true at version V?

Work down the ladder and stop at the first rung that answers the claim. Only a
hit answers it. A miss means you searched the wrong surface at least as often
as it means the feature is absent, so carry on down rather than concluding.

1. Local `opsmill/infrahub` checkout, read with `git show <tag>:<path>`.
   Never check out the tag, never touch the working tree, never assume the
   clone is sitting on the right branch.
2. Installed `infrahub-sdk` in the project virtualenv, for SDK surface claims.
3. Release notes at the tag, for a version floor. A `.infrahub.yml` key, a CLI
   flag, or any config surface can be SDK-side, stated in the notes and named
   nowhere under `backend/`, because the backend imports the renderer.
4. Mark the claim `UNVERIFIED` and carry on. Do not stop the pipeline for it.

GitHub at the tag is a fifth rung, run only when the user passes `--fetch`
or asks directly. `UNVERIFIED` is already an accepted outcome, so the network
round trip, the auth, and the rate limit are not worth paying by default.

## Which states does the claim cover?

At each named release, check every state the claim covers.
Compare a first load with a load where the node already exists,
create with update, both sides of a relationship, and save with merge.

Read the feature's documentation page. For each step the rule teaches,
identify its precondition and check what happens when it is false.
Teach the cases that return no error and how to spot a missing change.
[The source decides disagreements](#when-a-doc-page-contradicts-the-source).

## Finding the local checkout

```bash
# Candidate paths, first hit wins. Stop at the first that is a git repo
# whose origin is opsmill/infrahub.
for d in ~/dev/opsmill/infrahub ~/opsmill/infrahub ~/src/infrahub; do
  git -C "$d" remote get-url origin 2>/dev/null | grep -q 'opsmill/infrahub\(\.git\)\?$' && { echo "$d"; break; }
done
```

If none match, ask the user for the path once, then fall back to rung 2.

## Reading at a version

```bash
REPO="<path from above>"
TAG=$(git -C "$REPO" tag --list 'infrahub-v*' --sort=-v:refname | head -1)   # or the pinned --infrahub value
git -C "$REPO" show "$TAG:backend/infrahub/<path>" | head -200
git -C "$REPO" rev-parse "$TAG"
```

`git show` never touches the working tree, which is why it is the only read
allowed here. Confirm the tag pattern against
`git -C "$REPO" tag --list | tail -5` before relying on it, since tag naming
is the repository's choice and not this file's to assume.

## Read cap

Read at most 5 files and 200 lines each per claim. On hitting the cap, say so
in the handoff and mark the claim `UNVERIFIED` rather than silently
truncating.

## Was it already fixed upstream?

If the guidance was correct for an older release and Infrahub has since
changed, the fix is a version scoped rule, not a correction: gate it in the
form
[`skill-authoring.md` § "Release-gate what you teach"](../../../dev/guidelines/skill-authoring.md#release-gate-what-you-teach)
gives. Compare the claim against the pinned version and against the latest
tag when they differ. When `develop` changes the behavior and no tag has the
change yet, scope the claim to the latest tag and earlier, and say nothing
about the next release.

## When a doc page contradicts the source

Upstream documentation is not a rung on this ladder. Where a docs page and the
code disagree, the code wins and the page becomes part of the finding: say in
the handoff that the page is wrong and on which point. Leave that out and the
next reader consults the same page and re-derives the same wrong answer, which
is what separates this from an ordinary correction.

## When ground truth contradicts the report

If the current guidance is right, stop and report that. Do not invent a fix
to justify the investigation.
