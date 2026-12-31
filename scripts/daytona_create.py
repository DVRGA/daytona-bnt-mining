#!/usr/bin/env python3
"""Create a BNT-miner Daytona sandbox per token file and wire it into the keepalive.

Usage: python daytona_create.py token16.txt [token17.txt ...]
Spec: cpu 16 cores, cores_max 64 (burst), memory 16384 MiB, persistent, 24h timeout + wake.
"""
import json
import sys
import time
import urllib.request

OPS = r"Z:\Hermes\data\ops\daytona"
SCRIPT = r"Z:\Hermes\data\scripts\daytona_keepalive.py"
SCRIPT_COPY = OPS + r"\keepalive.py"
BASE = "https://api.daytona.com"
REGION_BASE = {"us-east": "https://api.us-east.daytona.com", "eu-central": "https://api.eu-central.daytona.com"}

BODY = {
    "cpu": 16, "cores_max": 64, "memory_mib": 16384, "persistent": True,
    "labels": {"purpose": "bnt"},
    "lifecycle_policy": {"timeout_seconds": 86400, "wake_on_request": True, "idle_expiry_seconds": -1},
    "wait_seconds": 3,
}


def call(key, url, data=None, method=None):
    h = {"Authorization": "Bearer " + key}
    b = None
    if data is not None:
        b = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=b, headers=h, method=method or ("POST" if b is not None else "GET"))
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", 0), {"err": (e.read()[:400].decode(errors="ignore") if hasattr(e, "read") else str(e))}


def base_for(region):
    for k, v in REGION_BASE.items():
        if region.startswith(k):
            return v
    return BASE


def main(tokens):
    script = open(SCRIPT, encoding="utf-8").read()
    for tf in tokens:
        key = open(OPS + "\\" + tf, encoding="utf-8").read().strip()
        st, d = call(key, BASE + "/sandboxes", BODY, "POST")
        sid = d.get("id")
        print(tf, "create", st, sid, d.get("region_id"), d.get("status"), d.get("err") or d.get("message") or "")
        if not sid:
            continue
        # wait until running (max ~60s)
        for _ in range(20):
            st2, d2 = call(key, f"{BASE}/sandboxes/{sid}")
            if d2.get("status") == "running":
                break
            time.sleep(3)
        st2, d2 = call(key, f"{BASE}/sandboxes/{sid}")
        region = d2.get("region_id", "")
        print("  detail", st2, "status", d2.get("status"), "cpu", d2.get("cpu"), "cores_max", d2.get("cores_max"),
              "mem", d2.get("memory_mib"), "pers", d2.get("persistent"), "lp", (d2.get("lifecycle_policy") or {}).get("timeout_seconds"))
        base = base_for(region)
        line = f'    ("{base}", "{sid}", "{tf}", True),'
        if sid not in script:
            anchor = "]\n\n\ndef req("
            script = script.replace(anchor, line + "\n" + anchor, 1)
            print("  added", line.strip())
    open(SCRIPT, "w", encoding="utf-8").write(script)
    open(SCRIPT_COPY, "w", encoding="utf-8").write(script)
    import subprocess
    subprocess.run([sys.executable, SCRIPT], check=False)
    log = open(OPS + r"\keepalive.log", encoding="utf-8").read().splitlines()
    for l in log[-len(tokens) - 1:]:
        print("LOG", l)


if __name__ == "__main__":
    main(sys.argv[1:] or ["token16.txt"])
