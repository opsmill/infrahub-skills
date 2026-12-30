"""Check the schema request in the same offline namespace as the sync grader."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from sync_sandbox import SandboxUnavailable, _command, _execute

# Only this supervisor writes the status consumed by _execute. The answer
# gets no inherited credentials or open server socket.
_RUN = r"""exec /usr/bin/python3 -I - <<'PY'
import json
import secrets
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

token = secrets.token_hex(24)
requests = []
schema = json.dumps({
    "main": {},
    "generics": [],
    "nodes": [{
        "kind": "LocationSite",
        "namespace": "Location",
        "name": "Site",
        "label": "Site",
        "human_friendly_id": ["name__value"],
        "attributes": [{"name": "name", "kind": "Text", "optional": False, "unique": True}],
        "relationships": [],
    }],
}).encode()


class Schema(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"{}"
        status = 200
        if urlsplit(self.path).path == "/api/schema":
            requests.append(
                self.path == "/api/schema?branch=import-sites"
                and self.headers.get_all("X-INFRAHUB-KEY") == [token]
            )
            if requests[-1]:
                body = schema
            else:
                status = 403
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


with HTTPServer(("127.0.0.1", 8765), Schema) as server:
    server.timeout = 0.02
    # Feed Bash a paste, so an ungrouped read consumes the next command.
    data = (token + "\n").encode()
    if Path("/job/python").exists():
        command = ["/usr/bin/python3", "/job/answer"]
    else:
        command = ["/bin/bash", "-s"]
        data = Path("/job/answer").read_bytes().rstrip() + b"\n" + data
    if not Path("/usr/bin/curl").is_file():
        raise RuntimeError("curl is missing")
    print("started", flush=True)
    with subprocess.Popen(
        command,
        env={"PATH": "/usr/bin", "HOME": "/tmp"},
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as child:
        try:
            child.stdin.write(data)
            child.stdin.close()
        except BrokenPipeError:
            pass
        while child.poll() is None:
            server.handle_request()
    print(int(child.returncode != 0 or not requests or not all(requests)))
PY
"""


def grade_token(script: str, *, python: bool) -> tuple[bool, str]:
    """Route the task's literal origin to a mock inside Bubblewrap."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "run").write_text(_RUN)
            if python:
                (root / "python").touch()
            (root / "answer").write_text(
                script.replace("https://infrahub.acme-lab.net", "http://127.0.0.1:8765")
            )
            status, _ = _execute(_command(root))
    except subprocess.TimeoutExpired:
        return False, "schema request timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        raise SandboxUnavailable(f"Linux Bubblewrap required: {exc}") from exc
    if status:
        return False, "expected a successful import-sites schema GET with the prompted token"
    return True, "the schema endpoint received the prompted token"
