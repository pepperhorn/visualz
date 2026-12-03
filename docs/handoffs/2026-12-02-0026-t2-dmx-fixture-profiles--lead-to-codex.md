# Handoff: 0026-t2 — Fixture profiles F1–F6 and profile loader (lead → codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0026 · **Spec:** docs/specs/0026-dmx-lighting.md · **Plan:** docs/plans/0026-dmx-lighting.md (task T2)
- **Branch:** orch/0026-t2-dmx-fixture-profiles · **Worktree:** created by T3
- **PR:** —
- **Base commit:** ef9d403
- **Port (if running a server):** 5462
- **Status:** closed

## Goal
Visualz can load fixture profiles in an Open Fixture Library (OFL) JSON subset, and ships checked profiles for the band's six fixtures. Build visualz/dmx/profiles.py (jsonschema-validated loader that maps capabilities to control kinds) and visualz/dmx/fixtures/*.json for F1–F6, each citing its source. No output, engine, UI or schema work.

## Context you need
- Spec `docs/specs/0026-dmx-lighting.md`: G1–G2, Safety, Constraints, Decisions.
- Plan `docs/plans/0026-dmx-lighting.md`, task T2. Its Acceptance and Notes are the detailed requirements.
- Stack: ADR `docs/decisions/0002-native-renderer.md`. Python 3.11-compatible, apt-installable dependencies only.

## Scope
- **In:** exactly the plan's task T2.
- **Out:** every other 0026 task, `visualz/schema/**`, `visualz/server/**`, `web/**`.
- **Files you own:** `visualz/dmx/profiles.py`, `visualz/dmx/fixtures/**`, `visualz/dmx/ofl-subset.schema.json`, `tests/dmx/test_profiles.py`. Do not edit `visualz/dmx/__init__.py` (T1 owns it): if Python needs the package to exist on your branch, create no `__init__.py` and import modules by path in tests, or note the conflict in your return handoff. Also your own 0026-t2 handoff files.
- **Do not touch:** the ledger, and any file not listed above.

## Acceptance criteria
- [ ] Everything in plan task T2 "Acceptance".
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
I will implement the OFL-subset validator and control mapping, add only source-backed fixture profiles marked unverified, tag fog hazards, and test within the four owned paths. Missing trustworthy charts will be recorded for the lead rather than guessed. GBrain consulted: projects/visualz-stage-engine-pr-12.

---
## Return
