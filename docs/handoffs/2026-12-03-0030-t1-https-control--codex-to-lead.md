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
- **In / files owned:** `visualz/server/__init__.py`, `visualz/__main__.py`, `deploy/install.sh`, `deploy/tls/` (deploy hook, renewal wrapper and credentials validator), `tests/server/test_https_0030.py`, `docs/guides/x86-setup.md`, own handoffs.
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
bash -n deploy/install.sh deploy/tls/visualz-deploy deploy/tls/visualz-certbot-renew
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


## Fix round 1 — review on e3c5e12

Review: https://github.com/pepperhorn/visualz/pull/40#pullrequestreview-6162718175

All five requested fixes are implemented within T1 ownership:

1. A standalone stdlib validator accepts exactly one token assignment with an unquoted URL-safe token value, plus optional `#` comments and blank lines. Rejections emit one fixed message without input or parser exceptions. Installer preflight runs it before certbot; the guide now invokes only that checked issuance path. Synthetic malformed-token tests assert no token output and no certbot call.
2. `load_cert_chain` uses a password callback that raises immediately. Encrypted test keys produce the explicit TLS error and leave HTTP responsive; no OpenSSL terminal prompt can run.
3. Issuance and certificate/key validation run before `install_service`. Tests simulate failed issuance and successful issuance of unusable files against an existing install and assert that neither service actions nor replacement occur.
4. The watcher resolves the shared certificate-generation directory once per poll. Fingerprinting, validity/SAN decoding and context loading use that generation's immutable files. Fingerprints include device, inode and ctime as well as size and mtime. Tests rotate `current` during certificate decoding and compare the served certificate with the advertised hostname, then exercise the next rotation. A mode-only change test verifies error reporting with unchanged size/mtime. Polling remains preferable to signals because renewal does not need coordination with the stage main thread.
5. The deploy hook takes an exclusive `flock` before staging. Each run has its own staging directory/symlink, and cleanup only removes that run's paths. The overlap test pauses one run before publication, starts a second and verifies serialized publication of each run's own pair.

Verification before cleanup: full suite `672 passed, 94 skipped in 329.07s`; focused TLS/deployment checks `155 passed in 17.25s`. Orch-deslop removed string-replacement scaffolding from the fake-certbot fixture. After cleanup, focused checks pass (`155 passed in 18.46s`); ruff, shell syntax and whitespace checks pass. Final verification after cleanup:

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/pytest
672 passed, 94 skipped in 308.07s (0:05:08)
.venv/bin/pytest tests/server/test_https_0030.py deploy -q
155 passed in 18.46s
bash -n deploy/install.sh deploy/tls/visualz-deploy
exit 0
git diff --stat main...HEAD
owned files only
```

Orch-deslop and the required verification rerun are complete. The fix-round commit on this branch contains these results and all five fixes.

No new scope decisions or deployment. The existing G4 web-page ownership gap remains with the lead.


## Fix round 2 — review on 620f62a

All r1 fixes remain. Three additional gaps are fixed within T1 ownership:

1. Installed `/usr/local/sbin/visualz-certbot-renew` validates the configured INI with the installed copy of the same validator before executing certbot. A `certbot.service` drop-in routes the vendor timer through this wrapper; the guide uses it for manual dry runs too. A pre-hook alone was rejected because a failing certbot hook is not an abort gate. Tests replace previously valid credentials with a malformed synthetic token and assert both scheduled and manual invocations fail without calling certbot or exposing input.
2. `install_service` prepares the service account, then completes TLS publication, renewal-wrapper setup and timer enablement before stopping or replacing Visualz. A failed deploy hook or masked timer leaves the prior service running. Regression tests execute the production service function after successful fake issuance and assert hook/timer failures cause no stop and no base-unit replacement.
3. `_tls_paths` converts all normal path-resolution exceptions into a retryable TLS error at the path boundary, including Python 3.11's `RuntimeError` for symlink loops. The watcher reports inactive TLS and continues polling. A test creates a real self-referential link, checks the 3.11 exception behavior and HTTP status, then restores the generation and verifies recovery.

Fetched main at `378ab7d` merges cleanly with this branch (`git merge-tree --write-tree HEAD origin/main` passed). Per the lead's instruction, no merge or rebase was performed.

Focused verification: `160 passed in 25.09s`; ruff, shell syntax (including the renewal wrapper) and whitespace checks pass. Full verification before cleanup passed (`677 passed, 94 skipped in 328.12s`). Orch-deslop removed a redundant test comment and wrapped a guide line; focused checks passed again (`160 passed in 25.09s`). Final full verification passed (`677 passed, 94 skipped in 322.06s`).

```text
.venv/bin/ruff check .
All checks passed!
.venv/bin/pytest
677 passed, 94 skipped in 322.06s (0:05:22)
.venv/bin/pytest tests/server/test_https_0030.py deploy -q
160 passed in 25.09s
bash -n deploy/install.sh deploy/tls/visualz-deploy deploy/tls/visualz-certbot-renew
exit 0
git diff --stat main...HEAD
owned files only
```

Orch-deslop and its verification rerun are complete. On-device AC1–AC3 and the G4 web-page ownership gap remain with the lead. No real credentials or live installation were accessed.


## Fix round 3 — review on 407e9eb

Review: https://github.com/pepperhorn/visualz/pull/40#pullrequestreview-6163172507

Implemented the lead's canonical-path and final-unit-commit decisions:

- The operator's file is checked in preflight, copied into a root-0600 staging file, checked again as copied, and atomically promoted to `/etc/visualz/cloudflare.ini`. This is the only credentials path supplied to certbot.
- A fixed `visualz` lineage lives in the dedicated certbot config directory `/etc/visualz/letsencrypt`; work/log directories are `/var/lib/visualz-certbot` and `/var/log/visualz-certbot`. Isolation prevents the system-wide certbot timer from renewing this lineage without Visualz's validation gate. The saved renewal configuration is repaired atomically before issuance and renewal, so a kept certificate cannot retain a retired credentials path.
- Visualz owns `visualz-certbot-renew.service` and `.timer`. The wrapper validates the canonical file, repairs the selected lineage and renews only `--cert-name visualz`; it accepts only quiet/dry-run/deploy-hook test flags. The installer removes its former override of global `certbot.service` and its former global deploy hook. Unrelated lineages, overrides and the vendor certbot timer are untouched.
- TLS publication and the dedicated timer are prepared while the old service is running. The TLS drop-in is committed only after code installation and other service setup succeed; its daemon-reload is last. A failed final reload restores the previous TLS drop-in (or removes the new one on an HTTP-only install).
- The saved-lineage regression begins with malformed retired file A and a current certificate, installs from valid file B, and checks that issuance and renewal read only the canonical promoted file. Other overrides are retained. The timer-failure regression now parses the effective unchanged command with synthetic old installed code accepting only HTTP flags. Final-reload rollback is also covered. All earlier failure and concurrency tests remain.

Verification before cleanup: focused TLS/deployment checks `162 passed in 26.93s`; full suite `679 passed, 94 skipped in 358.43s`. Orch-deslop restored the original HTTP-only daemon-reload ordering while keeping TLS activation last. Focused verification after cleanup passes (`162 passed in 26.91s`); final full verification passed (`679 passed, 94 skipped in 350.52s`).

```text
export TMPDIR=/home/t3box/.cache/visualz-0030-tests
.venv/bin/ruff check .
All checks passed!
.venv/bin/pytest
679 passed, 94 skipped in 350.52s (0:05:50)
.venv/bin/pytest tests/server/test_https_0030.py deploy -q
162 passed in 26.91s
bash -n deploy/install.sh deploy/tls/visualz-deploy deploy/tls/visualz-certbot-renew
exit 0
systemd-analyze calendar '*-*-* 00,12:00:00'
Normalized form: *-*-* 00,12:00:00
git diff --stat main...HEAD
owned files only
```

Orch-deslop and the final verification rerun are complete. Ruff, shell syntax and whitespace checks pass. `/tmp` hit a per-user quota before one verification launch; completed task-owned pytest directories were removed, reusable pip cache was cleared, and subsequent tests use `TMPDIR=/home/t3box/.cache/visualz-0030-tests` with logs there. Source imports still come from this checkout under Python 3.11. No production credentials or live app were accessed.

Lead follow-ups remain AC1–AC3 on videopc and G4 web ownership. The dedicated config directory/timer supersedes the earlier handoff sections describing the vendor timer override.


## Fix round 4 — review on 6893da2

Review: round 4 on `6893da2`, available in the [PR reviews](https://github.com/pepperhorn/visualz/pull/40).

Only the rollback failure path changed. `commit_tls_unit` saves the original daemon-reload status, restores the previous TLS configuration, runs daemon-reload again, then invokes `systemctl restart visualz.service` on the restored configuration. It reports the original error and returns that original nonzero status. Recovery reload or restart failures each produce an explicit error message; neither hides the original error.

The complete-install regression uses the production issuance/service-install functions with temporary paths and a stateful systemctl stub. It begins with a running HTTP-only service, records the installer's stop, fails the final TLS reload, verifies the TLS drop-in is removed before restart, and asserts the service is running again on the HTTP-only unit. A second case fails recovery restart and checks the clear recovery error while preserving exit 42. The existing drop-in restoration test now also checks explicit reporting when both recovery commands fail.

Verification before orch-deslop: focused checks `164 passed in 29.38s`; full suite `681 passed, 94 skipped in 348.99s`. Ruff, shell syntax and whitespace checks pass. Orch-deslop reviewed the diff and prose and found no additional cleanup necessary; the required final verification rerun passed.

```text
export TMPDIR=/home/t3box/.cache/visualz-0030-tests
.venv/bin/ruff check .
All checks passed!
.venv/bin/pytest
681 passed, 94 skipped in 378.85s (0:06:18)
.venv/bin/pytest tests/server/test_https_0030.py deploy -q
164 passed in 32.66s
bash -n deploy/install.sh deploy/tls/visualz-deploy deploy/tls/visualz-certbot-renew
exit 0
git diff --stat main...HEAD
owned files only
```

Orch-deslop and its verification rerun are complete. No guide, credential, lineage, timer, listener or successful-install behavior changed. Existing on-device and G4 follow-ups remain with the lead.
