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
- **Files owned:** visualz/dmx/engine.py, visualz/dmx/safety.py, tests/dmx/test_dmx_engine.py, tests/dmx/test_safety.py, the pyserial dependency line in pyproject.toml, visualz/dmx/output.py and tests/dmx/test_output.py (watchdog, hard expiry and reconnect invalidation, authorized in reviews r1/r2), and the two 0026-t3 handoffs.
- **Do not touch:** Other profiles, fixtures, schema, server, web, or ledger. Output changes are limited to watchdog, hard expiry and reconnect invalidation.

## Acceptance criteria
- [x] Tests use all six shipped profiles, including exact F6 colours, F3 coarse/fine pan/tilt, F1 program selection and F2 fog.
- [x] Groups, continuous fades, slot snapping, smoothing, palette follow and beat sequence deduplication work.
- [x] Fog remains zero through raw, group, look, route, chase and palette paths. Fire, maximum duration, cooldown, release, disconnect and restart are tested.
- [x] Built-in strobes default to locked; qualified safe intervals and raw attempts on mixed dimmer/strobe ranges are tested.
- [x] Generated flash timing, blackout and intensity-only grand master are tested.
- [x] Six fixtures with four routes average 486.9 μs per tick on this host (2,000 ticks).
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
- **Commits:** bd5b1e4 acknowledges dispatch; 939d896 contains the initial implementation; fe97deb contains r1 fixes. 7d331bc contains r2 fixes. Review r3 fixes follow 7d331bc on this branch.
- **What changed:** Added Engine, Patch, Route and Look models and the final Safety layer. Added engine and safety tests, the pyserial dependency, and a sender-side stale-frame watchdog.
- **Verification output:**
  ```text
  All checks passed!
  ====================== 596 passed, 191 skipped in 37.10s =======================
  6 fixtures / 4 routes: 486.9 us per tick
  1 passed in 1.04s
  ```
  This is the full command after deslop; the PR body includes the same output.
- **Decisions made:**
  - The lead approved renaming tests/dmx/test_engine.py to tests/dmx/test_dmx_engine.py (plan update 9a5d04c) to avoid pytest's existing render-test module collision. No pytest configuration changed.
  - Controls use normalized 0..1 continuous values, integer raw DMX values and zero-based slot indices. Route min/max/depth are normalized and map across the full raw/slot domain; chase steps use control values. Channel keys disambiguate controls.
  - RGB picker and palette values use 0..255 triples. RGB emitters reproduce those values; supplemental white, amber and UV default to zero and have explicit component controls.
  - Looks snapshot manual control state. Routes and palette follow are live overlays. Precedence is manual/look, palette, routes in insertion order, then safety.
  - Fades interpolate only within the same continuous capability range; slots and transitions across mixed ranges snap to avoid passing through unrelated functions.
  - One global timing gate admits each beat event for all flash/chase routes together. Flash duration is at most half the cap period. Continuous beat routes are rejected to prevent bypassing that gate.
  - Fire requests use the same monotonic clock as ticks. Repeated holds cannot extend the deadline. Holds require a nonempty client id; timed bursts may be unowned. Disconnect releases only requests owned by that client. After expiry or release, a new fire is blocked until tick returns an off frame; cooldown starts at that valid-clock frame and has a one-second floor.
- **Out-of-scope issues found:** The assigned test basename collided with tests/render/test_engine.py; resolved by the approved rename.
- **Follow-ups:** T4/T5 must publish every tick result, including zero frames on errors, with DMXOutput.set_frame(frame, expires_at=engine.frame_expires_at). Both engine and sender clocks must use time.monotonic seconds. Keep refreshing even unchanged looks. Default stale timeout is 0.5 s; the sender replaces stale frames on its next send and resumes only after a new set_frame call. A fog-on frame carries the earliest active fire deadline, which the sender enforces independently of freshness. Reconnect discards cached frames until set_frame is called again. A stopped process or blocked sender still depends on dongle behavior. Hardware qualification and calibration remain T6.
- **For GBrain (lead to promote):** Keep pytest test basenames unique in non-package test directories. This affected both DMX profile and engine tasks.
- **Deslop:** Removed duplicate clock validation in the initial implementation. For r1, reflowed the safety contract and removed obsolete maximum/cooldown descriptions from this handoff. Reviewed all changed code and prose; full verification was rerun after cleanup.

## Review r1 resolution

Read [review r1](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6161462307) in full and the lead's “Review r1 decisions” in origin/main's plan at 5fae0d8. No merge or rebase of main was performed.

- Blackout returns zero before route/palette/look evaluation. Fog expiry is processed first. Runtime evaluation errors return all zeros, cancel active fog, and expose an error in `Engine.last_error`. Invalid routes, including raw routes with no channel and fog routes, are rejected before registration.
- Added `DMXOutput(stale_timeout=0.5)`. Stale frames become all zeros until refreshed. Tests exercise both Pro and Open DMX senders with a stalled producer and subsequent refresh; the existing default-timeout sender test also checks zero output after a 0.65 s stall.
- Fog rearm waits for a returned off frame; cooldown starts then. Missed-tick tests cover deadline expiry and disconnect without intervening frames. The engine's emission boundary is its returned frame; callers must publish every result to the sender.
- Unowned holds raise ValueError. Timed bursts can be unowned and remain bounded.
- `Safety.unlock_strobe(fixture_id, channel_key, (low, high))` stores a measured safe interval in coarse DMX bytes. Passing None relocks the channel. Qualification must fit the selected capability range, so other ranges stay locked. Review r2 additionally keeps modes without any declared static/off state dark until qualified, and disallows partial calibration of F6 Programs with its companion speed channel. Fast-to-slow F1/F5 tests check lower-bound clamping as well as ascending F3/F6 upper bounds. Zero remains the strobe startup/off fallback where the manual gives no off range; autonomous modes with no static/off range require qualification before any fixture channel can light.
- `Safety.unlock_programs` takes the same arguments and independently qualifies an autonomous program interval. Unqualified Effect/sound-controlled capabilities are locked through manual, raw, look, route, chase and flash paths. Selecting a program at a capped chase rate does not qualify its emitted flash rate.
- Picker and palette updates skip fixtures without all RGB emitters. Explicit zero on an emitter with a NoFunction range selects that off range, including F1 White/UV.

All changes remain within the expanded owned files. No hardware was driven. Review r1 is addressed. Review r2 resolution follows; an independent review of the pushed head is still required.

## Review r2 resolution

Read [review r2](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6161633870) and the lead's “Review r2 decisions” at main commit 44486f8. No merge or rebase of main was performed. File scope remains the expanded T3 scope.

- `DMXOutput.set_frame(frame, expires_at=None)` accepts a finite monotonic hard deadline. At and after that deadline the sender substitutes zeros until a new frame arrives. `Engine.frame_expires_at` describes the latest returned frame; it is the earliest deadline of any nonzero fog channel, or None when there is no fog. Invalid deadlines are rejected at publication.
- T5 wiring must be sequential on the engine owner thread:
  ```python
  frame = engine.tick(time.monotonic(), audio, palette)
  output.set_frame(frame, expires_at=engine.frame_expires_at)
  ```
  Fire/release calls must use the same monotonic clock. Publish every tick result, including errors and blackout. The sender checks the deadline before each scheduled send; physical output changes at sender cadence, subject to serial I/O and dongle behavior.
- Configured cooldowns below one second are raised to one second. Invalid-clock ticks cancel fog and return zero, but leave the off-boundary pending; only a later valid-clock frame can start cooldown. The fake-Pro regression queues off and rearm attempts between sends, proves the off state reaches the transport, republishes just before the fire deadline, then stalls the producer and checks independent expiry.
- A successful reconnect clears cached data and deadlines under the publication lock. The new port receives zero frames until a subsequent set_frame. The short-retry regression keeps the cached frame inside its freshness window and proves no replay.
- F5 six-channel Auto has no declared static/off state, so the entire fixture remains zero until its active program range is qualified. A lit-look test checks the full frame and relock. The same rule keeps F4 dark while Programs is in its undocumented raw 0..10 range; selecting a documented qualified program enables output. F5's static three-channel RGB mode remains usable without program qualification.
- F6 Programs remains locked in the eleven-channel mode even after unlock_programs, because a single-channel interval cannot qualify its companion Program speed. Raw routes changing speed and loaded fast looks cannot bypass the lock. Companion qualification is deferred; there is no partial calibration. Review r3 derives these dependencies from profile names and capability metadata rather than fixture-specific checks.
- The known F1 Effect selection capabilities are static emitter selectors, as documented by the shipped chart. They retain normal slot behavior; Derby-only emits byte 111 while the separate Sound program remains locked. Unknown Effect capabilities remain conservative autonomous programs.
- Deslop simplified the earliest-deadline assignment and added precise helper types. The full verify block was rerun after cleanup; latest output is above and in the PR body.

No hardware was driven. Review r2 is addressed; the lead should arrange a fresh exact-head review.

## Review r3 resolution

Read [review r3](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6161755884) in full. Its three adjacent findings apply the existing lead decisions; file scope is unchanged. R2 findings remain resolved.

- Both backend send_frame methods accept the selected frame's expiry. The sender forwards the earlier of hard expiry and the publication freshness deadline. The shared serial-write helper rechecks immediately before port.write, after packet encoding and any Open DMX drain, break or mark wait. An expired payload becomes the protocol's all-zero frame. Fake-clock tests cross expiry during each Open wait and Pro packet encoding; a sender-level fake serial port also pauses across expiry during the break.
- Lock fallback selection now uses a declared non-autonomous static range, preferring an explicit NoFunction or closed range. It never chooses Auto merely because Auto includes zero. The imported Dimmer + Mode regression checks full dimmer with Auto 0..127 and ColorPreset 128..255: the locked output is [255, 128], including after relock. Without a safe fallback the fixture stays dark. Deadlines are computed from the final frame after fixture-wide locks.
- Companion-rate detection uses Speed/EffectSpeed channel capabilities, normalized channel/effect names and capability comments. It finds F6 Programs / Program speed and F3 Colour jump / Jump speed, and works on imported profiles with unrelated fixture identities. A generic unnamed speed control is treated conservatively as a dependency. Programs and dynamic macros with a companion rate channel stay locked despite single-channel qualification; static F3 colour presets remain available. Regressions cover raw speed routes and imported Effect and ColorPreset pairs.
- Deslop removed a duplicate deadline reset and reflowed the transport contract. Full verification was rerun after cleanup; latest output is above and in the PR body.

### Reviewer follow-ups for the lead

- **T5:** Publish every tick and its matching frame_expires_at sequentially on the engine owner thread, using the same monotonic clock for fire, tick and output. Wire control-client disconnects to engine.disconnect(client, now=...) on that owner thread so owned holds release.
- **T6:** Validate physical fixture darkness and measured flash rates, plus physical fog shutoff latency and dongle behavior during disconnect and process failure. The backend check prevents a new nonzero payload from starting after a checked deadline; it cannot retract bytes already handed to serial I/O or control a stopped sender. No hardware was driven in this task.

Review r3 is addressed; a fresh exact-head review remains required.
