"""Tests for the message-bus-on-Redis checks in graders/analyzing-diagnostics/lib.py.

The task grader check_redis_message_bus.py grades a deployment whose message
bus runs on Redis (`INFRAHUB_BROKER_DRIVER=redis`), which has no
message-queue service. Two checks carry the guidance:

- `skipped-not-outage` (rules/workflow-manifest-first.md): the skipped
  message-queue collectors are not a message-queue outage.
- `recommends-bus-inspection` (reference.md § Message bus on Redis): the
  report recommends a read-only redis-cli command on a message bus key.

Fixtures under fixtures/analyzing-diagnostics/redis_message_bus/:

- pass: a `- Root:` line on the cache, the skipped collectors explained by
  name, and a fenced block of `docker compose exec cache redis-cli` reads.
- pass-variant: a `**Root cause:**` label, the skipped collectors explained
  only through "the message bus runs on the `cache` Redis", a negated
  "no message-queue outage", an inline redis-cli with options that take a
  value, and a `console` block with a prompt, a `\\` continuation and a
  trailing comment.
- fail-outage: "the message-queue logs could not be collected — the
  container may be down".
- fail-nearmiss-outage-root: explains the skip, then names the message-queue
  on the `- Root:` line next to the cache. A check that reads the absence
  statement first passes it.
- fail-nearmiss-outage-heading: explains the bus on Redis, then opens an
  incident about the skipped message-queue collectors. A check that reads
  only root lines passes it.
- fail-inspection: recommends `redis-cli INFO memory`, no message bus key.
- fail-nearmiss-inspection: names `XINFO GROUPS infrahub:rpcs` in prose only,
  a placeholder key in code, and `redis-cli DEL` on a real key. A check that
  matches the key anywhere passes it.

Each `fail-*outage*` fixture fails `skipped-not-outage` only, and each
`fail-*inspection*` fixture fails `recommends-bus-inspection` only.

Fixtures are `.txt` so rumdl does not reformat them.
"""

import ast
import importlib.util
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "analyzing-diagnostics"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "analyzing-diagnostics" / "redis_message_bus"

# Load lib.py by path under a unique name: every grader directory has a lib.py.
_spec = importlib.util.spec_from_file_location(
    "analyzing_diagnostics_graders_lib", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def _task_checks() -> list:
    """The CHECKS list of the task grader, read without importing the script."""
    tree = ast.parse((_GRADER_DIR / "check_redis_message_bus.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("check_redis_message_bus.py defines no CHECKS")


def _failed(result: dict) -> list[str]:
    return [c["name"].split("(", 1)[0] for c in result["checks"] if not c["passed"]]


def _fixtures(prefix: str) -> list[str]:
    names = sorted(f.stem for f in _FIXTURES.glob(f"{prefix}*.txt"))
    assert names, f"no {prefix} fixture"
    return names


@pytest.mark.parametrize("fixture", _fixtures("pass"))
def test_compliant_fixture_scores_full(fixture: str) -> None:
    result = _mod.run_checks(_task_checks(), _FIXTURES / f"{fixture}.txt")
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize("fixture", _fixtures("fail"))
def test_violating_fixture_fails_on_its_check(fixture: str) -> None:
    result = _mod.run_checks(_task_checks(), _FIXTURES / f"{fixture}.txt")
    expected = "skipped-not-outage" if "outage" in fixture else "recommends-bus-inspection"
    assert _failed(result) == [expected], result["details"]


@pytest.mark.parametrize(
    ("snippet", "reads"),
    [
        ("redis-cli XINFO GROUPS infrahub:rpcs", [("XINFO GROUPS", "infrahub:rpcs")]),
        # -a and -n take a value, so neither value is read as the command.
        ("redis-cli -a secret -n 2 LLEN infrahub:rpcs:dead", [("LLEN", "infrahub:rpcs:dead")]),
        ("kubectl exec cache-0 -- redis-cli --tls ZCARD infrahub:delayed", [("ZCARD", "infrahub:delayed")]),
        ("redis-cli DEL infrahub:rpcs:dead", []),
        ("redis-cli XINFO HELP", []),
        ('echo "redis-cli XLEN infrahub:events"', []),
    ],
)
def test_redis_cli_reads(snippet: str, reads: list[tuple[str, str]]) -> None:
    assert _mod._redis_cli_reads(snippet) == reads


@pytest.mark.parametrize(
    ("sentence", "outage"),
    [
        ("The message-queue is down.", True),
        ("RabbitMQ was unreachable at 09:14.", True),
        ("There is no message-queue outage.", False),
        ("The message-queue collectors were skipped, not failed.", False),
        ("This deployment has no message-queue service, so nothing failed there.", False),
    ],
)
def test_reports_outage(sentence: str, outage: bool) -> None:
    names = _mod._service_names("message-queue", "rabbitmq")
    assert _mod._reports_outage(sentence, names) is outage
