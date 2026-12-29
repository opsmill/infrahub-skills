---
title: Recovering from a Partial Repository Sync
impact: HIGH
tags: deployment, recovery, CoreReadOnlyRepository, sticky-state, sync_status, schema-load
---

## Recovering from a Partial Repository Sync

Impact: HIGH

A mid-import failure on a `CoreReadOnlyRepository`
(or `CoreRepository`) can leave the repo in a
state where `--ref` updates don't retrigger the
import and deletion hits relationship-constraint
errors on `CoreRepositoryGroup`. Re-import the
repository's current commit with the
`InfrahubRepositoryProcess` mutation first. When
that also fails, the repo's `location` attribute is
`unique=True`, so the way out is to re-serve the
bundle under a different URL and register a fresh
repo.

A valid file can also fail an import. Infrahub's
`git_repositories_sync` workflow runs every minute
and can start a new import of a repository's commit
at any time. Do not run `infrahubctl schema load`
while that import runs: wait until every active
repository's `sync_status` is `in-sync` before the
load, and again after it, before loading objects
that use the new schema (see
[Prevention](#prevention)).

### Why it matters

The repo import writes state incrementally as it
walks the bundle (repository row → branch row →
group memberships → per-section ingest). When the
worker fails partway through, the writes that
already landed stay visible but the repo never
advances to the new commit. Two natural instincts fail: a
`--ref` update doesn't reschedule the import, and
deletion is blocked by the `optional: false`
group-back-link. A re-import of the same commit
through `InfrahubRepositoryProcess` does start a
new import, which is why it is the first recovery
step.
The exact worker-side state machine isn't
publicly documented, but the unique-URL +
mandatory-back-link facts are enough to know that
a new URL is a clean new registration.

### Symptoms

| What you see | What it means |
| ------------ | ------------- |
| Update with new `--ref` returns ok, repo stays on old commit | The worker isn't rescheduling after the failure; the update API write succeeded but no pull was queued |
| `delete CoreReadOnlyRepository` returns `foreign key constraint` | The mandatory `CoreRepositoryGroup → repository` link blocks deletion until the groups are detached |
| Logs show one bad file, rest of the bundle is fine | The import rolled forward through the good entries before tripping on the malformed one |
| A valid profile or relationship upsert fails with `<kind> - <id> cannot be added to relationship, must be of type: [...]`, the list names only built-in kinds, and the repository's `sync_status` is `error-import` | The import overlapped a schema load. The data is probably valid: re-import the same commit (step 1 below) before you change the data |

### Recovery Steps

Don't try to clean the existing repo row in place:
the constraints are correct, and untangling them by
hand is fragile. The repeatable fix:

1. **Re-import the current commit.** The
   `InfrahubRepositoryProcess` mutation imports the
   commit the repository already records, on the
   branch the request targets. It works for
   `CoreRepository` and `CoreReadOnlyRepository`, and
   needs no new URL:

   ```graphql
   mutation {
     InfrahubRepositoryProcess(data: {id: "<repository id>"}) {
       ok
     }
   }
   ```

   Poll `sync_status` until it is `in-sync`. Go on
   to step 2 only when the re-import also ends in
   `error-import`, or when the repository stays on an
   old commit after a `--ref` update.

2. **Fix the underlying file.** Run
   `infrahubctl schema check <dir>` and dry-run every
   transform locally against the committed file set
   until everything loads cleanly outside of the repo
   pipeline. Use `infrahubctl transform <name>` for a
   `python_transforms` entry and
   `infrahubctl render <name>` for a
   `jinja2_transforms` entry; see
   [deployment-gql-dry-run.md](deployment-gql-dry-run.md).
   If you skip this step, every retry below will leave
   the new repo in the same sticky state.

3. **Serve the repository under a new path or
   port.** The repo registration is keyed by URL,
   so changing the URL (e.g.
   `http://host/git/devnet.git` →
   `http://host/git/devnet-v2.git`) makes a fresh
   registration possible without untangling the
   stuck one. A new branch on the same URL is
   *not* enough — the repo row keys on URL.

4. **Register the new path as a
   `CoreReadOnlyRepository`** (or `CoreRepository`)
   pointing at the same fixed commit. This is a
   fresh worker run with no stale state.

5. **Leave the stuck repo alone or rename it for
   cleanup.** Once the new repo is healthy, the
   stuck one can be excluded from any artifact
   target groups so it no longer affects pipelines.
   Hard-deletion remains blocked but is no longer
   on the critical path.

### Prevention

The sticky state starts with a failed import. An
import fails on a malformed file, and it can also
fail on a valid commit when a schema load runs
during it. Keep imports from failing:

- Do not run `infrahubctl schema load` while a
  repository import runs. `git_repositories_sync`
  runs every minute and can start a new import of
  the same commit at any time, for example after a
  push. Push to the Git branch that the Infrahub load
  branch (`$BRANCH`) follows. A push to `main` alone leaves
  an existing isolated branch on its previous commit.
  Set `REPO_ID` and `EXPECTED_COMMIT` from the matching push.
  On the load branch, wait for that repository to show
  the pushed SHA. An earlier `in-sync` can be stale.
  Exclude only IDs explicitly retired after replacement
  (set `RETIRED_IDS` to comma-separated IDs without spaces).
  The pushed repository always counts.
  Poll each active repository's `sync_status` until
  it is `in-sync` before the schema load, and again
  after the load, before any `infrahubctl object
  load` that uses the new schema. `syncing` means an
  import runs. `error-import` means it failed:
  re-import with `InfrahubRepositoryProcess` (step 1
  of [Recovery Steps](#recovery-steps)) and poll
  again, with a retry limit. The script below does
  this:

  ```bash
  set -o pipefail
  # Use an existing dedicated branch.
  BRANCH=lab-extension
  : "${REPO_ID:?set the pushed repository ID}" "${EXPECTED_COMMIT:?set the full pushed SHA}"
  QUERY='{"query": "{ CoreGenericRepository { edges { node { id ... on CoreRepository { commit { value } } ... on CoreReadOnlyRepository { commit { value } } sync_status { value } } } } }"}'

  gql() {
    curl --max-time 20 -sf -X POST "$INFRAHUB_ADDRESS/graphql/$BRANCH" \
      -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
      -H "Content-Type: application/json" \
      -d "$1"
  }

  # Wait until every active repository is in-sync. Re-import a failed one at most twice.
  wait_for_sync() {
    local deadline=$((SECONDS + 600)) statuses id status ready retries
    local -A attempts=() next_retry=()
    while true; do
      (( SECONDS < deadline )) || return 1
      statuses=$(gql "$QUERY" | jq -sr --arg repo "$REPO_ID" --arg sha "$EXPECTED_COMMIT" --arg retired "${RETIRED_IDS:-}" '
        if length != 1 then error("expected one response") else . end | .[0] |
        if (.errors // [] | length) != 0 then error("query failed") else . end |
        if (.data.CoreGenericRepository.edges | type) != "array" then error("missing edges") else . end |
        .data.CoreGenericRepository.edges | map(.node) |
        if length > 0 and (any(.id == $repo) | not) then error("missing repository") else . end |
        .[] |
        if (.id | test("^[A-Za-z0-9_-]+$") | not) then error("invalid id") else . end |
        select(.id == $repo or (.id as $id | $retired | split(",") | index($id) == null)) |
        if (.sync_status.value | IN("syncing", "in-sync", "error-import") | not) then error("unknown status") else . end |
        .id + " " + (if .id == $repo and .commit.value != $sha and .sync_status.value == "in-sync"
                     then "pending" else .sync_status.value end)') || return 1
      [[ -n "$statuses" ]] || return 0
      ready=yes
      while read -r id status; do
        case "$status" in
          in-sync) continue ;;
          syncing|pending) ready=no ;;
          error-import)
            ready=no
            (( SECONDS >= ${next_retry[$id]:-0} )) || continue
            retries=${attempts[$id]:-0}
            if [ "$retries" -ge 2 ]; then
              return 1
            fi
            retries=$((retries + 1))
            attempts[$id]=$retries
            next_retry[$id]=$((SECONDS + 60))
            gql "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}" |
              jq -e '(.errors // [] | length) == 0 and .data.InfrahubRepositoryProcess.ok == true' >/dev/null || return 1
            ;;
          *) return 1 ;;
        esac
      done <<< "$statuses"
      [[ "$ready" == yes ]] && return 0
      sleep 10 || return 1
    done
  }

  wait_for_sync || exit 1
  infrahubctl schema load extensions/lab.yml --branch "$BRANCH" || exit 1
  wait_for_sync || exit 1
  infrahubctl object load fixtures/lab/ --branch "$BRANCH"
  ```

  Use Bash 4+ and jq 1.6+. Only a confirmed empty list
  means there are no imports to wait for. Query failures,
  unknown states and failed mutations stop the job. Each
  wait has a ten-minute deadline and allows two retries
  per repository, at least a minute apart so repeated
  polls do not immediately exhaust the limit.

- Run `infrahubctl schema check schemas/` locally
  before committing any schema change. The check
  catches the malformations that trip the worker.

- Dry-run every transform before registering the
  repo: `infrahubctl transform <name>` for each
  `python_transforms` entry,
  `infrahubctl render <name>` for each
  `jinja2_transforms` entry. Each command serves only
  its own section. The pipeline runs the same code
  path; local success means import success.

- Stage repo changes on a fork or branch before
  pointing the production repo at a new commit.
  See
  [deployment-git-integration.md](./deployment-git-integration.md)
  for the commit-and-push lifecycle the worker
  expects.

### Related

- [deployment-git-integration.md](./deployment-git-integration.md)
  — the normal lifecycle this rule is the recovery
  path for.
- [../../infrahub-managing-transforms/rules/testing-commands.md](../../infrahub-managing-transforms/rules/testing-commands.md)
  — the local-render vs artifact-pipeline split
  that this rule lives at the failure boundary of.

Reference: [Infrahub Repository Docs](https://docs.infrahub.app)
