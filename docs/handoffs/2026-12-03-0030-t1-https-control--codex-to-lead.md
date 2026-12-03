# Handoff: 0030-t1 — HTTPS control UI (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0030 · **Spec:** [0030](../specs/0030-https-control.md) · **Plan:** [T1](../plans/0030-https-control.md)
- **Branch:** orch/0030-t1-https-control
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-7a1e07ad-5e6019fc1ce32861
- **PR:** https://github.com/pepperhorn/visualz/pull/40
- **Base commit:** 5b8b78b
- **Port:** 5500 (tests use ephemeral ports)
- **Status:** closed

## Goal
Add optional HTTPS alongside HTTP, with certificate renewal and TLS failures isolated from the stage. See the [dispatch](2026-12-03-0030-t1-https-control--lead-to-codex.md) for acceptance criteria and deployment scope.

## Scope
- **In / files owned:** `visualz/server/__init__.py`, `visualz/__main__.py`, `deploy/install.sh`, new `deploy/tls/visualz-deploy`, `tests/server/test_https_0030.py`, `docs/guides/x86-setup.md`, own handoffs.
- **Out:** live deployment, real certbot/network calls in tests, credentials retrieval, authentication, redirects, Pi TLS, `web/**`, renderer, DMX, ledger.
- The base service file is unchanged; TLS configuration is installed as a conditional drop-in.

## Acceptance criteria
- TLS errors leave HTTP and the server thread running; tested missing, expired, unreadable certificates and occupied port.
- HTTPS and WSS are exercised with local test certificates. Changed certificates reload; missing files recover when restored. Existing websocket connections survive renewal.
- HTTP-only installs do not invoke certbot or modify the unit. TLS adds only `CAP_NET_BIND_SERVICE`.
- Fake certbot and temporary filesystem tests cover issuance, deploy hook, private-key permissions and atomic publication.
- Exact on-device AC1–AC3 instructions are in the guide. Phones, offline operation and real DNS renewal remain for the lead to verify on videopc.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
.venv/bin/pytest tests/server/test_https_0030.py deploy -q
bash -n deploy/install.sh deploy/tls/visualz-deploy
git diff --stat main...HEAD
```

## Known gotchas / decisions made
- GBrain read: `projects/visualz-pi-installer-pr-8`; apt-only target installation retained.
- Certificate changes are polled every two seconds in the existing server thread. This avoids a process signal handler in the stage main thread. A replacement listener leaves existing websocket connections alive.
- Certificate expiry/SAN decoding uses CPython's private `ssl._ssl._test_decode_cert`; no extra target dependency. Tested with Python 3.11; target Python 3.14 verification remains a deployment gate.
- A TLS-only systemd drop-in avoids granting the privileged-port capability on HTTP-only installations. Upgrades without TLS options retain an existing TLS drop-in.
- Certbot registration omits email, with renewal monitoring documented. No additional installer email option was introduced.
- The deploy hook filters by the configured lineage and atomically switches `tls/current` to a completed root:visualz pair. Previous pairs remain for rollback; no stage restart or signal is necessary.
- Local dependency installation hit the account disk quota. The local Python 3.11 venv reads existing test dependencies via a `.pth` pointing at another worktree; this checkout's code is imported. No tracked environment changes.

## Open questions / out-of-scope issues
Spec G4 mentions a link list in the control web page. `web/index.html` currently has no `control_urls` consumer. It does already choose WSS on HTTPS pages (line 961). This task supplies HTTPS-first links in stage status/telemetry, consumed by the stage overlay. Rendering a list or TLS error in the control page requires separate authorization/file ownership for `web/**`; those files were not changed.

## Return
- **Commits:** receiver acknowledgement `14be829`; implementation `978b788`; return document committed separately on the same branch.
- **Outcome:** done for T1; deployment AC1–AC3 and the G4 web-page gap remain with the lead.
- **Verification output:**
  ```text
  .venv/bin/ruff check .
  All checks passed!
  .venv/bin/pytest
  660 passed, 94 skipped in 305.75s (0:05:05)
  .venv/bin/pytest tests/server/test_https_0030.py deploy -q
  143 passed in 12.17s
  bash -n deploy/install.sh deploy/tls/visualz-deploy
  exit 0
  git diff --stat main...HEAD
  owned files only
  ```
  Initial full run also passed (659 passed, 94 skipped). Display-dependent tests are among the skips; no hardware qualification is claimed.
- **orch-deslop:** reviewed the complete diff and prose; removed unused fake-command scaffolding. Fixed failed-listener cleanup and compatibility with existing installer preflight tests. Final full verification passed (660 passed, 94 skipped); ruff, shell syntax and ownership checks passed.
- **Follow-ups:** deploy only after the lead identifies dev/prod and retrieves the Cloudflare token through shared-env; run the guide's on-device checks. Decide whether to add a separate web link-list task.
- **For GBrain (lead to promote):** certificate publication uses one atomic symlink and two-second server polling; HTTP never redirects and continues when TLS fails.
