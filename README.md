# Daytona × BNT mining — operator notes

What this is: a fleet of **Daytona cloud sandboxes** used to mine **BNT** (Blocknet) with
[seine](https://github.com/zpalmtree/seine), created and kept alive from one Windows host
via the Daytona REST API. One `dtn_…` API key = one **organization** = one sandbox.

Everything below was done for real on this fleet (85 sandboxes at the time of writing).
No step is theoretical.

---

## TL;DR — the loop

1. `POST /sandboxes` with `cpu 16 / cores_max 64 / memory_mib 16384 / persistent true` and a
   `lifecycle_policy` of `{timeout_seconds: 86400, wake_on_request: true, idle_expiry_seconds: -1}`.
2. Poll `GET /sandboxes/{id}` until `status == running`.
3. Exec into the box (toolbox) → download `super.sh`, `seine` v3, `cf-relay-bridge.py`, verify
   sha256 → `./super.sh --pool-worker w<8hex>`.
4. Install a boot hook: the base image has **no systemd** and PID 1 is
   `/usr/local/bin/daytona python3` → wrap `python3` so a boot re-launches `super.sh`
   (plus a real `seine-miner.service` + symlink for images that do have systemd).
5. A **5-minute cron** runs a keepalive: `running` → `POST /reset-idle-timer`;
   `paused/stopped` → `POST /resume` then `POST /start` fallback → re-`PATCH timeout_seconds 86400`.
6. Check the fleet: statuses + `pgrep -fc 'seine --pool-url'` + last `STATS` line of
   `/root/.seine-supervisor/seine.log`.

---

## 1. API basics

- Base: `https://api.daytona.com` (works for most calls) or regional
  `https://api.<region>.daytona.com` — seen: `api.us-east.daytona.com`, `api.eu-central.daytona.com`.
- Auth: `Authorization: Bearer dtn_…` (API key, no expiry).
- `GET /sandboxes` is **410 GONE** → use `GET /sandboxes/search?limit=50`.
- Region of a new box is chosen by the platform (us-east-iad-2, us-east-ric-1, us-east-ash-1,
  eu-central-fra-1 …). The create response carries `toolbox_proxy_url`.

Plan limits (read from `GET /orgs/{org}/limits`):
`concurrent sandboxes 100`, `max_cores 64`, `max_memory_mib 32768`, `max_timeout_seconds 86400`.

## 2. Create a sandbox

```http
POST /sandboxes
{
  "cpu": 16,
  "cores_max": 64,
  "memory_mib": 16384,
  "persistent": true,
  "labels": {"purpose": "bnt"},
  "lifecycle_policy": {
    "timeout_seconds": 86400,
    "wake_on_request": true,
    "idle_expiry_seconds": -1
  },
  "wait_seconds": 3
}
```

→ `202` with `id`, `status: running` (can also be `booting` for ~10–20 s), `image: daytona-base`,
`lifecycle_policy`, `toolbox_proxy_url`, and an `access_token`.

**Verify:** `GET /sandboxes/{id}` → expect
`cpu: 16.0, cores_max: 64.0, memory_mib: 16384, persistent: true, lifecycle_policy.timeout_seconds: 86400`.

## 3. Lifecycle — what the 24 h really does

- `timeout_seconds` max is **86400** (24 h).
- **`reset-idle-timer` does NOT move `timeout_at`.** `timeout_at` is fixed at create/PATCH time.
  So the box *will* hit the timeout — that is by design.
- `on_timeout: pause` (default for persistent Linux): the box goes `pausing` → `paused` —
  **memory, processes and disk are saved**, it is *not* deleted.
- Wake it: `POST /sandboxes/{id}/resume` (from `paused`, restores memory),
  `POST /sandboxes/{id}/start` (from `stopped`, cold boot, disk kept).
  `wake_on_request: true` also lets any authenticated toolbox/SSH request wake it.
- The keepalive cron sees `paused` → `resume` → re-`PATCH {"timeout_seconds": 86400}` (new 24 h).
  Net effect: the box sleeps for ≤5 min once per 24 h, then continues with its miner intact.

**Ephemeral sandboxes (`persistent: false`)** are different:
`on_timeout` may only be `delete`; `pause`/`stop`/`wake_on_request` return **400**
("requires a persistent sandbox"); `PATCH /sandboxes/{id}` persistent → **405**.
If you need lifecycle control: delete the ephemeral box and create a persistent one.

## 4. Exec inside a sandbox (toolbox)

```http
POST /sandboxes/{id}/access-token
{"operations": ["toolbox", "toolbox:exec", "toolbox:fs"], "ttl_seconds": 3600}
```
→ `access_token` (`dtnv_…`). Then:

```http
POST {toolbox_proxy_url}/{sandbox_id}/processes?waitMs=120000&logs=text
{"kind": "exec", "shellCommand": "nproc; free -m | head -2; python3 --version"}
```

`201`; output is in `logs.frames[].data`, plus `exitCode`. Runs as **root**, cwd `/root`.

## 5. Deploy the miner

Files under `/opt/seine/` (sha256 checked before use):

| file | sha256 | source |
|---|---|---|
| `super.sh` | `<sha256>` | `<your super.sh URL>` |
| `seine` (v3, 0% devfee) | `<sha256>` | `<your seine v3 URL>` |
| `cf-relay-bridge.py` | `<sha256>` | `<your bridge URL>` |

```bash
mkdir -p /opt/seine && cd /opt/seine
curl -fsSL <super.sh> -o super.sh   && echo '<sha>  super.sh' | sha256sum -c -
curl -fsSL <seine>   -o seine       && echo '<sha>  seine'   | sha256sum -c -
curl -fsSL <bridge>  -o cf-relay-bridge.py && echo '<sha>  cf-relay-bridge.py' | sha256sum -c -
chmod +x super.sh seine
./super.sh --pool-worker w1a2b3c4d
```

`super.sh` does, in order: installs `supervisor` (apt, or a `python3 -m venv` + pip fallback) →
writes `/root/.seine-supervisor/supervisord.conf` (`autostart=true`, `autorestart=true`,
`startsecs=5`) → starts the program `seine-miner` = `/bin/bash /opt/seine/super.sh --service-child`
→ which runs `seine` against the local relay bridge (`127.0.0.1:33333`) →
`<your relay URL>` → `bntpool.com:3333`.
It also writes `/etc/rc.local` for boot — **that file is not executed in this image**.

Miner line (example): `/opt/seine/seine --pool-url stratum+tcp://127.0.0.1:33333 --address <BNT addr> --cpu-memory-reserve-percent 0 --cpu-page-mode auto --pool-worker <w…>`.

Rate observed per box: ~9–27 H/s depending on load (16-core box). `STATS` line looks like:
`STATS elapsed=390.3s hashes=5678 rate=14.548 H/s templates=6 submitted=15 stale=0 accepted=15 deferred=0 dropped=0`.

## 6. Auto-start on boot / auto-restart

**Auto-restart** is already covered by supervisord (`autorestart=true`).

**Auto-start** needed a hack: the base image (`daytona-base`) has *no systemd* — `systemctl` not
found; PID 1 is `/usr/local/bin/daytona python3`. So:

1. Move the real interpreter: `mv /usr/local/bin/python3 /usr/local/bin/python3.real`
2. Write `/usr/local/bin/python3`:

```bash
#!/bin/bash
if [ -f /etc/seine-autostart ] && ! pgrep -f 'supervisord.*seine-supervisor' >/dev/null 2>&1 \
   && [ -x /opt/seine/super.sh ]; then
  nohup /bin/bash /opt/seine/super.sh >/var/log/seine-autostart.log 2>&1 &
fi
exec /usr/local/bin/python3.real "$@"
```

3. `chmod +x /usr/local/bin/python3; touch /etc/seine-autostart`
4. (for images that *do* have systemd) write `/etc/systemd/system/seine-miner.service`
   (`Type=forking`, `ExecStart=/bin/bash /opt/seine/super.sh`, `Restart=always`), and
   symlink it into `/etc/systemd/system/multi-user.target.wants/`.

**Proof**: `POST /sandboxes/{id}/restart` → status `stopping` → `running` →
`pgrep -fc 'seine --pool-url'` = 1, `supervisord` + `seine` + bridge all up,
`/var/log/seine-autostart.log` shows `seine-miner: started`.

## 7. Keepalive cron (every 5 min)

`daytona_keepalive.py` holds a `TARGETS` list: `(api base, sandbox id, token file name, persistent)`.

Per target:
- `GET /sandboxes/{id}` → status
- `persistent` and status in `paused/stopped/pausing/stopping/assigned` →
  `POST /resume` (fallback `POST /start`) → then `PATCH /lifecycle-policy {"timeout_seconds": 86400, "wake_on_request": true}`
- otherwise → `POST /reset-idle-timer`
- **ephemeral** → `PATCH /lifecycle-policy {"timeout_seconds": 86400}` (only way to keep it alive)

Log line example: `2026-12-31 01:43:25 UTC [sbx_S9SayZv8] running reset-idle-timer 200`.
Orchestrated by a Hermes cron job (`daytona-keepalive`, `*/5 * * * *`).

## 8. Cost / lifetime

- Each org gets a one-time **$200 free credit** (Starter plan; $100 for email verify + $100 for
  adding a card, per Daytona pricing page). No monthly reset.
- Rates: `$0.0504/vCPU-hour` + `$0.0162/GiB-hour` memory + `$0.000108/GiB-hour` disk after 5 GiB.
- Our spec: `cpu 16` cores = **32 vCPU** (1 core = 2 vCPUs) + 16 GiB → **≈ $1.87/h** → 200 / 1.87
  ≈ **107 h ≈ 4.4 days** of continuous running (if billing counts 16 vCPU instead: ≈ $1.07/h ≈ 188 h ≈ 7.8 days).
- Running out of credit → `POST /start` returns **402 `ORG_SUSPENDED`** ("organization is suspended").
  The box is `stopped` (disk kept, not deleted). Keepalive keeps retrying; top-up → it starts again.
- Sandboxes that were already suspended (observed): tokens 4, 7, 10, 15 — `402` on every tick.
- Billing endpoints (`/orgs/{org}/billing/balances`, `/plan`, `/usage-periods`) return **401**
  to a `dtn_` key — they need a dashboard JWT.

## 9. Verify (per box, 10 seconds)

```bash
pgrep -fc 'seine --pool-url'                                  # expect: 1
tail -1 /root/.seine-supervisor/seine.log | cut -c1-140       # STATS … rate=… accepted=…
/usr/bin/supervisorctl -c /root/.seine-supervisor/supervisord.conf status   # RUNNING
```

Fleet-wide:
`for each TARGET: GET /sandboxes/{id}` → count `running` vs `stopped`;
for the stopped ones, `POST /start` → 402 `ORG_SUSPENDED` explains it.

## 10. DON'Ts (all of these bit us for real)

1. **Don't create `persistent: false` (ephemeral) if you need lifecycle control** —
   `on_timeout` is forced to `delete` (box is destroyed, not paused);
   `pause`/`stop`/`wake_on_request` → 400; `persistent` can't be flipped (PATCH /sandboxes/{id} → 405);
   you must delete and create a persistent replacement.
2. **Don't skip `cores_max`.** Set `cpu: 16`, `cores_max: 64` (burst limit) — otherwise you get the
   default size and lower burst.
3. **Don't expect `reset-idle-timer` to extend `timeout_at`.** It does not. The box will pause at
   the deadline; that's fine — the cron resumes it and re-PATCHes `timeout_seconds`.
4. **Don't call `GET /sandboxes`** → `410 GONE`. Use `/sandboxes/search?limit=50`.
5. **Don't `PATCH /sandboxes/{id}`** → `405 METHOD_NOT_ALLOWED`. Only `/lifecycle-policy`.
6. **Don't deploy before `status == running`.** Poll `GET /sandboxes/{id}` first — some boxes sit
   in `booting` for 10–20 s and exec fails.
7. **Don't trust a download without sha256 check.** Verify super.sh, seine and bridge against the
   sha256 published with them.
8. **Don't leave a stale `cf-relay-bridge.py` on `127.0.0.1:33333`.** A previous bridge keeps
   the port, the new one never becomes ready → `Relay bridge did not become ready` and the miner
   stays EXITED. Fix: `pkill -f cf-relay-bridge.py` → `supervisorctl restart seine-miner`.
   (This actually happened on token13 — miner dead ~7 h until we killed the stale bridge.)
9. **Don't assume systemd exists.** `daytona-base` has no `systemctl`; `/etc/rc.local` written by
   super.sh is dead code. Without the `python3` wrapper hook, a restart leaves the box without a miner
   (it *will* look `running`).
10. **Don't use `/usr/bin/python3` and `/usr/local/bin/python3` interchangeably.** The image ships
    `/usr/local/bin/python3` 3.12; `apt install supervisor` brings `/usr/bin/python3` 3.13. Supervisord
    ends up running on `/usr/bin/python3` (that's fine — don't "fix" it).
11. **Don't reuse a `--pool-worker` name.** Each box gets a unique `w<8hex>` id
    (same id on two boxes muddles pool accounting).
12. **Don't commit `token*.txt` / `dtn_…` keys** to this (or any) repo — the scripts only hold
    *file names* (`token16.txt`), never the value.
13. **Don't `POST /resume` a box that is `stopped`** → `409` ("stopped, not resumable — must be paused").
    Use `/start` for `stopped`, `/resume` for `paused`.
14. **Don't reuse `/sandboxes/{id}/usage`** → `410` (retired; it prints the org id in the error text,
    which is how you get the org id for `/orgs/{org}/limits`).
15. **Don't forget `wake_on_request: true`** on persistent boxes: with it, any toolbox/SSH request
    resumes a paused box even without the cron.
16. **Don't skip `access-token` scopes.** `{"operations":["toolbox","toolbox:exec","toolbox:fs"]}` —
    without it the toolbox exec returns 401.
17. **Don't call `/orgs/{org}/billing/*` with a `dtn_` key** → 401; it needs a dashboard JWT.
    `/orgs/{org}/limits` and `/usage/budget` do work with the API key.

## 11. Files in this repo

| file | role |
|---|---|
| `scripts/daytona_create.py` | create sandbox (spec above) + add to keepalive TARGETS + one live tick |
| `scripts/daytona_exec.py` | mint access-token, find `toolbox_proxy_url`, exec a shell command, return logs |
| `scripts/daytona_keepalive.py` | the 5-min keepalive (persistent vs ephemeral branches) |
| `scripts/autostart_hook.sh` | the `python3` wrapper + systemd unit (run once inside the box) |

## 12. Timeline of real gotchas (for future debugging)

- 2026-12-30 19:44 UTC → first 10 mining boxes created (16c/16G, cores_max 64), miners deployed.
- 2026-12-31 01:42 UTC → 4 early boxes (tokens 4/7/10/15) `stopped`; `POST /start` → 402
  `ORG_SUSPENDED` (their org credits gone). Everything else running.
- 2026-12-31 ~02:00 UTC → token13 miner dead since 18:41 UTC: stale `cf-relay-bridge.py` holding
  33333 → killed → `supervisorctl restart seine-miner` → back to 12 H/s.
- 2026-12-31 09:00 UTC → fleet at 85 targets; 81 running, 81/81 miners alive, 4 ORG_SUSPENDED.
