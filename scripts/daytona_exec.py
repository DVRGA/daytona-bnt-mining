#!/usr/bin/env python3
"""Minimal Daytona toolbox exec helper.

Usage: python daytona_exec.py <tokenfile> <sandbox_id> "<shell command>" [wait_ms]
Prints exit code and combined logs.
"""
import json
import sys
import urllib.request

OPS = r"Z:\Hermes\data\ops\daytona"
BASE = "https://api.daytona.com"


def call(url, data=None, method=None, tok=None):
    h = {"Authorization": "Bearer " + tok, "Content-Type": "application/json"} if data is not None else {"Authorization": "Bearer " + tok}
    b = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=b, headers=h, method=method or ("POST" if b is not None else "GET"))
    try:
        with urllib.request.urlopen(r, timeout=120) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", 0), {"err": (e.read()[:400].decode(errors="ignore") if hasattr(e, "read") else str(e))}


def mint(token_file, sid):
    key = open(OPS + "\\" + token_file, encoding="utf-8").read().strip()
    st, d = call(f"{BASE}/sandboxes/{sid}/access-token",
                 {"operations": ["toolbox", "toolbox:exec", "toolbox:fs"], "ttl_seconds": 3600}, "POST", key)
    return d.get("access_token") or d.get("accessToken"), d


def exec_cmd(token_file, sid, cmd, wait_ms=120000):
    tok, minted = mint(token_file, sid)
    st, d = call(f"{BASE}/sandboxes/{sid}", None, "GET", open(OPS + "\\" + token_file).read().strip())
    proxy = d.get("toolbox_proxy_url")
    url = f"{proxy}/{sid}/processes?waitMs={wait_ms}&logs=text"
    st, r = call(url, {"kind": "exec", "shellCommand": cmd}, "POST", tok)
    out = ""
    try:
        for fr in r.get("logs", {}).get("frames", []):
            out += fr.get("data", "")
    except Exception:  # noqa: BLE001
        pass
    return st, r.get("exitCode"), out, r


if __name__ == "__main__":
    tf, sid, cmd = sys.argv[1], sys.argv[2], sys.argv[3]
    wm = int(sys.argv[4]) if len(sys.argv) > 4 else 120000
    st, rc, out, raw = exec_cmd(tf, sid, cmd, wm)
    print("HTTP", st, "exit", rc)
    print(out[:4000])
    if not out:
        print(json.dumps(raw)[:500])
