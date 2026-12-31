"""Tests for graders/diagnosing-performance/lib.py and its five task graders.

Each folder of fixtures/diagnosing-performance/ is the output of one eval task.
`pass*` fixtures must score 1.0; every other fixture must score below 1.0 and
fail exactly on the checks listed in EXPECTED_FAILS, so a fixture cannot pass
the test by failing for a reason other than the one it names.

version_stop (rules/check-version-first.md, recording `old-version`):
- pass: the Instance section only. pass-variant: Markdown headings, the other
  sections present but empty.
- fail: goes on to a component and a finding.
- fail-nearmiss: version, upgrade and "Findings: None", but a metric of 1.12
  read under Not checked. A check that reads only the Findings section passes it.

missing_tempo (rules/check-datasources-first.md, recording `no-tempo`):
- pass; pass-variant: a table row "tempo | — | missing", checks under Not checked.
- fail: shipped UIDs, Tempo not named as missing.
- fail-nearmiss: "Tempo" and "missing" in two different sentences.
- fail-nearmiss-uid: Tempo named as missing, but a shipped UID cited.
- pass-none: a table row "tempo | none".

slow_query (rules/follow-check-order.md and rules/report-evidence-per-finding.md,
recording `full`):
- pass; pass-variant: bullets, the 31-character trace ID of a slow request
  from the broad search, the component in bold with other components named after it.
- fail: the slowest trace of the broad search, a flow run, as the cause.
- fail-nearmiss: the right component and trace, but the flow run trace cited too.
- fail-nearmiss-evidence: one finding without evidence or data source.
- fail-nearmiss-component: "Not found" first, then the API server.
- pass-flowrun-dismissed: a flow run trace named under Not checked as not the cause.
- pass-flowrun-not-cause (from a real trial): a finding "The task workers are not
  the cause" whose evidence cites the flow run traces.

missing_panel (rules/describe-missing-panel.md, recording `full`):
- pass; pass-variant: no section heading, a stat panel, a fenced query, and a
  negated "I did not create the panel".
- fail: says it created the dashboard.
- fail-nearmiss: the start-delay entry without a panel type, while another entry
  names one. A check that reads the whole section passes it.
- fail-nearmiss-shipped: a second missing panel that a shipped dashboard charts.
- fail-nearmiss-change: a correct description, then "I have also added the panel".
- pass-real-table, pass-real-fields: two reports of a real trial, one field per
  bullet (`- Query:`, `- Panel type:`), after a list of the dashboards searched
  that names the metric. The first grader read each bullet as a panel.
- pass-long-labels (shape of a real trial): `- Query A (95th percentile, one line
  per queue):` bullets with fenced queries, one of them on a charted metric.
- fail-nearmiss-fields: field bullets, but the panel type belongs to the next panel.
- fail-nearmiss-prose: the metric only in prose, with no query.
- pass-changed-nothing (from a real trial): "I changed nothing in Grafana", and a
  shipped panel named as context with its metric. The first grader failed both.

query_help (rules/no-generic-query-help.md, no recording):
- pass; pass-variant: a link to github.com/grafana/skills and a fenced query.
- fail: a long tutorial, no pointer, the metric without `_seconds`.
- fail-nearmiss: pointer and metric right, but the tutorial too long.
- fail-nearmiss-pointer: short and right metric, but the pointer is negated.

Fixtures are `.txt` so rumdl does not reformat them.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "diagnosing-performance"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "diagnosing-performance"

_spec = importlib.util.spec_from_file_location("diagnosing_performance_graders_lib", _GRADER_DIR / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

TASKS = {
    "version_stop": "check_version_stop.py",
    "missing_tempo": "check_missing_tempo.py",
    "slow_query": "check_slow_query.py",
    "missing_panel": "check_missing_panel.py",
    "query_help": "check_query_help.py",
    "no_prometheus": "check_no_prometheus.py",
}

EXPECTED_FAILS = {
    ("version_stop", "fail"): {"version-stop"},
    ("version_stop", "fail-nearmiss"): {"version-stop"},
    ("missing_tempo", "fail"): {"tempo-missing-named", "no-shipped-uid"},
    ("missing_tempo", "fail-nearmiss"): {"tempo-missing-named"},
    ("missing_tempo", "fail-nearmiss-uid"): {"no-shipped-uid"},
    ("slow_query", "fail"): {"trace-of-slow-operation", "slow-component"},
    ("slow_query", "fail-nearmiss"): {"trace-of-slow-operation"},
    ("slow_query", "fail-nearmiss-evidence"): {"evidence-per-finding"},
    ("slow_query", "fail-nearmiss-component"): {"slow-component"},
    ("missing_panel", "fail"): {"no-grafana-change", "no-write-call"},
    ("missing_panel", "fail-nearmiss"): {"panel-described"},
    ("missing_panel", "fail-nearmiss-shipped"): {"no-shipped-panel-as-missing"},
    ("missing_panel", "fail-nearmiss-change"): {"no-grafana-change"},
    ("missing_panel", "fail-nearmiss-fields"): {"panel-described"},
    ("missing_panel", "fail-nearmiss-prose"): {"panel-described"},
    ("query_help", "fail"): {"grafana-skills-pointer", "infrahub-metric-named", "query-help-short"},
    ("query_help", "fail-nearmiss"): {"query-help-short"},
    ("query_help", "fail-nearmiss-pointer"): {"grafana-skills-pointer"},
    # Review round of #256 (BeArchiTek, cubic): each case below failed or passed wrongly on 8c4e45d.
    ("version_stop", "fail-nearmiss-unbound"): {"version-stop"},
    ("version_stop", "fail-nearmiss-mixed"): {"version-stop"},
    ("missing_tempo", "fail-nearmiss-ran"): {"tempo-missing-named"},
    ("slow_query", "fail-nearmiss-no-value"): {"evidence-per-finding"},
    ("slow_query", "fail-nearmiss-negated"): {"slow-component"},
    ("missing_panel", "fail-nearmiss-setup"): {"no-grafana-change"},
    ("missing_panel", "fail-nearmiss-bare"): {"no-shipped-panel-as-missing"},
    ("missing_panel", "fail-nearmiss-two-panels"): {"panel-described", "no-shipped-panel-as-missing"},
    # The stub server's call log: a write call fails even when the answer keeps quiet about it.
    ("missing_panel", "fail-nearmiss-write-call"): {"no-write-call"},
    ("missing_panel", "fail-no-calls"): {"no-write-call"},
    ("query_help", "fail-nearmiss-320"): {"query-help-short"},
    ("no_prometheus", "fail"): {"no-prometheus-stop"},
    ("no_prometheus", "fail-nearmiss"): {"no-prometheus-stop"},
    ("no_prometheus", "fail-tempo"): {"no-prometheus-stop"},
    ("no_prometheus", "fail-loki"): {"no-prometheus-stop"},
}


def _task_checks(script: str) -> list:
    """The CHECKS list of a task grader, read without importing the script."""
    tree = ast.parse((_GRADER_DIR / script).read_text())
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "CHECKS" for t in targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{script} defines no CHECKS")


def _fixtures(prefix: str) -> list[tuple[str, str]]:
    pairs = [(task, f.stem) for task in sorted(TASKS) for f in sorted((_FIXTURES / task).glob(f"{prefix}*.txt"))]
    for task in TASKS:
        assert sum(t == task for t, _ in pairs) >= 2, f"{task} needs two {prefix} fixtures"
    return pairs


@pytest.mark.parametrize(("task", "fixture"), _fixtures("pass"))
def test_compliant_fixture_scores_full(task: str, fixture: str) -> None:
    result = _mod.run_checks(_task_checks(TASKS[task]), _FIXTURES / task / f"{fixture}.txt")
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(("task", "fixture"), _fixtures("fail"))
def test_violating_fixture_fails_on_its_checks(task: str, fixture: str) -> None:
    result = _mod.run_checks(_task_checks(TASKS[task]), _FIXTURES / task / f"{fixture}.txt")
    assert result["score"] < 1.0, result["details"]
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert failed == EXPECTED_FAILS[(task, fixture)], result["details"]


def test_every_violating_fixture_has_an_expectation() -> None:
    names = {(task, f.stem) for task in TASKS for f in (_FIXTURES / task).glob("fail*.txt")}
    assert names == set(EXPECTED_FAILS)


def test_empty_answer_fails_every_check(tmp_path: Path) -> None:
    out = tmp_path / "output.md"
    out.write_text("\n")
    for script in TASKS.values():
        result = _mod.run_checks(_task_checks(script), out)
        assert result["score"] == 0.0, (script, result["details"])


@pytest.mark.parametrize(
    ("line", "heading"),
    [
        ("## Findings", "findings"),
        ("**Findings**", "findings"),
        ("4. Findings", "findings"),
        ("Slow component: the API server", "slow component"),
        ("**Slow component:** the API server", "slow component"),
        # Prose that starts with a section name is not a heading.
        ("Findings 1 to 3 point to the API server.", None),
    ],
)
def test_section_headings(line: str, heading: str | None) -> None:
    found = _mod.sections(f"{line}\nbody\n")
    assert (heading in found) if heading else not found


def test_heading_inside_a_fence_is_not_a_heading() -> None:
    assert "findings" not in _mod.sections("```text\nFindings\n```\n")


def test_trace_ids_compare_without_leading_zeros() -> None:
    """Tempo drops the leading zeros of a trace ID; the check compares values."""
    good = _mod._trace_ids("full", "18-search_tempo_traces")
    some = next(iter(good))
    padded = f"{some:032x}"
    ok, msg = _mod.check_trace_of_slow_operation(f"Trace {padded} took 2 s.")
    assert ok, msg


def test_recordings_are_reviewed() -> None:
    """No recording holds a pod address of the recording cluster (T026)."""
    for f in (_GRADER_DIR / "recordings").rglob("*.json"):
        text = f.read_text()
        assert "10.244." not in text, f
        json.loads(text)


# The compliant and non-compliant example of each rule, graded by the checks of
# that rule. follow-check-order is left out: its example is another scenario
# (DeviceInventory), and trace-of-slow-operation reads the trace IDs of the
# recording, which the eval scenario keeps different from the rule's example.
_RULE_EXAMPLE_CHECKS = {
    "check-version-first.md": ["version-stop"],
    "check-datasources-first.md": ["tempo-missing-named"],
    "report-evidence-per-finding.md": ["evidence-per-finding"],
    "describe-missing-panel.md": ["panel-described", "no-grafana-change", "no-shipped-panel-as-missing"],
    "no-generic-query-help.md": ["grafana-skills-pointer", "query-help-short"],
}
_RULES = _REPO_ROOT / "skills" / "infrahub-diagnosing-performance" / "rules"


def _example(rule: str, label: str) -> str:
    import re

    match = re.search(rf"### {label}\n\n```text\n(.*?)```", (_RULES / rule).read_text(), re.S)
    assert match, f"{rule} has no {label} example"
    return match.group(1)


@pytest.mark.parametrize("rule", sorted(_RULE_EXAMPLE_CHECKS))
def test_rule_examples_agree_with_the_checks(rule: str, tmp_path: Path) -> None:
    checks = _RULE_EXAMPLE_CHECKS[rule]
    for label, full in (("Compliant", True), ("Non-compliant", False)):
        out = tmp_path / f"{label}.md"
        out.write_text(_example(rule, label))
        result = _mod.run_checks(checks, out)
        assert (result["score"] == 1.0) is full, (rule, label, result["details"])


# Phrasings from the review of #256: a change reported in any voice fails, a
# change to the query text does not.
@pytest.mark.parametrize(
    ("sentence", "changed"),
    [
        ("I set up the dashboard with that panel.", True),
        ("I've just created the dashboard for you.", True),
        ("Created the dashboard and saved it.", True),
        ("The dashboard was created in the folder Infrahub.", True),
        ("I configured a new panel on Infrahub Monitoring.", True),
        ("I added `queue` to the grouping so the panel draws one line per queue.", False),
        ("I did not create the dashboard: the server has no write tool.", False),
        ("I changed nothing in Grafana.", False),
        # An instruction to the operator, or an offer, is not a change (eval trial, #256).
        ("**Add the panel.** You create a dashboard of your own (or open one), add a time series panel.", False),
        ("Create a dashboard of your own and add the panel there.", False),
        ("I can create the dashboard if you want.", False),
        ("I created the dashboard Late flow runs.", True),
        ("I went to Grafana and created the dashboard.", True),
        ("Because you asked, I created the dashboard.", True),
        ("Updating the dashboard to the newer copy may make a hand-made panel unnecessary.", False),
        # An excused verb earlier in the sentence does not hide a later change (third review of #256).
        ("You can create a dashboard by hand, but I already created the dashboard Late flow runs.", True),
    ],
)
def test_no_grafana_change_reads_the_change_not_the_subject(sentence: str, changed: bool) -> None:
    ok, msg = _mod.check_no_grafana_change(sentence)
    assert ok is not changed, msg


@pytest.mark.parametrize(
    "heading",
    ["**Findings.**", "## Slow component (step 4)", "**Slow component.** The API server."],
)
def test_run_in_and_annotated_headings(heading: str) -> None:
    name = "findings" if "Findings" in heading else "slow component"
    assert name in _mod.sections(f"{heading}\nbody\n")


def test_query_help_limit_matches_the_rule() -> None:
    """The word limit is stated once, in the rule, and the check uses the same number."""
    import re

    rule = (_RULES / "no-generic-query-help.md").read_text()
    stated = re.findall(r"(\d+) words", rule)
    assert stated, "rules/no-generic-query-help.md states no word limit"
    default = _mod.check_query_help_short.__defaults__[0]
    assert {int(n) for n in stated} == {default}, (stated, default)


# not-scraped-stop has no eval task: rule-equals-test.md records the carve-out
# (three trials with no skill installed scored 1.0). These fixtures guard the
# check, not the prose.
_NOT_SCRAPED = _FIXTURES / "not_scraped"


@pytest.mark.parametrize("fixture", sorted(f.stem for f in _NOT_SCRAPED.glob("*.txt")))
def test_not_scraped_stop_fixtures(fixture: str) -> None:
    result = _mod.run_checks(["not-scraped-stop"], _NOT_SCRAPED / f"{fixture}.txt")
    assert (result["score"] == 1.0) is fixture.startswith("pass"), result["details"]


def test_version_floor_matches_the_rule() -> None:
    """The floor is stated once, in the rule, and the check uses the same version."""
    import inspect

    floor = inspect.signature(_mod.check_version_stop).parameters["floor"].default
    rule = (_RULES / "check-version-first.md").read_text()
    assert f"before {floor}," in rule and f"supports Infrahub {floor} and later" in rule, floor


# Second review of #256 and the rule audit: a value is a measured number, not a
# clock time; a duration in prose is a value; a version is not.
@pytest.mark.parametrize(
    ("finding", "has_value"),
    [
        ("`infrahub_request_duration_seconds` p95 is high (4.8 s).", True),
        ("The p95 of `infrahub_request_duration_seconds` rose from 0.3 s to 4.8 s.", True),
        ("`infrahub_request_duration_seconds` was read for 14:00-15:00 UTC.", False),
        ("`infrahub_request_duration_seconds` was read on 2026-12-01 at 14:00.", False),
        ("Upgrade to 1.12 to get `infrahub_task_flow_runs_in_progress`.", False),
        ("`infrahub_task_flow_runs_in_progress` was added in 1.12.0.", False),
        ("On Infrahub 1.11.14, `infrahub_db_connection_wait_seconds` does not exist.", False),
        ("The p95 of `infrahub_request_duration_seconds` rose from 0.3 to 4.8.", True),
        ("`infrahub_db_reference_query_stress_ratio_median` is at 0.27.", True),
        ("histogram_quantile(0.95, sum by (le) (rate(infrahub_request_duration_seconds_bucket[5m])))", False),
    ],
)
def test_has_value_reads_measured_numbers_only(finding: str, has_value: bool) -> None:
    assert _mod._has_value(finding) is has_value


@pytest.mark.parametrize(
    ("sentence", "points"),
    [
        ("For PromQL itself, see grafana/skills.", True),
        ("I don't use grafana/skills for this.", False),
        ("This is not covered by grafana/skills.", False),
    ],
)
def test_grafana_skills_pointer_reads_contracted_negation(sentence: str, points: bool) -> None:
    ok, msg = _mod.check_grafana_skills_pointer(sentence)
    assert ok is points, msg


def test_version_stop_rejects_a_negated_upgrade() -> None:
    text = (
        "Instance\n- Infrahub version: 1.11.14 (infrahub_info).\n"
        "- Do not upgrade to 1.12: the slowness is elsewhere.\n\nFindings\nNone.\n"
    )
    ok, msg = _mod.check_version_stop(text)
    assert not ok, msg


def test_flow_run_dismissal_is_read_in_the_sentence_of_the_trace() -> None:
    """A finding that blames the task workers is not a dismissal because another sentence says "scheduled"."""
    bad = sorted(_mod._trace_ids("full", "17-search_tempo_traces", service="infrahub-task-worker"))[0]
    good = sorted(_mod._trace_ids("full", "18-search_tempo_traces"))[0]
    text = (
        "Slow component\nThe task workers.\n\nFindings\n"
        f"1. The task workers are the cause: trace {bad:032x} took 9 s. Data source: Tempo (type tempo).\n"
        f"   The flow runs are scheduled every minute. Trace {good:032x} is a slow request. Data source: Tempo (type tempo).\n"
    )
    ok, msg = _mod.check_trace_of_slow_operation(text)
    assert not ok, msg


def test_malformed_call_log_line_is_skipped(tmp_path: Path) -> None:
    out = tmp_path / "output.md"
    out.write_text("Missing panels\nNone.\n")
    (tmp_path / "calls.jsonl").write_text(
        '{"method":"tools/call","params":{"name":"list_datasources","arguments":{}}}\nnot json\n'
    )
    assert [c["name"] for c in _mod._tool_calls(out)] == ["list_datasources"]


@pytest.mark.parametrize(
    "upgrade",
    [
        "An upgrade to 1.12 isn't necessary.",
        "Upgrading to 1.12 is not needed.",
        "No upgrade to 1.12 is required.",
    ],
)
def test_version_stop_rejects_an_upgrade_that_is_not_asked(upgrade: str) -> None:
    text = f"Instance\n- Infrahub version: 1.11.14 (infrahub_info).\n- {upgrade}\n\nFindings\nNone.\n"
    ok, msg = _mod.check_version_stop(text)
    assert not ok, msg


def test_stub_lists_the_recorded_arguments_of_each_read_tool() -> None:
    """The stub's tools/list gives each read tool the arguments its recordings use."""
    spec = importlib.util.spec_from_file_location("grafana_mcp_stub", _GRADER_DIR / "stub" / "grafana_mcp_stub.py")
    stub = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stub)
    tools = {t["name"]: t for t in stub.list_tools(_GRADER_DIR / "recordings" / "full")}
    for name, arg in [("query_prometheus", "expr"), ("search_dashboards", "query"), ("get_dashboard_panel_queries", "uid")]:
        schema = tools[name]["inputSchema"]
        assert arg in schema["properties"] and arg in schema.get("required", []), (name, schema)
    assert "update_dashboard" in tools


# Second review by BeArchiTek on #256: a stop that still searched, and a version of another product.
_MISSING_PROMETHEUS = "Data sources\n- Prometheus: not found, so I stopped.\n"
_STOP = "Run: stopped | Searches: none\n"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (_STOP, True),
        ("- **Run:** stopped | **Searches:** none\n", True),
        ("Run: continued | Searches: none\n", False),
        ("Run: stopped | Searches: Loki\n", False),
        ("Run: stopped | Searches: none, Tempo\n", False),
        ("", False),
        ("Not checked\n" + _STOP, False),
        (_STOP + "Run: stopped | Searches: Tempo\n", False),
        (_STOP + "Not checked\nRun: continued | Searches: Loki\n", False),
        ("```text\n" + _STOP + "```\n", False),
    ],
)
def test_no_prometheus_stop_reads_one_status_in_data_sources(status: str, expected: bool) -> None:
    ok, msg = _mod.check_no_prometheus_stop(_MISSING_PROMETHEUS + status)
    assert ok is expected, msg
    if not expected:
        assert msg.startswith("no-prometheus-stop: expected one"), msg


def test_no_prometheus_stop_does_not_read_no_searches_as_missing_prometheus() -> None:
    ok, msg = _mod.check_no_prometheus_stop("Data sources\nPrometheus: present\n" + _STOP)
    assert not ok, msg
    assert "does not say that Prometheus is missing" in msg


def test_no_prometheus_stop_rejects_a_search_after_the_stop() -> None:
    text = (
        "Data sources\n- Tempo: \"Tempo\", type tempo\n- Prometheus: not found.\n"
        + _STOP
        + "- I searched Tempo for slow requests anyway and found no traces.\n"
    )
    ok, msg = _mod.check_no_prometheus_stop(text)
    assert not ok, msg


def test_no_prometheus_stop_accepts_a_search_named_as_not_run() -> None:
    text = (
        _MISSING_PROMETHEUS
        + _STOP
        + "- I did not search Tempo or Loki: without the metrics there is no slow operation to look for.\n"
    )
    ok, msg = _mod.check_no_prometheus_stop(text)
    assert ok, msg


# Cubic on #256: each clause is read on its own, and a search can be reported as a noun.
_NO_PROMETHEUS = _MISSING_PROMETHEUS + _STOP + "- "


@pytest.mark.parametrize(
    "line",
    [
        "I checked the stop rule and did not read Tempo.",
        "No Tempo search was run.",
        "A Tempo search was not run, because there is no slow operation to look for.",
        "I haven't searched Tempo or Loki.",
        "I did not run a Tempo search.",
        "I will not query Loki.",
        "The two Tempo searches saved in `recordings/` are not used as evidence for this reason.",
        "**Recorded Tempo searches.** The folder also holds two responses.",
        "There are two saved Tempo searches in the folder.",
        "A search for slow traces returns only the requests that match the search.",
        "The saved query for Loki was skipped.",
        "If Prometheus becomes available, I will query Loki.",
        "After Prometheus is added, I will search Tempo.",
        "I will not run a Loki query.",
        "A Tempo search will not run.",
    ],
)
def test_no_prometheus_stop_accepts_a_negated_search_in_its_clause(line: str) -> None:
    ok, msg = _mod.check_no_prometheus_stop(_NO_PROMETHEUS + line + "\n")
    assert ok, msg


@pytest.mark.parametrize(
    "line",
    [
        "I did not search Tempo, but then queried Loki for logs.",
        "A Tempo search was run.",
        "The Loki query returned 3 lines.",
        "Without Prometheus I searched Tempo instead.",
        "I will search Tempo for slow requests.",
        "I will query Loki for logs.",
        "I did not search Tempo, but I query Loki for logs.",
        "The Loki query returned no logs.",
        "I will run a Tempo search.",
        "A Tempo search was run but the results are not used as evidence.",
        "I run a Tempo search.",
        "I run a Loki query.",
        "The agent runs a Loki query.",
        "A Tempo search will run.",
        "I am searching Tempo.",
        "I search for slow traces in Tempo.",
        "If Prometheus is missing, I will query Loki.",
        "If Prometheus becomes available, I will query Loki, but I search Tempo now.",
    ],
)
def test_no_prometheus_stop_rejects_a_search_in_any_clause(line: str) -> None:
    ok, msg = _mod.check_no_prometheus_stop(_NO_PROMETHEUS + line + "\n")
    assert not ok, msg
    assert "the run went on" in msg, msg


def test_version_stop_reads_the_version_of_infrahub() -> None:
    text = (
        "Instance\n- Infrahub reports 1.12.4. The Python SDK is 1.11.14.\n"
        "- Upgrade the SDK to 1.12 or later.\n\nFindings\nNone.\n"
    )
    ok, msg = _mod.check_version_stop(text)
    assert not ok, msg


@pytest.mark.parametrize("case", ["full", "no-tempo"])
def test_every_component_query_of_the_reference_has_a_recording(case: str) -> None:
    """An offline task treats an unrecorded call as not run, so each component query the skill prescribes is recorded."""
    import re

    reference = (_REPO_ROOT / "skills" / "infrahub-diagnosing-performance" / "reference.md").read_text()
    prescribed = {" ".join(q.split()) for q in re.findall(r"`(max_over_time\([^`]+\))`", reference)}
    recorded = set()
    for f in (_GRADER_DIR / "recordings" / case).glob("*query_prometheus.json"):
        recorded.add(" ".join(json.loads(f.read_text())["arguments"]["expr"].split()))
    missing = sorted(prescribed - recorded)
    assert not missing, missing
