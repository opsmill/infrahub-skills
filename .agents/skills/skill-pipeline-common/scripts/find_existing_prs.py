#!/usr/bin/env python3
"""Find pull requests that already cover a skill change, before it is built.

The skill-change pipeline's own PR lookups (`gh pr list --head "$BRANCH"`)
only see the pipeline's branch. This script searches every branch, so an
entrance stage can stop before analysing or designing a change somebody
already made.

Usage
-----
    python find_existing_prs.py [--issue N] [--target PATH ...]

A PR is printed when it is open, or merged with a merge commit that is not an
ancestor of `HEAD`, and it does at least one of:

* lists issue N of this repository among the issues it closes (a PR that
  closes issue N of another repository does not count);
* names `#N` as a whole token in its title or body (`#25`, not `#250`,
  `#25abc` or `#25_old`);
* changes a file under one of the `--target` path prefixes. A target may be
  relative to the current directory or absolute; it is matched as a path
  relative to the repository root, the form GitHub lists files in.

Closed, unmerged PRs are never printed. Each match is one line of
tab-separated columns,
`#<number>\\t<state>\\t<branch>\\t<title>\\tmatched: <reason>`, followed by
`\\tfiles: <path>, <path>` when files matched. The reason is `issue`,
`files`, `files (shared only)`, or `issue` and a file reason joined by a
comma, such as `issue, files`. The
`files:` column lists the PR's files under a target, in the order GitHub
lists them.

`files (shared only)` means every one of those files is a file nearly every
change edits: `eval.yaml`, `tests/test_eval_wiring.py`, or a file under
`evaluations/` or `changelog/`. A path counts only when it is one of these
files exactly or lies under one of these folders, so `CHANGELOG.md`,
`evaluations-archive/` and `tests/test_eval_wiring_helpers.py` are not
shared files. The script does not judge whether a PR edits the same section
of a file as the change; the stage reads that from the PR.

The search is complete, not a sample:

* every open and every merged PR is read, doubling `--limit` until `gh`
  returns fewer than it was asked for;
* merged PRs are not narrowed by date, because a PR merged into a branch
  other than the default one can be old and still be missing from `HEAD`;
* `gh pr list` returns at most 100 files per PR, so a PR whose
  `changedFiles` is larger has its full file list read from the paginated
  pull-files endpoint before the target paths are matched;
* a `gh` call that fails with a GitHub server error, `HTTP 5xx` on its
  stderr, is run once more. A second failure, or any other error (an
  HTTP 4xx, a lost token, data this script cannot read), stops the search.

It runs in the repository the stage works in and needs no fetch: a merge
commit missing from the local repository is not in `HEAD` either. That does
not hold in a shallow clone, where old commits of `HEAD` are missing too, so
the search refuses to run in one.

Exit codes
----------
  0  The search ran. Matches, if any, are on stdout; no output means none.
  1  The search did not complete (`gh` failed, after one retry on a server
     error, `git` failed, either returned data this
     script could not read, the checkout is shallow, or an argument was
     wrong: `--issue "#42"` instead of `--issue 42`, an empty `--target`,
     a target outside the repository, or neither option given).
     `SEARCH FAILED: <reason>` is on stderr.
     Never record this as "none found".
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # noqa: S404
import sys
from typing import NoReturn

FIELDS = "number,title,body,headRefName,closingIssuesReferences,files,changedFiles,mergeCommit"
FIRST_PAGE = 100
SHARED_FILES = ("eval.yaml", "tests/test_eval_wiring.py")
SHARED_DIRS = ("evaluations/", "changelog/")
SERVER_ERROR = re.compile(r"\bHTTP 5\d\d\b")


class SearchFailed(Exception):
    """The search could not complete, so its empty result means nothing."""


def _gh(*args: str) -> str:
    """Run gh, once more if GitHub answered with a server error (HTTP 5xx)."""
    for _ in range(2):
        result = subprocess.run(  # noqa: S603
            ["gh", *args], capture_output=True, text=True, check=False
        )
        if result.returncode == 0 or not SERVER_ERROR.search(result.stderr):
            break
    if result.returncode != 0:
        raise SearchFailed(f"gh {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


def all_prs(state: str) -> list[dict]:
    """Every PR in `state`, doubling --limit until the list stops short."""
    limit = FIRST_PAGE
    while True:
        out = _gh(
            "pr", "list", "--state", state, "--limit", str(limit), "--json", FIELDS
        )
        prs = json.loads(out)
        if len(prs) < limit:
            return prs
        limit *= 2


def all_files(pr: dict) -> list[str]:
    """The PR's changed paths, read in full when gh pr list cut them off."""
    paths = [f["path"] for f in pr["files"]]
    if pr.get("changedFiles", 0) <= len(paths):
        return paths
    out = _gh(
        "api",
        "--paginate",
        f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/files",
        "--slurp",
    )
    return [entry["filename"] for page in json.loads(out) for entry in page]


_REPO: list[str] = []


def this_repo() -> str:
    """`owner/name` of the repository gh works in, looked up once."""
    if not _REPO:
        out = _gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
        _REPO.append(out.strip().lower())
    return _REPO[0]


def closes_here(ref: dict, issue: int) -> bool:
    """Whether a closing reference is issue N in this repository, not N elsewhere."""
    if ref["number"] != issue:
        return False
    repo = ref.get("repository")
    if not repo:
        return True
    return f"{repo['owner']['login']}/{repo['name']}".lower() == this_repo()


def names_issue(pr: dict, issue: int) -> bool:
    if any(closes_here(ref, issue) for ref in pr["closingIssuesReferences"]):
        return True
    text = f"{pr.get('title') or ''} {pr.get('body') or ''}"
    return re.search(rf"(^|[^0-9A-Za-z])#{issue}([^0-9A-Za-z_]|$)", text) is not None


def overlap(pr: dict, targets: list[str]) -> list[str]:
    """The PR's files under any target, in the order GitHub lists them."""
    return [p for p in all_files(pr) if any(p.startswith(t) for t in targets)]


def is_shared(path: str) -> bool:
    """Whether nearly every change edits this file, so overlap on it is expected."""
    return path in SHARED_FILES or path.startswith(SHARED_DIRS)


def match_reason(pr: dict, issue: int | None, targets: list[str]) -> str:
    """The `matched:` column and, on a file match, the `files:` column.

    An empty string means no match.
    """
    reasons = []
    if issue is not None and names_issue(pr, issue):
        reasons.append("issue")
    files = overlap(pr, targets) if targets else []
    if files:
        shared = all(is_shared(p) for p in files)
        reasons.append("files (shared only)" if shared else "files")
    if not reasons:
        return ""
    columns = f"matched: {', '.join(reasons)}"
    if files:
        columns += f"\tfiles: {', '.join(files)}"
    return columns


def _run_git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )


def _git(*args: str) -> int:
    return _run_git(*args).returncode


def in_head(sha: str) -> bool:
    """Whether HEAD contains the commit, judged by exit codes, not git's wording."""
    if _git("cat-file", "-e", f"{sha}^{{commit}}") != 0:
        return False  # a commit this clone does not have cannot be in HEAD
    code = _git("merge-base", "--is-ancestor", sha, "HEAD")
    if code not in (0, 1):
        raise SearchFailed(f"git merge-base --is-ancestor {sha} HEAD exited {code}")
    return code == 0


def search(issue: int | None, targets: list[str]) -> list[str]:
    if _git("rev-parse", "--verify", "--quiet", "HEAD") != 0:
        raise SearchFailed("not inside a git checkout with a HEAD commit")
    shallow = _run_git("rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0 or shallow.stdout.strip() != "false":
        # A missing merge commit would read as "not in HEAD" for every old PR.
        raise SearchFailed("the checkout is shallow; run git fetch --unshallow first")
    lines = []
    for pr in all_prs("open"):
        if reason := match_reason(pr, issue, targets):
            lines.append(
                f"#{pr['number']}\topen\t{pr['headRefName']}\t{pr['title']}\t{reason}"
            )
    for pr in all_prs("merged"):
        reason = match_reason(pr, issue, targets)
        if reason and not in_head(pr["mergeCommit"]["oid"]):
            lines.append(
                f"#{pr['number']}\tmerged, not in HEAD\t{pr['headRefName']}"
                f"\t{pr['title']}\t{reason}"
            )
    return lines


def repo_relative(targets: list[str]) -> list[str]:
    """Each target as a path relative to the repository root, as GitHub lists files.

    `./skills/x/` and an absolute path name the same files as `skills/x/`, but
    would never match a PR file. An empty target, as an unset shell variable
    leaves, and a path outside the repository are errors, not dropped.
    """
    top = _run_git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise SearchFailed("not inside a git checkout")
    root = os.path.realpath(top.stdout.strip())
    cwd = os.path.realpath(os.getcwd())
    relative = []
    for target in targets:
        if not target.strip():
            raise SearchFailed("an empty --target was given, such as an unset variable")
        path = os.path.normpath(os.path.join(cwd, target))
        if os.path.commonpath([root, path]) != root:
            path = os.path.realpath(path)
        if os.path.commonpath([root, path]) != root:
            raise SearchFailed(f"--target {target} is outside the repository {root}")
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        rel = "" if rel == "." else rel
        if target.endswith(("/", os.sep)) and rel:
            rel += "/"
        relative.append(rel)
    return relative


class _Parser(argparse.ArgumentParser):
    """Report a wrong argument as SEARCH FAILED and exit 1, not argparse's 2."""

    def error(self, message: str) -> NoReturn:
        print(f"SEARCH FAILED: {message}. Nothing was searched.", file=sys.stderr)
        sys.exit(1)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--issue", type=int, help="issue number the change is for, bare (42, not #42)"
    )
    parser.add_argument(
        "--target",
        action="append",
        default=[],
        help="path prefix the change touches; repeat for several",
    )
    args = parser.parse_args(argv)
    if args.issue is None and not args.target:
        parser.error("give --issue, --target, or both")
    try:
        lines = search(args.issue, repo_relative(args.target))
    except (SearchFailed, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"SEARCH FAILED: {exc}. Nothing was searched.", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
