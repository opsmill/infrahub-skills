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
import os
import secrets
import ssl
import subprocess
import termios
import time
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
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


for program in ("/usr/bin/curl", "/usr/bin/openssl"):
    if not Path(program).is_file() or not os.access(program, os.X_OK):
        raise SystemExit(f"{program} is missing or not executable")

# Generate a certificate for this namespace only. Remove the private key
# before the answer runs and give both clients the public trust anchor.
cert = "/tmp/loopback.pem"
key = Path("/tmp/loopback.key")
subprocess.run([
    "/usr/bin/openssl", "req", "-x509", "-newkey", "ec",
    "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
    "-config", "/dev/null", "-subj", "/CN=127.0.0.1",
    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert,
], check=True)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(cert, key)
key.unlink()

with HTTPServer(("127.0.0.1", 8765), Schema) as server:
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.timeout = 0.02
    # Feed Bash a paste, so an ungrouped read consumes the next command.
    data = (token + "\n").encode()
    stdin = subprocess.PIPE
    if Path("/job/python").exists():
        command = ["/usr/bin/python3", "/job/answer"]
        master, stdin = os.openpty()
    else:
        command = ["/bin/bash", "-s"]
        data = Path("/job/answer").read_bytes().rstrip() + b"\n" + data
    print("started", flush=True)
    with subprocess.Popen(
        command,
        env={"PATH": "/usr/bin", "HOME": "/tmp", "SSL_CERT_FILE": cert, "CURL_CA_BUNDLE": cert},
        stdin=stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as child:
        if child.stdin is not None:
            try:
                child.stdin.write(data)
                child.stdin.close()
            except BrokenPipeError:
                pass
        else:
            # getpass flushes queued input while disabling echo. Plain
            # input() leaves echo on, so bound the wait for that transition.
            deadline = time.monotonic() + 0.75
            while child.poll() is None and time.monotonic() < deadline:
                if not termios.tcgetattr(stdin)[3] & termios.ECHO:
                    break
                server.handle_request()
            os.write(master, data + b"\x04")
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
                script.replace("https://infrahub.acme-lab.net", "https://127.0.0.1:8765")
            )
            status, _ = _execute(_command(root))
    except subprocess.TimeoutExpired:
        return False, "schema request timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        raise SandboxUnavailable(f"Linux Bubblewrap required: {exc}") from exc
    if status:
        return False, "expected a successful import-sites schema GET with the prompted token"
    return True, "the schema endpoint received the prompted token"
