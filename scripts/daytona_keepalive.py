#!/usr/bin/env python3
"""Daytona keepalive for all tracked sandboxes.

Targets (see TARGETS): each entry has a regional API base, a sandbox id and a token file.
- persistent sandbox: resume/start if paused/stopped, else reset idle timer, and re-PATCH 24h timeout after a wake
- ephemeral sandbox: PATCH timeout_seconds=86400 (restarts the 24h countdown) - no pause/stop/wake_on_request possible

Log: Z:\\Hermes\\data\\ops\\daytona\\keepalive.log
"""
import json
import time
import urllib.error
import urllib.request

TOKEN_DIR = r"Z:\Hermes\data\ops\daytona"
LOG = TOKEN_DIR + r"\keepalive.log"

TARGETS = [
    # (api base, sandbox id, token file name, persistent?)
    # real entries look like:
    # ("https://api.us-east.daytona.com", "sbx_xxxxxxxxxxxxxxxxxxxxxxx-us-east-iad-2", "token16.txt", True),
    # ("https://api.eu-central.daytona.com", "sbx_yyyyyyyyyyyyyyyyyyyyyyy-eu-central-fra-1", "token2.txt", False),
]


def req(tok, base, method, path, data=None):
    h = {"Authorization": "Bearer " + tok}
    b = None
    if data is not None:
        b = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(base + path, data=b, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read()[:300].decode(errors="ignore")}
    except Exception as e:  # noqa: BLE001
        return 0, {"error": str(e)}


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()) + " " + msg + "\n")
    except Exception:
        pass


def handle(base, sid, tokfile, persistent):
    tok = open(TOKEN_DIR + "\\" + tokfile, encoding="utf-8").read().strip()
    st, d = req(tok, base, "GET", f"/sandboxes/{sid}")
    if st != 200:
        log(f"[{sid[:12]}] GET {st} {d}")
        return
    status = d.get("status")
    if persistent:
        if status in ("paused", "stopped", "pausing", "stopping", "assigned"):
            st2, _ = req(tok, base, "POST", f"/sandboxes/{sid}/resume", {})
            if st2 >= 400:
                st2, _ = req(tok, base, "POST", f"/sandboxes/{sid}/start", {})
            log(f"[{sid[:12]}] {status} -> resume/start {st2}")
            st4, _ = req(tok, base, "PATCH", f"/sandboxes/{sid}/lifecycle-policy",
                         {"timeout_seconds": 86400, "wake_on_request": True})
            log(f"[{sid[:12]}] resume -> patched 86400 {st4}")
        else:
            st3, _ = req(tok, base, "POST", f"/sandboxes/{sid}/reset-idle-timer", None)
            log(f"[{sid[:12]}] {status} reset-idle-timer {st3}")
    else:
        # ephemeral: only the timeout can be rolled (pause/stop/wake_on_request require persistent)
        st5, d5 = req(tok, base, "PATCH", f"/sandboxes/{sid}/lifecycle-policy", {"timeout_seconds": 86400})
        lp = d5.get("lifecycle_policy", {}) if isinstance(d5, dict) else {}
        log(f"[{sid[:12]}] {status} roll timeout=86400 {st5} -> {lp.get('timeout_at')}")


def main():
    for base, sid, tokfile, persistent in TARGETS:
        try:
            handle(base, sid, tokfile, persistent)
        except Exception as e:  # noqa: BLE001
            log(f"[{sid[:12]}] error {e}")


if __name__ == "__main__":
    main()
