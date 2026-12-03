# Handoff: 0026-t1 — DMX output layer and device setup (lead → codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0026 · **Spec:** docs/specs/0026-dmx-lighting.md · **Plan:** docs/plans/0026-dmx-lighting.md (task T1)
- **Branch:** orch/0026-t1-dmx-output · **Worktree:** created by T3
- **PR:** —
- **Base commit:** ef9d403
- **Port (if running a server):** 5461
- **Status:** closed

## Goal
Visualz can drive one DMX universe through a USB dongle whose protocol is unknown. Build visualz/dmx/output.py with Enttec Pro and Open DMX backends, auto-detection, a fixed-rate sender thread, unplug/replug recovery, plus a udev rule giving /dev/visualz-dmx. No engine, UI or schema work.

## Context you need
- Spec `docs/specs/0026-dmx-lighting.md`: G1–G2, Safety, Constraints, Decisions.
- Plan `docs/plans/0026-dmx-lighting.md`, task T1. Its Acceptance and Notes are the detailed requirements.
- Stack: ADR `docs/decisions/0002-native-renderer.md`. Python 3.11-compatible, apt-installable dependencies only.

## Scope
- **In:** exactly the plan's task T1.
- **Out:** every other 0026 task, `visualz/schema/**`, `visualz/server/**`, `web/**`.
- **Files you own:** `visualz/dmx/__init__.py`, `visualz/dmx/output.py`, `tests/dmx/test_output.py`, `deploy/udev/99-visualz-dmx.rules` (new), `deploy/install.sh` (add `python3-serial` to the apt list and install the udev rule only), `deploy/test_install_dmx.py` (new) Also your own 0026-t1 handoff files.
- **Do not touch:** the ledger, and any file not listed above.

## Acceptance criteria
- [ ] Everything in plan task T1 "Acceptance".
- [ ] Tests run without DMX hardware (fake serial or fixtures only).
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- The interface is an older "basic" DMX USB dongle on a cable, with its protocol unconfirmed. Support both Pro and Open DMX.
- Smoke (fog) output must never be driven except by an explicit fire action. Tag it clearly. Enforcement is T3's job.
- Strobe cap defaults to 3 Hz (enforced in T3).
- GBrain: `projects/visualz-stage-engine-pr-12` (audio features and stack).

## Open questions
None.

---
## Receiver ack
I will implement the two serial backends, protocol detection, a 35 fps sender with reconnect and zero startup, and the device-access installer changes. I will change only the listed files, test with fake serial ports, and leave engine safety and hardware validation to later tasks. No open questions.

---
## Return
