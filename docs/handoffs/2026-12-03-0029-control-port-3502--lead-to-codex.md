# Handoff: 0029 — Change the control UI port from 5211 to 3502 (lead → codex)

- **Date:** 2026-12-03
- **Type:** quick
- **Ledger:** 0029 · **Spec:** — · **Plan:** —
- **Branch:** orch/0029-control-port-3502 · **Worktree:** created by T3
- **PR:** —
- **Base commit:** a07b80d
- **Port (if running a server):** 5490
- **Status:** open

## Goal
The human wants the Visualz control UI and API on port **3502** everywhere, replacing 5211. A fresh or re-run `deploy/install.sh` gives a service listening on 3502, and the default `python3 -m visualz` uses 3502. Every user-facing link, guide and test says 3502. Nothing else changes.

## Files you own
- `visualz/__main__.py` (the `--port` default)
- `visualz/server/__init__.py` (the default `port` argument only)
- `deploy/visualz.service`, `deploy/install.sh` (the printed URL)
- `deploy/alsa/recorder-config.py`, `deploy/test_recorder_install.py`: the recorder must still refuse the Visualz control port, which is now 3502. Keep its 5212 default.
- `tests/server/test_process.py`
- `docs/guides/x86-setup.md`, `docs/guides/pi-setup.md`, `docs/guides/recording.md` (port mentions only, including the UFW note)
- your own 0029 handoff files

Don't touch old handoffs, specs or the ledger.

## Acceptance criteria
- [ ] `git grep -n 5211 -- ':!docs/handoffs' ':!docs/specs' ':!docs/wip'` returns nothing.
- [ ] Define the default port once in Python (e.g. a `DEFAULT_PORT = 3502` constant used by both `__main__` and the server). Tests use it or 3502.
- [ ] 3502 is unprivileged, so no systemd capability change is needed. Confirm the unit still runs as `visualz`.
- [ ] The installer's upgrade path rewrites the installed unit so an existing install moves to 3502 after a re-run (check how `install.sh` installs the unit, and test it if it templating or copies conditionally).
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git grep -n 5211 -- ':!docs/handoffs' ':!docs/specs' ':!docs/wip'
git diff --stat main...HEAD
```

## Receiver ack
I will move the control UI/API defaults, service, installer URL, current guides and tests to 3502. I will share one Python default between the CLI and server, retain recorder port 5212 and its control-port rejection, and confirm installer reruns overwrite the service unit. I own only the listed files and my 0029 handoffs. No open questions.
