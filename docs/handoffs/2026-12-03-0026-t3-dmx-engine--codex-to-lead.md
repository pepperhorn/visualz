# Handoff: 0026-t3 — DMX engine and safety (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0026 · **Spec:** [0026](../specs/0026-dmx-lighting.md) · **Plan:** [T3](../plans/0026-dmx-lighting.md)
- **Branch:** orch/0026-t3-dmx-engine
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-2971896a-5545b6be8f0540f9
- **PR:** https://github.com/pepperhorn/visualz/pull/37
- **Base commit:** 358346e
- **Port:** 5463 (no server started)
- **Status:** closed

## Goal
Deliver a deterministic 512-byte engine with fixture controls, groups, looks, fades, audio routes, palette follow and a final safety pass. Implementation is complete; hardware qualification remains T6.

## Context you need
Read the [dispatch handoff](2026-12-03-0026-t3-dmx-engine--lead-to-codex.md), [spec](../specs/0026-dmx-lighting.md), [plan](../plans/0026-dmx-lighting.md) and [ADR 0002](../decisions/0002-native-renderer.md).

## Scope
- **In:** Patch validation and overlap rejection; capability controls; RGB picker and emitter controls; manual-state look snapshots and fades; smoothed routes; capped beat flash/chase; palette follow; fog and strobe safety; pyserial dependency.
- **Out:** Persistence, HTTP, UI, output transport changes beyond the stale-frame watchdog, deployment and hardware verification.
- **Files owned:** visualz/dmx/engine.py, visualz/dmx/safety.py, tests/dmx/test_dmx_engine.py, tests/dmx/test_safety.py, the pyserial dependency line in pyproject.toml, visualz/dmx/output.py and tests/dmx/test_output.py (watchdog only, authorized in review r1), and the two 0026-t3 handoffs.
- **Do not touch:** Other profiles, fixtures, schema, server, web, or ledger. Output changes are limited to the watchdog.

## Acceptance criteria
- [x] Tests use all six shipped profiles, including exact F6 colours, F3 coarse/fine pan/tilt, F1 program selection and F2 fog.
- [x] Groups, continuous fades, slot snapping, smoothing, palette follow and beat sequence deduplication work.
- [x] Fog remains zero through raw, group, look, route, chase and palette paths. Fire, maximum duration, cooldown, release, disconnect and restart are tested.
- [x] Built-in strobes default to locked; qualified safe intervals and raw attempts on mixed dimmer/strobe ranges are tested.
- [x] Generated flash timing, blackout and intensity-only grand master are tested.
- [x] Six fixtures with four routes average 272.0 μs per tick on this host (2,000 ticks).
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
- **PR:** https://github.com/pepperhorn/visualz/pull/37
- **Commits:** bd5b1e4 acknowledges dispatch; 939d896 contains the initial implementation. Review r1 fixes follow 8ddc67d on this branch.
- **What changed:** Added Engine, Patch, Route and Look models and the final Safety layer. Added engine and safety tests, the pyserial dependency, and a sender-side stale-frame watchdog.
- **Verification output:**
  ```text
  All checks passed!
  ====================== 575 passed, 191 skipped in 34.27s =======================
  6 fixtures / 4 routes: 272.0 us per tick
  1 passed in 0.62s
  ```
  This is the full command after deslop; the PR body includes the same output.
- **Decisions made:**
  - The lead approved renaming tests/dmx/test_engine.py to tests/dmx/test_dmx_engine.py (plan update 9a5d04c) to avoid pytest's existing render-test module collision. No pytest configuration changed.
  - Controls use normalized 0..1 continuous values, integer raw DMX values and zero-based slot indices. Route min/max/depth are normalized and map across the full raw/slot domain; chase steps use control values. Channel keys disambiguate controls.
  - RGB picker and palette values use 0..255 triples. RGB emitters reproduce those values; supplemental white, amber and UV default to zero and have explicit component controls.
  - Looks snapshot manual control state. Routes and palette follow are live overlays. Precedence is manual/look, palette, routes in insertion order, then safety.
  - Fades interpolate only within the same continuous capability range; slots and transitions across mixed ranges snap to avoid passing through unrelated functions.
  - One global timing gate admits each beat event for all flash/chase routes together. Flash duration is at most half the cap period. Continuous beat routes are rejected to prevent bypassing that gate.
  - Fire requests use the same monotonic clock as ticks. Repeated holds cannot extend the deadline. Holds require a nonempty client id; timed bursts may be unowned. Disconnect releases only requests owned by that client. After expiry or release, a new fire is blocked until tick returns an off frame; cooldown starts at that frame.
- **Out-of-scope issues found:** The assigned test basename collided with tests/render/test_engine.py; resolved by the approved rename.
- **Follow-ups:** T4/T5 must publish every tick result, including zero frames on errors, with DMXOutput.set_frame(). Keep refreshing even unchanged looks. Default stale timeout is 0.5 s; the sender replaces stale frames on its next send and resumes only after a new set_frame call. A stopped process or blocked sender still depends on dongle behavior. Hardware qualification and calibration remain T6.
- **For GBrain (lead to promote):** Keep pytest test basenames unique in non-package test directories. This affected both DMX profile and engine tasks.
- **Deslop:** Removed duplicate clock validation in the initial implementation. For r1, reflowed the safety contract and removed obsolete maximum/cooldown descriptions from this handoff. Reviewed all changed code and prose; full verification was rerun after cleanup.

## Review r1 resolution

Read [review r1](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6161462307) in full and the lead's “Review r1 decisions” in origin/main's plan at 5fae0d8. No merge or rebase of main was performed.

- Blackout returns zero before route/palette/look evaluation. Fog expiry is processed first. Runtime evaluation errors return all zeros, cancel active fog, and expose an error in `Engine.last_error`. Invalid routes, including raw routes with no channel and fog routes, are rejected before registration.
- Added `DMXOutput(stale_timeout=0.5)`. Stale frames become all zeros until refreshed. Tests exercise both Pro and Open DMX senders with a stalled producer and subsequent refresh; the existing default-timeout sender test also checks zero output after a 0.65 s stall.
- Fog rearm waits for a returned off frame; cooldown starts then. Missed-tick tests cover deadline expiry and disconnect without intervening frames. The engine's emission boundary is its returned frame; callers must publish every result to the sender.
- Unowned holds raise ValueError. Timed bursts can be unowned and remain bounded.
- `Safety.unlock_strobe(fixture_id, channel_key, (low, high))` stores a measured safe interval in coarse DMX bytes. Passing None relocks the channel. Qualification must fit the selected capability range, so other ranges stay locked. Fast-to-slow F1/F5 tests check lower-bound clamping as well as ascending F3/F6 upper bounds. Zero remains the startup/off fallback for profiles with no documented off range.
- `Safety.unlock_programs` takes the same arguments and independently qualifies an autonomous program interval. Unqualified Effect/sound-controlled capabilities are locked through manual, raw, look, route, chase and flash paths. Selecting a program at a capped chase rate does not qualify its emitted flash rate.
- Picker and palette updates skip fixtures without all RGB emitters. Explicit zero on an emitter with a NoFunction range selects that off range, including F1 White/UV.

All changes remain within the expanded owned files. No hardware was driven. Review r1 is addressed; an independent review of the pushed head is still required.
