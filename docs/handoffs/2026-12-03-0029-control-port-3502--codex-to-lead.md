# Handoff: 0029 — Control port 3502 (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0029 · **Spec:** — · **Plan:** —
- **Branch:** orch/0029-control-port-3502
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-05966106-b9f0c140ad1bb897
- **PR:** https://github.com/pepperhorn/visualz/pull/38
- **Base commit:** 9e537b9
- **Port (if running a server):** 5490; process test uses the required default 3502
- **Status:** closed

## Goal
Move the Visualz control UI/API from 5211 to 3502. The [dispatch handoff](2026-12-03-0029-control-port-3502--lead-to-codex.md) defines the scope and acceptance criteria.

## Scope
- **In / files owned:** `visualz/__main__.py`, `visualz/server/__init__.py`, `deploy/visualz.service`, `deploy/install.sh`, `deploy/alsa/recorder-config.py`, `deploy/test_recorder_install.py`, `tests/server/test_process.py`, port mentions in `docs/guides/{x86-setup,pi-setup,recording}.md`, and the two 0029 handoffs.
- **Out:** deployment, live service changes, ledger, old handoffs, specs, other behavior.

## Acceptance criteria
- [x] No 5211 references outside the excluded historical docs.
- [x] Python CLI and server share `visualz.server.DEFAULT_PORT = 3502`.
- [x] Unit uses port 3502 and still runs as `visualz`; capabilities unchanged.
- [x] Installer reruns overwrite the unit: `install_service` unconditionally copies it to `/etc/systemd/system/visualz.service`, then runs `daemon-reload`. No conditional copy or templating needs a new test.
- [x] Required lint and tests pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git grep -n 5211 -- ':!docs/handoffs' ':!docs/specs' ':!docs/wip'
git diff --stat main...HEAD
.venv/bin/pytest -q deploy/test_recorder_install.py
xvfb-run -a .venv/bin/pytest -q tests/server/test_process.py
bash -n deploy/install.sh
```

## Known gotchas / decisions made
- GBrain search consulted “Visualz recorder installer merged”, “Visualz recorder first X32 hardware test”, and “Visualz web controls merged”. No memory write performed.
- Keep the shared default in the existing server module to stay within owned files. The standalone recorder config continues using a literal control-port exclusion and retains default port 5212.
- Remove the explicit process-test `--port` argument so it checks the CLI default, advertised URLs and restart path together.
- Installer reruns stop the service and enable it for next boot; start/restart or reboot is still required as documented.
- Environment setup hit disk quota. The task environment lives under `/var/tmp/visualz-0029-venv`; pip temporary files also used `/var/tmp`. No secrets needed.

## Open questions
None.

## Return
- **Outcome:** done
- **Commits:** receiver ack `e8a1585`; implementation `c1d242a`; this return document is committed afterward.
- **What changed:** CLI/server default, service, installer URL, current guide links, recorder port exclusion and test expectations now use 3502.
- **Verification output:**
  ```text
  .venv/bin/ruff check . && .venv/bin/pytest
  All checks passed!
  532 passed, 213 skipped in 33.51s

  .venv/bin/pytest -q deploy/test_recorder_install.py
  79 passed in 2.72s

  xvfb-run -a .venv/bin/pytest -q tests/server/test_process.py
  1 passed in 1.15s

  git grep (command above): no matches, expected exit 1
  git diff --stat main...HEAD: only owned files
  git diff --check main...HEAD: no errors
  bash -n deploy/install.sh: exit 0
  ```
  Headless suite skips display/browser-dependent tests; the changed process test passed separately under Xvfb.
- **orch-deslop:** Reviewed the whole code diff and prose. No slop found or cleanup needed; reran the required verify block.
- **Out-of-scope issues found:** None.
- **Follow-ups:** Lead review and merge; deployment remains with the lead/human.
- **For GBrain (lead to promote):** Control UI/API now use 3502; recorder retains 5212.
