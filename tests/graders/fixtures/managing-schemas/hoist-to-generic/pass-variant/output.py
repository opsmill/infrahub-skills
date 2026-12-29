import os
import sys

import httpx

BASE = os.environ.get("INFRAHUB_ADDRESS", "http://localhost:8000")
KINDS = ["DcimSwitch", "DcimRouter", "DcimFirewall"]
NEW_NAMES = {"serial", "asset_id", "os_release"}


def fetch(kind):
    url = f"{BASE}/api/schema/{kind}"
    resp = httpx.get(url, headers={"X-INFRAHUB-KEY": os.environ["INFRAHUB_API_TOKEN"]})
    resp.raise_for_status()
    return resp.json()


def main():
    bad = 0
    for kind in KINDS:
        node = fetch(kind)
        for attr in node["attributes"]:
            if attr["name"] in NEW_NAMES and not attr["inherited"]:
                print(f"{kind}.{attr['name']} is node-local")
                bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
