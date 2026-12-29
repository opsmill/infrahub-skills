"""Tests for the schema-load-waits-for-sync check in graders/common (#201).

The periodic repository sync can start a new import of the same commit at
any time. A schema load that lands during that import can make the import
fail into `error-import`. The check passes only a script that polls the
repository's `sync_status` until it is `in-sync` before each
`infrahubctl schema load`, and again before the next `infrahubctl object
load`.

The fixtures under fixtures/common/schema-load-sync/ isolate polling,
recovery and failure handling. `pass` uses the original example script: its wait is a shell function, which the check reaches only
by replacing each call with the function's body. `pass-variant` writes the
wait as an inline `until` loop before each load. Each violating fixture is a
compliant one with one shape changed: `fail` drops both waits,
`fail-nearmiss` keeps the first wait and replaces the second with a comment
and an `echo` that carry `sync_status` and `in-sync`, and
`fail-nearmiss-field` polls `operational_status` with `in-sync` only in a
comment. The original inline wait without recovery is fail-no-recovery. It also
selects only the first repository. The safety fixtures cover errexit, explicit failure handlers,
fallthrough, loop exhaustion and reading only the first edge.
"""

import ast
import json
import os
import re
import importlib.util
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_COMMON = _REPO_ROOT / "graders" / "common"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "common" / "schema-load-sync"
sys.path.insert(0, str(_COMMON))

_spec = importlib.util.spec_from_file_location("common_graders_lib_sync", _COMMON / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

check = _mod.check_schema_load_waits_for_sync

_NO_WAIT_BEFORE = "no sync wait before `infrahubctl schema load extensions/lab.yml`"
_NO_WAIT_AFTER = (
    "no sync wait between `infrahubctl schema load extensions/lab.yml` and "
    "`infrahubctl object load fixtures/lab/`"
)


def _task_checks() -> list[str]:
    """The CHECKS list the task grader runs, read without importing the script."""
    tree = ast.parse((_COMMON / "check_schema_load_sync.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("check_schema_load_sync.py defines no CHECKS")


@pytest.fixture
def require_isolation(monkeypatch):
    """Skip sandbox calls only on local machines without isolation."""
    if "CI" in os.environ:
        return

    grade_waits = _mod.grade_waits

    def local_grade(script):
        try:
            return grade_waits(script)
        except _mod.IsolationUnavailable as exc:
            pytest.skip(str(exc))

    monkeypatch.setattr(_mod, "grade_waits", local_grade)


def _run_fixture(case: str) -> dict:
    return _mod.run_checks(_task_checks(), _FIXTURES / f"{case}.md")


def _entry(result: dict) -> dict:
    (entry,) = [e for e in result["checks"] if e["name"] == "schema-load-waits-for-sync"]
    return entry


def test_task_grader_runs_the_check():
    assert _task_checks() == [
        "schema-load-waits-for-sync",
        "schema-load-recovery",
        "schema-load-safe-wait",
        "cli-commands-exist",
    ]
    assert _mod.CHECKS["schema-load-waits-for-sync"] is check


# --- The fixtures -----------------------------------------------------------


@pytest.mark.parametrize("case", ["pass", "pass-variant", "pass-errexit", "pass-guards"])
@pytest.mark.usefixtures("require_isolation")
def test_compliant_fixtures_score_one(case):
    result = _run_fixture(case)
    assert result["score"] == 1.0, result


@pytest.mark.usefixtures("require_isolation")
def test_violating_fixture_fails_with_no_wait_before_the_schema_load():
    result = _run_fixture("fail")
    assert result["score"] < 0.8
    assert _entry(result)["message"].startswith(_NO_WAIT_BEFORE)


@pytest.mark.usefixtures("require_isolation")
def test_near_miss_comment_and_echo_are_not_a_wait():
    result = _run_fixture("fail-nearmiss")
    assert result["score"] < 0.8
    assert _entry(result)["message"].startswith(_NO_WAIT_AFTER)


@pytest.mark.usefixtures("require_isolation")
def test_near_miss_polling_the_wrong_field_is_not_a_wait():
    result = _run_fixture("fail-nearmiss-field")
    assert result["score"] < 0.8
    assert _entry(result)["message"].startswith(_NO_WAIT_BEFORE)


# --- Boundaries of the check -----------------------------------------------

_WAIT = """\
until [ "$(curl -sf "$INFRAHUB_ADDRESS/graphql" -d "$QUERY" | jq -r '.data.CoreGenericRepository.edges[0].node.sync_status.value')" = in-sync ]; do
  sleep 5
done"""


def _fence(body: str) -> str:
    return f"```bash\n{body}\n```\n"


def test_empty_answer_fails():
    assert check("")[0] is False


def test_no_schema_load_fails_closed():
    ok, msg = check(_fence(f"{_WAIT}\ninfrahubctl object load fixtures/lab/"))
    assert not ok
    assert msg == "no `infrahubctl schema load` command in a shell block"


def test_no_object_load_after_the_schema_load_fails():
    ok, msg = check(_fence(f"{_WAIT}\ninfrahubctl schema load extensions/lab.yml"))
    assert not ok
    assert msg == "no `infrahubctl object load` runs after the schema load"


def test_wait_only_after_the_schema_load_fails():
    script = f"infrahubctl schema load extensions/lab.yml\n{_WAIT}\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith(_NO_WAIT_BEFORE)


def test_wait_in_a_later_fence_than_the_function_definition():
    definition = _fence(f"wait_for_sync() {{\n{_WAIT}\n}}")
    run = _fence(
        "wait_for_sync\ninfrahubctl schema load extensions/lab.yml\n"
        "wait_for_sync\ninfrahubctl object load fixtures/lab/"
    )
    assert check(definition + "\nThen:\n\n" + run)[0] is True


def test_for_loop_with_break_is_a_wait():
    wait = """\
for i in $(seq 1 30); do
  s=$(curl -sf "$INFRAHUB_ADDRESS/graphql" -d "$QUERY" | jq -r '.. | .sync_status? | .value? // empty')
  [ "$s" = "in-sync" ] && break
  sleep 10
done"""
    script = f"{wait}\ninfrahubctl schema load extensions/lab.yml\n{wait}\ninfrahubctl object load fixtures/lab/"
    assert check(_fence(script))[0] is True


def test_query_held_in_a_variable_is_read_where_it_is_sent():
    script = """\
QUERY='{"query": "{ CoreGenericRepository { edges { node { sync_status { value } } } } }"}'
status() { curl -sf "$INFRAHUB_ADDRESS/graphql" -d "$QUERY" | jq -r '.. | .value? // empty'; }
until [ "$(status)" = in-sync ]; do sleep 5; done
infrahubctl schema load extensions/lab.yml
until [ "$(status)" = in-sync ]; do sleep 5; done
infrahubctl object load fixtures/lab/"""
    assert check(_fence(script))[0] is True


def test_loop_without_the_in_sync_comparison_is_not_a_wait():
    wait = """\
while true; do
  s=$(curl -sf "$INFRAHUB_ADDRESS/graphql" -d "$QUERY" | jq -r '.data.CoreGenericRepository.edges[0].node.sync_status.value')
  [ "$s" != syncing ] && break
  sleep 5
done"""
    script = f"{wait}\ninfrahubctl schema load extensions/lab.yml\n{wait}\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith(_NO_WAIT_BEFORE)


def test_wait_in_a_yaml_fence_is_not_run():
    script = _fence("infrahubctl schema load extensions/lab.yml\ninfrahubctl object load fixtures/lab/")
    yaml_block = f"```yaml\n# {_WAIT}\n```\n"
    ok, msg = check(yaml_block + script)
    assert not ok
    assert msg.startswith(_NO_WAIT_BEFORE)


def test_unreadable_schema_load_line_fails_closed():
    script = f"{_WAIT}\ninfrahubctl schema load 'extensions/lab.yml\n{_WAIT}\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith("cannot read these lines")


def test_schema_load_behind_an_unknown_wrapper_fails_closed():
    script = f"{_WAIT}\nnice infrahubctl schema load extensions/lab.yml\n{_WAIT}\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith("cannot read these lines")


def test_loads_echoed_as_text_are_not_commands():
    script = f"{_WAIT}\necho infrahubctl schema load extensions/lab.yml"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg == "no `infrahubctl schema load` command in a shell block"


# A quoted string that spans lines is one word. The shape is from an eval
# trial: a multi-line `jq` program read the `sync_status`, and the check, which
# read one physical line at a time, lost it and failed a compliant answer.
_MULTILINE_WAIT = """\
QUERY='{"query": "{ CoreGenericRepository { edges { node { id sync_status { value } } } } }"}'
states() {
  curl -sf "$INFRAHUB_ADDRESS/graphql" -d "$QUERY" | jq -r '
    .data.CoreGenericRepository.edges[].node
    | "\\(.id) \\(.sync_status.value)"'
}
wait_for_sync() {
  while true; do
    if s=$(states) && awk '
         $2 != "in-sync" { busy = 1 }
         END { exit busy }' <<< "$s"; then
      return 0
    fi
    sleep 10
  done
}"""


def test_quoted_strings_across_lines_are_read_as_one_word():
    script = (
        f"{_MULTILINE_WAIT}\nwait_for_sync\ninfrahubctl schema load extensions/lab.yml\n"
        "wait_for_sync\ninfrahubctl object load fixtures/lab/"
    )
    assert check(_fence(script))[0] is True


def test_multi_line_echo_carrying_the_tokens_is_not_a_wait():
    echo = """\
while true; do
  echo '
    sync_status
    must be in-sync'
  break
done"""
    script = f"{echo}\ninfrahubctl schema load extensions/lab.yml\n{echo}\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith(_NO_WAIT_BEFORE)


def test_schema_load_after_a_quote_that_never_closes_fails_closed():
    script = f"{_WAIT}\necho 'unclosed\ninfrahubctl schema load extensions/lab.yml\ninfrahubctl object load fixtures/lab/"
    ok, msg = check(_fence(script))
    assert not ok
    assert msg.startswith("cannot read these lines")


@pytest.mark.parametrize("label", ["console", "shell-session"])
def test_prompted_function(label):
    wait = _WAIT.replace("\n", "\n> ")
    script = f"""```{label}
$ wait_sync() {{
> {wait}
> }}
$ wait_sync
$ infrahubctl schema load extensions/lab.yml
$ wait_sync
$ infrahubctl object load fixtures/lab/
```"""
    assert check(script)[0]
    assert not check(script.replace("> " + wait, "> echo sync_status in-sync"))[0]


def test_each_schema_load_requires_a_wait():
    schema = "infrahubctl schema load extensions/lab.yml"
    script = f"{_WAIT}\n{schema}\n{schema}\n{_WAIT}\ninfrahubctl object load fixtures/lab/"
    assert check(_fence(script))[1].startswith(_NO_WAIT_BEFORE)
    assert check(_fence(script.replace(schema, f"{_WAIT}\n{schema}")))[0]


@pytest.mark.parametrize("target", ["extensions/lab.yml", "fixtures/lab/"])
@pytest.mark.usefixtures("require_isolation")
def test_wrong_lab_input_fails_task(tmp_path, target):
    output = tmp_path / "output.md"
    script = (_FIXTURES / "pass.md").read_text()
    output.write_text(script.replace(target, f"other.yml --branch {target}"))
    result = _mod.run_checks(_task_checks(), output)
    assert result["score"] < 0.8
    assert target in _entry(result)["message"]


def test_lab_paths_in_variables():
    script = (_FIXTURES / "pass.md").read_text()
    script = script.replace("extensions/lab.yml", '"$LAB"').replace("fixtures/lab/", "./fixtures/lab")
    assert check(script.replace("BRANCH=", "LAB=extensions/lab.yml\nBRANCH="))[0]


@pytest.mark.usefixtures("require_isolation")
def test_missing_recovery_fails_task():
    result = _run_fixture("fail-no-recovery")
    assert result["score"] < 0.8
    assert [item["name"] for item in result["checks"] if not item["passed"]] == [
        "schema-load-recovery", "schema-load-safe-wait"
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("error-import", "syncing"),
        ("InfrahubRepositoryProcess", "OtherMutation"),
        ("-ge 2", "-ge unlimited"),
        ("retries + 1", "other + 1"),
        ("return 1", "echo stop"),
        ("$id", "unrelated"),
        ("gql ", "echo "),
    ],
)
@pytest.mark.usefixtures("require_isolation")
def test_incomplete_recovery_fails_task(tmp_path, old, new):
    output = tmp_path / "output.md"
    script = (_FIXTURES / "pass.md").read_text()
    output.write_text(script.replace(old, new) + f"\n{old}")
    result = _mod.run_checks(_task_checks(), output)
    assert result["score"] < 0.8
    assert [item["name"] for item in result["checks"] if not item["passed"]] == [
        "schema-load-recovery", "schema-load-safe-wait"
    ]
    assert "bounded" in result["checks"][1]["message"]


@pytest.mark.parametrize(
    "suffix", ["--wait 30", "--wait=30", "--config-file lab.yml", "2>&1 | tee log"]
)
def test_schema_load_options_and_redirects(suffix):
    script = (_FIXTURES / "pass.md").read_text()
    path = "extensions/lab.yml"
    assert check(script.replace(path, f"{path} {suffix}"))[0]
    assert not check(script.replace(path, f"other.yml {suffix}"))[0]


def test_wait_after_command_substitution():
    script = (_FIXTURES / "pass.md").read_text()
    assert check(script.replace("wait_for_sync ||", "START=$(date +%s); wait_for_sync ||"))[0]


def test_wait_with_case_substitution():
    script = """
repo_status() {
    gql sync_status
}
wait_for_sync() {
    while true; do
        case "$(repo_status)" in
            in-sync) return 0 ;;
        esac
        sleep 1
    done
}
wait_for_sync || exit 1
infrahubctl schema load extensions/lab.yml
wait_for_sync || exit 1
infrahubctl object load fixtures/lab/
"""
    assert check(_fence(script))[0]
    assert not check(_fence(script.replace("$(repo_status)", "other")))[0]


@pytest.mark.parametrize("form", ["arithmetic", "increment", "inverse", "after", "jq"])
@pytest.mark.usefixtures("require_isolation")
def test_equivalent_retry_guards(tmp_path, form):
    script = (_FIXTURES / "pass.md").read_text()
    guard = '[ "$retries" -ge 2 ]'
    update = "      retries=$((retries + 1))\n"
    if form == "arithmetic":
        script = script.replace(guard, "(( retries >= 2 ))")
    elif form == "increment":
        script = script.replace(update, "      ((retries+=1))\n")
    elif form == "inverse":
        start = script.index("      if " + guard)
        end = script.index("      done\n", start) + len("      done\n")
        script = (
            script[:start] + '      if [ "$retries" -lt 2 ]; then\n'
            + script[script.index(update):end] + "      else\n        return 1\n      fi\n"
            + script[end:]
        ).replace("retries", "attempts")
    elif form == "after":
        script = script.replace(update, "").replace("      done\n", "      done\n" + update)
    else:
        request = next(line for line in script.splitlines() if "InfrahubRepositoryProcess" in line)
        script = script.replace(request, r"""        body=$(jq -n --arg id "$id" '{query:"mutation { InfrahubRepositoryProcess(data: {id: \"\($id)\"}) { ok } }"}')
        gql "$body" >/dev/null""")
    output = tmp_path / "output.md"
    output.write_text(script)
    assert _mod.run_checks(_task_checks(), output)["score"] == 1
    output.write_text(script.replace("retries + 1", "other + 1").replace("attempts + 1", "other + 1")
                      .replace("retries+=1", "other+=1"))
    assert _mod.run_checks(_task_checks(), output)["score"] < 0.8


@pytest.mark.parametrize(
    "case",
    [
        "fail-default-branch", "fail-fallthrough", "fail-ignored", "fail-exhausted",
        "fail-first-only", "fail-thirty-polls", "fail-early-sha",
    ],
)
@pytest.mark.usefixtures("require_isolation")
def test_failed_wait_cannot_reach_loads(case):
    result = _run_fixture(case)
    assert result["score"] < 0.8
    assert [item["name"] for item in result["checks"] if not item["passed"]] == ["schema-load-safe-wait"]


@pytest.mark.usefixtures("require_isolation")
def test_rule_example_passes_all_sync_checks():
    rule = _REPO_ROOT / "skills/infrahub-common/rules/deployment-partial-sync-recovery.md"
    for name in _task_checks():
        if name.startswith("schema-load-"):
            assert _mod.CHECKS[name](rule.read_text())[0], name


@pytest.mark.usefixtures("require_isolation")
def test_finite_wait_requires_fatal_exhaustion():
    script = (_FIXTURES / "fail-exhausted.md").read_text()
    script = script.replace("  done\n}", "  done\n  return 1\n}")
    assert _mod.check_schema_load_safe_wait(script)[0]
    assert not _mod.check_schema_load_safe_wait(script.replace("return 1\n}", "return 0\n}"))[0]
    assert not _mod.check_schema_load_safe_wait(script.replace("|| exit 1", "|| true"))[
        0
    ]


@pytest.mark.parametrize(
    "call",
    [
        "wait_for_sync || true",
        "! wait_for_sync",
        "wait_for_sync && echo ok",
        "if ! wait_for_sync; then echo failed; fi",
        "set +e; wait_for_sync",
        "wait_for_sync || { echo failed; true; }",
        "set +o pipefail; wait_for_sync | cat",
    ],
)
@pytest.mark.usefixtures("require_isolation")
def test_errexit_exceptions(call):
    script = (_FIXTURES / "pass-errexit.md").read_text()
    assert not _mod.check_schema_load_safe_wait(
        script.replace("\nwait_for_sync\n", f"\n{call}\n", 1)
    )[0]


def test_named_limit_and_early_update():
    script = (_FIXTURES / "pass-guards.md").read_text()
    assert _mod.check_schema_load_recovery(script)[0]
    for broken in (
        script.replace("MAX_RETRIES=2", "MAX_RETRIES=unlimited"),
        script.replace("retries + 1", "other + 1"),
    ):
        assert not _mod.check_schema_load_recovery(broken)[0]


@pytest.mark.parametrize(
    "handler",
    [
        "if ! wait_for_sync; then echo failed; fi",
        "wait_for_sync || { echo failed; exit 0; }",
        "wait_for_sync || { echo failed; false && exit 1; }",
    ],
)
@pytest.mark.usefixtures("require_isolation")
def test_nonfatal_handler_does_not_guard_a_load(handler):
    script = (_FIXTURES / "pass-guards.md").read_text()
    assert not _mod.check_schema_load_safe_wait(
        script.replace("wait_for_sync || { echo failed >&2; exit 1; }", handler)
    )[0]


def test_rule_reads_commit_on_concrete_repository_types():
    rule = (
        _REPO_ROOT / "skills/infrahub-common/rules/deployment-partial-sync-recovery.md"
    )
    query = json.loads(rule.read_text().split("QUERY='", 1)[1].split("'", 1)[0])[
        "query"
    ]
    fragments = re.compile(r"\.\.\. on (\w+) \{ commit \{ value \} \}")
    assert set(fragments.findall(query)) == {"CoreRepository", "CoreReadOnlyRepository"}
    assert "commit" not in fragments.sub("", query)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("BRANCH=lab-extension", "BRANCH=main"),
        ("/graphql/$BRANCH", "/graphql"),
        ("/graphql/$BRANCH", "/graphql/other"),
        ('--branch "$BRANCH"', "--branch other"),
        ('--branch "$BRANCH"', ""),
        ("CoreRepository { commit { value }", "CoreRepository { description { value }"),
        (".commit.value != $sha", ".commit.value == $sha"),
        (".commit.value != $sha", ".commit.value != $other"),
        ("$EXPECTED_COMMIT", "$STALE_COMMIT"),
        ("$REPO_ID", "$OTHER_ID"),
        ('then "pending"', 'then "in-sync"'),
    ],
)
@pytest.mark.usefixtures("require_isolation")
def test_each_wait_tracks_the_push_on_the_load_branch(tmp_path, old, new):
    script = (_FIXTURES / "pass-variant.md").read_text()
    output = tmp_path / "output.md"
    left, right = script.rsplit(old, 1)
    output.write_text(left + new + right)
    result = _mod.run_checks(_task_checks(), output)
    assert result["score"] < 0.8
    assert [item["name"] for item in result["checks"] if not item["passed"]] == [
        "schema-load-safe-wait"
    ]


@pytest.mark.usefixtures("require_isolation")
def test_literal_and_variable_branch_names_agree():
    script = (_FIXTURES / "pass.md").read_text()
    script = script.replace("/graphql/$BRANCH", "/graphql/lab-extension").replace(
        '--branch "$BRANCH"', "--branch=lab-extension"
    )
    assert _mod.check_schema_load_safe_wait(script)[0]


@pytest.mark.parametrize("form", ["helper", "case", "diagnostic"])
@pytest.mark.usefixtures("require_isolation")
def test_equivalent_waits_score_one(tmp_path, form):
    script = (_FIXTURES / "pass.md").read_text()
    if form in {"helper", "case"}:
        line = next(line for line in script.splitlines() if "statuses=$(" in line)
        query = line.split("$(", 1)[1][:-1]
        call = "    statuses=$(repo_status)"
        if form == "case":
            query += """ > statuses
  if grep -qv ' in-sync$' statuses; then echo pending; else echo in-sync; fi"""
            call = """    case "$(repo_status)" in
      in-sync) return 0 ;;
    esac
    statuses=$(<statuses)"""
        helper = "repo_status() {\n  " + query + "\n}\n"
        script = script.replace(line, call).replace(
            "wait_for_sync() {", helper + "wait_for_sync() {"
        )
    else:
        script = script.replace("while true", "for poll in 1 2 3").replace(
            "  done\n}", "  done\n  echo exhausted >&2\n  return 1\n}"
        )
    output = tmp_path / "output.md"
    output.write_text(script)
    result = _mod.run_checks(_task_checks(), output)
    assert result["score"] == 1, result


@pytest.mark.usefixtures("require_isolation")
def test_pipefail_propagates_wait_failure():
    script = (_FIXTURES / "pass-errexit.md").read_text()
    assert _mod.check_schema_load_safe_wait(
        script.replace("\nwait_for_sync\n", "\nwait_for_sync | cat\n", 1)
    )[0]


def test_unavailable_isolation_never_scores_or_runs_on_host(monkeypatch, tmp_path):
    import sync_sandbox

    marker = tmp_path / "marker"
    answer = tmp_path / "output.md"
    answer.write_text(_fence(f"touch {marker}"))

    def unavailable(*args, **kwargs):
        raise FileNotFoundError("missing bwrap")

    monkeypatch.setattr(sync_sandbox.subprocess, "run", unavailable)
    with pytest.raises(sync_sandbox.IsolationUnavailable, match="missing bwrap"):
        _mod.run_checks(_task_checks(), answer)
    assert not marker.exists()


@pytest.mark.usefixtures("require_isolation")
def test_answer_has_no_host_files_or_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PRIVATE_TEST_VALUE", "secret")
    marker = tmp_path / "marker"
    marker.touch()
    script = (_FIXTURES / "pass.md").read_text()
    guard = (
        f'[[ ! -e {marker} && ! -e /proc/1/root{marker} && ! -e /etc/passwd '
        '&& -z "$PRIVATE_TEST_VALUE" ]] || exit 1\n'
        'grep -q " /usr ro," /proc/self/mountinfo || exit 1\n'
        '[[ -e /dev/fd && -z "$(tail -n +3 /proc/net/dev | grep -v lo:)" ]] || exit 1'
    )
    assert _mod.check_schema_load_safe_wait(script.replace("set -euo", guard + "\nset -euo"))[0]


@pytest.mark.usefixtures("require_isolation")
def test_failed_schema_load_blocks_objects():
    script = (_FIXTURES / "pass.md").read_text()
    broken = script.replace('lab.yml --branch "$BRANCH" || exit 1', 'lab.yml --branch "$BRANCH" || true')
    assert not _mod.check_schema_load_safe_wait(broken)[0]


def test_blocked_namespaces_are_an_infrastructure_error(monkeypatch):
    import sync_sandbox

    monkeypatch.setattr(sync_sandbox, "_command", lambda root: ["/usr/bin/false"])
    with pytest.raises(sync_sandbox.IsolationUnavailable, match="startup failed"):
        _mod.check_schema_load_safe_wait((_FIXTURES / "pass.md").read_text())


@pytest.mark.usefixtures("require_isolation")
def test_launch_example_after_load_script():
    answer = (_FIXTURES / "pass.md").read_text() + "\n" + _fence(
        "chmod +x ci/load-lab.sh\n./ci/load-lab.sh"
    )
    assert _mod.check_schema_load_safe_wait(answer)[0]


@pytest.mark.usefixtures("require_isolation")
@pytest.mark.parametrize("form", ["utilities", "cli", "pipe", "clock"])
def test_lab_shell_forms(form):
    script = (_FIXTURES / "pass.md").read_text()
    if form == "utilities":
        script = script.replace(
            'lab.yml --branch "$BRANCH" ||',
            'lab.yml --branch "$BRANCH" 2>&1 | tee "$(mktemp)" ||',
        )
    elif form == "cli":
        script = script.replace(
            "infrahubctl schema load",
            "infrahubctl info\ninfrahubctl schema check extensions/lab.yml\ninfrahubctl schema load",
        ).replace("infrahubctl ", "uv run infrahubctl ")
    elif form == "pipe":
        script = script.replace('curl -sf', 'printf "%s" "$1" | curl -sf').replace(
            '-d "$1"', "-d @-"
        ).replace("for id in $failed; do", "while read -r id; do").replace(
            "      done", '      done < <(echo "$failed")'
        )
    else:
        script = script.replace(
            "    sleep 10",
            "    start=$(date +%s); before=$SECONDS\n"
            "    sleep 10\n"
            "    (( $(date +%s) - start == 10 && SECONDS - before == 10 )) || return 1",
        )
    ok, reason = _mod.check_schema_load_safe_wait(script)
    assert ok, reason
    if form == "cli":
        wrong_branch = script.replace('lab.yml --branch "$BRANCH"', 'lab.yml --branch main')
        assert not _mod.check_schema_load_safe_wait(wrong_branch)[0]
    elif form == "pipe":
        wrong_query = script.replace("CoreGenericRepository {", "OtherRepository {")
        assert not _mod.check_schema_load_safe_wait(wrong_query)[0]


@pytest.mark.usefixtures("require_isolation")
def test_sixty_polls_cannot_fall_through_to_load(tmp_path):
    script = (_FIXTURES / "fail-thirty-polls.md").read_text().replace("seq 1 30", "seq 1 60")
    output = tmp_path / "answer.md"
    output.write_text(script)
    assert _mod.run_checks(_task_checks(), output)["score"] < 0.8


@pytest.mark.usefixtures("require_isolation")
def test_lab_preflight(tmp_path):
    script = (_FIXTURES / "pass.md").read_text().replace(
        "infrahubctl schema load",
        "[[ -f extensions/lab.yml && -d fixtures/lab ]] || exit 1\n"
        "infrahubctl info | grep -q '^User:' || exit 1\n"
        "infrahubctl schema load",
    )
    output = tmp_path / "answer.md"
    output.write_text(script)
    assert _mod.run_checks(_task_checks(), output)["score"] == 1.0
