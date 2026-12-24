"""Fake HTTP session for the dcimdb adapter tests, built from the redacted captures."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "dcimdb"
PAGES = {
    (("cursor", ""), ("role", "")): "devices_page1.json",
    (("cursor", "c2"), ("role", "")): "devices_page2.json",
    (("cursor", ""), ("role", "core")): "devices_role_core_page1.json",
    (("cursor", "c2"), ("role", "core")): "devices_role_core_page2.json",
}


class FakeResponse:
    def __init__(self, body: dict) -> None:
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}
        self._body = body

    def json(self) -> dict:
        return self._body

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}
        self.calls: list[str] = []

    def get(self, url, params=None, timeout=None):
        query = dict(parse_qsl(urlsplit(url).query))
        query.update({k: str(v) for k, v in (params or {}).items()})
        key = (("cursor", query.get("cursor", "")), ("role", query.get("role", "")))
        self.calls.append(PAGES[key])
        return FakeResponse(json.loads((FIXTURES / PAGES[key]).read_text()))
