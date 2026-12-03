# Handoff: 0026-t3 — DMX engine and safety (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0026 · **Spec:** [0026](../specs/0026-dmx-lighting.md) · **Plan:** [T3](../plans/0026-dmx-lighting.md)
- **Branch:** orch/0026-t3-dmx-engine
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-2971896a-5545b6be8f0540f9
- **PR:** draft PR on this branch; URL in the final agent report
- **Base commit:** 358346e
- **Port:** 5463 (no server started)
- **Status:** closed

## Goal
Deliver a deterministic 512-byte engine with fixture controls, groups, looks, fades, audio routes, palette follow and a final safety pass. Implementation is complete; hardware qualification remains T6.

## Context you need
Read the [dispatch handoff](2026-12-03-0026-t3-dmx-engine--lead-to-codex.md), [spec](../specs/0026-dmx-lighting.md), [plan](../plans/0026-dmx-lighting.md) and [ADR 0002](../decisions/0002-native-renderer.md).

## Scope
- **In:** Patch validation and overlap rejection; capability controls; RGB picker and emitter controls; manual-state look snapshots and fades; smoothed routes; capped beat flash/chase; palette follow; fog and strobe safety; pyserial dependency.
- **Out:** Persistence, HTTP, UI, output transport changes, deployment and hardware verification.
- **Files owned:** visualz/dmx/engine.py, visualz/dmx/safety.py, tests/dmx/test_dmx_engine.py, tests/dmx/test_safety.py, the pyserial dependency line in pyproject.toml, and the two 0026-t3 handoffs.
- **Do not touch:** Other profiles, fixtures, output, schema, server, web, or ledger.

## Acceptance criteria
- [x] Tests use all six shipped profiles, including exact F6 colours, F3 coarse/fine pan/tilt, F1 program selection and F2 fog.
- [x] Groups, continuous fades, slot snapping, smoothing, palette follow and beat sequence deduplication work.
- [x] Fog remains zero through raw, group, look, route, chase and palette paths. Fire, maximum duration, cooldown, release, disconnect and restart are tested.
- [x] Built-in strobes default to locked; unlocked maxima and raw attempts on mixed dimmer/strobe ranges are tested.
- [x] Generated flash timing, blackout and intensity-only grand master are tested.
- [x] Six fixtures with four routes average 354.5 μs per tick on this host (2,000 ticks).
- [x] Exact verification passes after cleanup.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
.venv/bin/pytest tests/dmx/test_dmx_engine.py::test_tick_budget -q -s
```

## Known gotchas / decisions already made
- GBrain searched for `visualz DMX`; no DMX-specific keyword page was found. Context pages consulted: “Visualz stage engine merged”, “Visualz five additional modes in Live and Auto-cycle”, and “Visualz System backup ZIP release”. Repository docs govern this task.
- Profiles remain unverified on hardware. Some manuals provide no strobe-off range; the fallback is zero, with no inferred Hz mapping.
- Python 3.11 venv installed successfully without secrets.

## Open questions
None.

---
## Receiver ack
Lead acknowledges through the ledger.

---
## Return
- **Outcome:** done
- **PR:** draft PR for orch/0026-t3-dmx-engine; see final agent report for URL.
- **Commits:** bd5b1e4 acknowledges dispatch; implementation and this return are committed on the same branch.
- **What changed:** Added Engine, Patch, Route and Look models and the final Safety layer. Added 26 tests and the pyserial dependency.
- **Verification output:**
  ```text
  All checks passed!
  ====================== 549 passed, 191 skipped in 35.24s =======================
  6 fixtures / 4 routes: 354.5 us per tick
  1 passed in 0.81s
  ```
  This is the full command after deslop; the PR body includes the same output.
- **Decisions made:**
  - The lead approved renaming tests/dmx/test_engine.py to tests/dmx/test_dmx_engine.py (plan update 9a5d04c) to avoid pytest's existing render-test module collision. No pytest configuration changed.
  - Controls use normalized 0..1 continuous values, integer raw DMX values and zero-based slot indices. Route min/max/depth are normalized and map across the full raw/slot domain; chase steps use control values. Channel keys disambiguate controls.
  - RGB picker and palette values use 0..255 triples. RGB emitters reproduce those values; supplemental white, amber and UV default to zero and have explicit component controls.
  - Looks snapshot manual control state. Routes and palette follow are live overlays. Precedence is manual/look, palette, routes in insertion order, then safety.
  - Fades interpolate only within the same continuous capability range; slots and transitions across mixed ranges snap to avoid passing through unrelated functions.
  - One global timing gate admits each beat event for all flash/chase routes together. Flash duration is at most half the cap period. Continuous beat routes are rejected to prevent bypassing that gate.
  - Fire requests use the same monotonic clock as ticks. Repeated holds cannot extend the deadline; cooldown starts at release or expiry. Disconnect releases only requests owned by that client.
- **Out-of-scope issues found:** The assigned test basename collided with tests/render/test_engine.py; resolved by the approved rename.
- **Follow-ups:** T4/T5 should use the documented engine API. Supply monotonic seconds, carry the client identifier into fire/disconnect, and send tick's bytes to DMXOutput.set_frame(). Hardware qualification and strobe calibration remain T6.
- **For GBrain (lead to promote):** Keep pytest test basenames unique in non-package test directories. This affected both DMX profile and engine tasks.
- **Deslop:** Removed a duplicate clock validation from fire(); expiry already validates the clock. Reviewed code and prose for redundant comments and claims.
