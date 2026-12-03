# Handoff: 0030-t1 — HTTPS control UI on 443 (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0030 · **Spec:** docs/specs/0030-https-control.md · **Plan:** docs/plans/0030-https-control.md (task T1)
- **Branch:** orch/0030-t1-https-control · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 363d12c (includes 0029: control port 3502, `DEFAULT_PORT` constant, installer port preflight)
- **Port (if running a server):** 5500
- **Status:** open

## Goal
Visualz serves the control UI and API over TLS on port 443 with a Let's Encrypt certificate for `videopc.creativeranges.org`, issued and renewed by certbot through the Cloudflare DNS-01 challenge. Plain HTTP on 3502 keeps working unchanged as the offline fallback. Without TLS options, an install behaves exactly as today.

## Context you need
- Spec: `docs/specs/0030-https-control.md` (Decisions, G1–G5, Constraints, AC1–AC6).
- Plan: `docs/plans/0030-https-control.md` T1 (owned files and certbot notes).
- The server binds with aiohttp `web.TCPSite(runner, "0.0.0.0", self.port)` in `visualz/server/__init__.py`. Add a second TCPSite with an `ssl.SSLContext`.
- Installer and unit: `deploy/install.sh`, `deploy/visualz.service`. Their 0029 port preflight must still work.
- The DNS record already exists (lead, via the cf CLI). The lead installs the Cloudflare token on the box at deploy time.

## Scope
- **In:**
  - TLS listener with cert reload (SIGHUP or file-change; pick one and justify it)
  - TLS status and links in stage status
  - `--tls-cert`, `--tls-key`, `--tls-port` (default 443) flags
  - certbot deploy hook in `deploy/tls/`
  - installer options to enable TLS given a hostname and a credentials file path
  - `AmbientCapabilities=CAP_NET_BIND_SERVICE`
  - tests
  - HTTPS section in `docs/guides/x86-setup.md`
- **Out:**
  - HTTP→HTTPS redirect
  - authentication
  - the Pi
  - dynamic DNS
  - creating Cloudflare tokens or records
  - any real certbot or network call in tests (use fakes)
- **Files you own:** listed in plan T1, plus your own 0030-t1 handoff files.
- **Do not touch:** `visualz/gl/**`, `visualz/schema/profiles.py`, `visualz/render/**` (0031 owns them), `visualz/dmx/**`, `web/**`, the ledger.

## Acceptance criteria
- [ ] Spec AC4–AC6 covered by tests:
  - TLS failure (missing, expired or unreadable cert) leaves the stage and HTTP running, and the status reports it.
  - A non-TLS install is unchanged.
  - The unit gains only the one capability.
- [ ] The control UI's websocket works over `wss://` when the page is served over https. Check `web/` uses a protocol-relative ws URL. If it doesn't, report it in Open questions (`web/` isn't yours).
- [ ] The guide gives exact commands for the lead to run AC1–AC3 on videopc:
  - apt packages
  - `/etc/visualz/cloudflare.ini` (root 0600, token never echoed)
  - `certbot certonly --dns-cloudflare ...`
  - the installer TLS options
  - `certbot renew --dry-run`
  - the offline note
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- Ubuntu 26.04 on videopc runs Python 3.14. Code must stay 3.11-compatible for the Pi.
- Never log or print the token or key material.
- GBrain: `projects/visualz-pi-installer-pr-8` (installer design).

## Open questions
None.

---
## Receiver ack

I will add optional HTTPS alongside the existing HTTP listener, isolate TLS failures, reload changed certificates without restarting the stage, and expose TLS status and links. I will add certbot installer support, a renewal hook, tests and the x86 guide within T1 ownership. No live deployment or credentials access is needed. On-device AC1–AC3 remain for the lead. GBrain read: projects/visualz-pi-installer-pr-8. No open questions.

---
## Return
