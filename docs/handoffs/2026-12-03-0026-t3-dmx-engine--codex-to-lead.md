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
Deliver a deterministic 512-byte engine with fixture controls, groups, looks, fades, audio routes, palette follow and a final safety pass. Implementation is complete; hardware qualification remains T6. The human-approved final r5 contract below supersedes earlier companion-pair inference, emitted-range and master-zero descriptions. R4 deny-by-default remains in force.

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
- [x] Generated flash timing, blackout and grand master are tested. Above zero the master scales intensity; at zero it clears every byte.
- [x] Six fixtures with four routes average 606.2 μs per tick on this host (2,000 ticks).
- [x] Exact verification passes after cleanup.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
.venv/bin/pytest tests/dmx/test_dmx_engine.py::test_tick_budget -q -s
```

## Known gotchas / decisions already made
- GBrain searched for `visualz DMX`; no DMX-specific keyword page was found. Context pages consulted: “Visualz stage engine merged”, “Visualz five additional modes in Live and Auto-cycle”, and “Visualz System backup ZIP release”. Repository docs govern this task.
- Profiles remain unverified on hardware. Some manuals provide no strobe-off range; r4 keeps the entire fixture dark until every such guarded channel is qualified. No numeric Hz mapping is inferred.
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
- **Commits:** bd5b1e4 acknowledges dispatch; 939d896 contains the initial implementation; fe97deb contains r1 fixes. 7d331bc contains r2 fixes. d2b5f2e contains r3 fixes. e5ddf81 contains r4. 72d8bd4 contains r5. R6 follows that commit and only fixes flash ownership and patch changes during fades.
- **What changed:** Added Engine, Patch, Route and Look models and the final Safety layer. Added engine and safety tests, the pyserial dependency, and a sender-side stale-frame watchdog.
- **Verification output:**
  ```text
  All checks passed!
  ====================== 628 passed, 191 skipped in 41.09s =======================
  6 fixtures / 4 routes: 606.2 us per tick
  1 passed in 1.33s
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
- `Safety.unlock_strobe(fixture_id, channel_key, (low, high))` stores a measured safe interval in coarse DMX bytes. Passing None relocks the channel. Qualification must fit the selected capability range, so other ranges stay locked. Review r2 additionally keeps modes without any declared static/off state dark until qualified, and disallows partial calibration of F6 Programs with its companion speed channel. Fast-to-slow F1/F5 tests check lower-bound clamping as well as ascending F3/F6 upper bounds. The r4 decision removes the former zero strobe fallback where the manual gives no off range; autonomous modes with no static/off range require qualification before any fixture channel can light.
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

Review r3 is addressed. The r4 policy and its calibration requirements follow.

## Review r4 decision and resolution

Read [review r4](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6161853068) in full and the human-approved “Review r4 decision” at main commit 4e15830. Scope is unchanged. Main was neither merged nor rebased.

### Decisions made: current safety contract

- Output remains all zeros until the first successful control, look recall or route registration. Palette-follow selection and an accepted explicit fire are control actions. Patch/group setup, snapshots and Settings qualification alone leave startup disabled. Once enabled, safety evaluates every returned frame.
- One generic rule handles every guarded strobe, program, macro, effect and speed channel: keep a value only in a declared static/off range or a measured qualified interval, otherwise choose a declared static/off fallback. If neither exists, clear the entire fixture footprint. Byte zero has no exception. The rule runs after grand-master scaling so scaling cannot re-enter an Auto range.
- The static proof uses capability declarations, including emitter-labelled static selection effects. Unknown effects and unknown raw ranges in guarded channels remain denied. Fixture-specific F1/F6 safety branches and separate program/strobe qualification registries were removed.
- `Safety.qualify_channel(fixture_id, channel_key, (low, high))` is the Settings API for measured standalone-channel intervals; None relocks it. Existing unlock_strobe and unlock_programs calls delegate to that same registry. A program or macro with a companion rate still cannot be qualified by a single-channel interval.
- Companion discovery resolves channel names, named effect ranges and one-based mode positions, including fine positions. `Controls channel 1.` links the named position. Out-of-range, unresolved or ambiguous list/range metadata links every program/macro in the mode. A resolved channel reference applies to every program/macro range there; a resolved effect name can identify the dynamic range within a mixed macro channel, preserving F3's static preset.
- Derived proof metadata is compiled once per validated immutable Mode. Measured intervals are checked at each tick. This keeps six-fixture/four-route ticks below one millisecond without weakening qualification checks.
- The full F5 footprint stays dark with only Auto qualified, including when Strobe is zero; qualifying Strobe is also required. Other shipped modes with undocumented off ranges need their independent strobe or speed channels qualified too. Existing live-control tests now explicitly configure fake measured intervals for those channels. Lock, rearm and transport regression assertions remain in place; T6 must supply actual measured intervals.
- Added untouched imported-profile startup checks, activation through controls/looks/routes, zero/one/relock F5 checks, standalone-speed denial, Effect/ColorPreset numbered-reference and unresolved-reference cases, conservative multi-channel linkage, and a final-byte check after grand-master scaling.
- Orch-deslop removed redundant special-case lock paths and retained one guarded-value rule. Full verification passed after cleanup; latest output is above and in the PR body.

### Reviewer follow-ups for the lead

- **T5:** Publish every tick and its matching frame_expires_at sequentially on the engine owner thread with the same monotonic clock. Wire owned client disconnects to release. Store and apply only explicit Settings qualifications; some fixtures remain dark until those measurements exist.
- **T6:** Validate physical darkness and flash rates, fog shutoff latency, and dongle behavior during disconnect and process failure. The tests use fake calibration and transports; no hardware was driven.

Review r4 is addressed. A fresh exact-head review remains required.

## Final review r5 decision and resolution

Read [review r5](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6162019549) in full and the human-approved final decision at main commit 12135bd. File scope remains unchanged; main was neither merged nor rebased.

### Decisions made: final safety contract

- Deleted comment parsing, numbered-reference parsing, name matching and named-range pairing for companion dependencies. A mode with any speed/companion channel links all such channels to every program, macro and effect channel in that mode. Metadata text cannot narrow this set. Channel names/types still identify channel roles and declared static selectors; they do not pair dependencies.
- Added `Safety.qualify_joint(fixture_id, mode, safe_ranges)` for a Settings measurement of that entire set. safe_ranges must contain exactly every linked channel, with a measured coarse-DMX interval for each. Passing None revokes the joint measurement. Partial mappings are rejected. Independent qualify_channel/unlock calls cannot assemble a joint qualification; changing or relocking a joint member invalidates the previous joint measurement.
- Each tick checks the complete combination after intensity scaling. Every linked emitted value must lie inside its measured interval, and that interval must fit the selected emitted capability range. An out-of-range member invalidates the whole combination. Only declared unambiguous static/off states remain eligible without a joint measurement; a required channel without one keeps the fixture dark. Independent channels retain their measured interval API.
- Removed range-narrowing assumptions in tests. Fake F3/F6 live rigs now use explicit whole-set measurements with program/macro channels held in their off ranges. Enabling a static F3 preset in a speed-bearing mode requires the corresponding whole-set measurement. F1 has no such companion set, so its static selector and measured standalone Sound program retain their previous behavior.
- Projected static ranges are now reduced by every projected autonomous range. An emitted byte that could select both is autonomous, never a static fallback. Qualifications for such a byte must fit an autonomous projected capability. The coarse-only 16-bit regression returns static byte 1, rejects byte 0 as an unqualified fallback, and also verifies the full-resolution mode.
- Grand master zero returns an all-zero frame before any policy fallback or qualified interval can run. It clears complete fixture footprints, including pan/tilt, colour, programs and fog, cancels active fog and clears frame expiry. Above zero it continues to scale intensity only. Both qualified and unqualified mixed-range cases are tested.
- Added both reviewer reproductions (`Controls channel 1 or 2.` and `Animation speed. Dimmer must be on.`), for Effect and ColorPreset variants. Tests prove individual qualification cannot enable them, a whole-set measurement can, an out-of-range member darkens output, and relock/revocation invalidate the measurement.
- Orch-deslop removed stale profile typing from the safety protocol and clarified emitted qualification bounds. Full verification was rerun after cleanup; latest output is above and in the PR body.

### T5/T6 follow-ups

- **T5:** Publish each frame with its matching frame_expires_at sequentially on the engine owner thread, share time.monotonic seconds and release owned holds on disconnect. Persist and apply a joint measurement as one Settings object for the whole mode set; do not construct it from separate channel qualifications. Pass the patched Mode to qualify_joint.
- **T6:** Measure the full allowed joint combination, flash rates, physical darkness, fog shutoff latency and dongle behavior under disconnect/process failure. Tests use fake calibration and transport; no hardware was driven.

This completes the human-approved final fix round. The lead owns the fresh exact-head review and merge decision; unusual-import-only follow-ups follow the human's final-round policy.

## Review r6 resolution: two shipped-fixture blockers

Read [review r6](https://github.com/pepperhorn/visualz/pull/37#pullrequestreview-6162150544) in full. The human approved only the two shipped F6 fixes in this round. Safety policy, profile classification and transport behavior remain the r5 implementation.

### Decisions made

- Reject conflicting beat-flash registrations with ValueError rather than merging pulse windows. One flash owner per emitted fixture channel preserves the existing route timing and precedence without adding a second pulse-composition layer. Resolve groups to fixture channels and generate the controlled channel keys, so raw and generated controls on the same emitted byte conflict too. Zero-valued and shorter routes are included because they can split a positive pulse.
- Validate candidate group membership against all registered flash owners before storing it. A rejected group update leaves the previous membership intact; a group edit cannot introduce a direct/group ownership collision after registration. Continuous routes and chases are unchanged.
- The reviewer's three-route reproduction runs on shipped F6 six-channel Red. The first route registers; the conflicting second and third routes are rejected. At 40 Hz the emitted bytes have exactly three rising edges at 0.025, 0.375 and 0.725 s, with at least 1/3 s between them. Direct-first and group-first orderings are tested. A separate case checks raw/generated overlap through a later group edit.
- A fixture absent from either active fade snapshot is skipped by that fade. Existing fixtures continue and the fade clears at completion. Added fixtures retain their default or current routed state. The reproduction checks 64 at t=0.5, 128 at t=1 and 255 at t=2/3 on the original fixture, with no error. Removing one patched fixture through the existing public mapping also leaves the remaining fixture's fade running and clears removed slots. No new removal API or patch lifecycle behavior was added.
- Orch-deslop moved the scratch allocation outside the per-target validation loop and included the conflicting fixture/channel in the error. Full verification was rerun after cleanup; latest output is above and in the PR body.

### Reviewer follow-ups for the lead

- **Unusual imported dual-role channel:** r6 notes that a typed program named `Mode Speed` can be excluded from the program set because it is also classified as speed. The reproduction uses a separate EffectSpeed channel and independent qualifications to emit [10, 200]. This shape is absent from F1–F6 and is recorded as an imported-profile follow-up under the human's final-round policy. It was not changed in this two-fix round.
- **T5:** Publish frame/deadline pairs on the engine owner thread, release owned disconnects, persist joint qualification as one Settings measurement, and surface flash-registration/group-edit validation errors to the operator.
- **T6:** Measure physical darkness, flash rates and fog shutoff, plus dongle behavior under disconnect and process failure. No hardware was driven.

Both authorized r6 blockers are addressed. The lead owns fresh exact-head review and the merge decision.
