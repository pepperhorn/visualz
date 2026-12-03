# Plan 0026 — DMX lighting

- **Spec:** ../specs/0026-dmx-lighting.md
- **Base:** main @ (see each handoff)
- **Verification (whole item):** `.venv/bin/ruff check . && .venv/bin/pytest`, plus a hardware check with real fixtures

## Approach
A new package, `visualz/dmx/`, built in layers. Each layer is testable without hardware.
1. **Output** (`output.py`): a 512-byte frame buffer, a fixed-rate sender thread, and two backends (Enttec Pro, Open DMX) chosen by auto-detection. A fake backend is used for tests.
2. **Profiles** (`profiles.py`, `fixtures/*.json`): an OFL-subset loader validated with jsonschema, plus shipped profiles for F1–F6.
3. **Engine** (`engine.py`, `safety.py`): converts patched fixtures, control values, groups, looks, audio routes and palette follow into a frame. The safety layer (grand master, blackout, strobe cap, smoke limits) is applied last and can't be bypassed.
4. **Persistence:** a schema version bump with migrations, plus backup inclusion.
5. **API and Lights UI.**

Layers 4 and 5 touch `visualz/schema/**` and `web/index.html`, which 0024 (scene layers, schema v4) and 0014 are still changing. They're planned now but dispatched only after those merge.

## Tasks

### T1 — DMX output layer and device setup
- **Depends on:** —
- **Route:** implement (default)
- **Owns:** `visualz/dmx/__init__.py`, `visualz/dmx/output.py`, `tests/dmx/test_output.py`, `deploy/udev/99-visualz-dmx.rules` (new), `deploy/install.sh` (udev rule install only), `deploy/test_install_dmx.py` (new)
- **Acceptance:**
  - The parts of spec AC1 that can be tested off-device.
  - Pro and Open DMX backends produce byte-exact output against a fake serial port: Pro label-6 framing; Open DMX break + start code + 512 slots at 250000 8N2.
  - Auto-detection picks Pro when a widget-parameters reply arrives, and Open DMX otherwise. A manual override is supported.
  - The sender keeps 30–40 fps while the caller stalls.
  - Unplug and replug recovers.
  - The udev rule creates `/dev/visualz-dmx` for FTDI-based dongles, and grants the `visualz` user access through the `dialout` group.
- **Verify:** `.venv/bin/ruff check . && .venv/bin/pytest`
- **Notes:**
  - `python3-serial` is an apt package; add it to `install.sh`'s package list.
  - Don't import anything from `visualz/server` or `web`.
  - Output starts all zeros.
  - Expose a small interface (`set_frame(bytes)`, `status()`, `close()`) that T3 will consume.

### T2 — Fixture profiles F1–F6 and the profile loader
- **Depends on:** — (parallel with T1)
- **Route:** implement (default)
- **Owns:** `visualz/dmx/profiles.py`, `visualz/dmx/fixtures/**`, `visualz/dmx/ofl-subset.schema.json`, `tests/dmx/test_fixture_profiles.py` (renamed from `test_profiles.py`, 2026-12-02, to avoid clashing with `tests/media/test_profiles.py`), `pyproject.toml` (only the `"visualz.dmx" = ["*.json", "fixtures/*.json"]` package-data line)
- **Acceptance:**
  - Spec AC2.
  - The loader validates the OFL subset (modes, channels, capabilities with DMX ranges) and maps capability types to control kinds (intensity, colour components, pan/tilt with fine channels, strobe, wheel/macro/program slots, fog output, raw). Unknown types degrade to raw.
  - Each shipped profile cites its source (the OFL fixture URL, or the manufacturer manual title and URL) and is marked `verified: false` until hardware-checked.
  - The smoke machine's fog-output channel is tagged as hazard type `fog`.
- **Verify:** `.venv/bin/ruff check . && .venv/bin/pytest`
- **Notes:**
  - F1 is the BeamZ Magic1 UV Derby Strobe.
  - F2 is the BeamZ 1500 W smoke machine with RGB LEDs, stock 160.715.
  - F3 is the U'King Mini LED Moving Head. Ship its common 9-channel and 14-channel modes if the manual has both.
  - F4 is the BeamZ LED MultiRadiant 5×3 W RGBAW, ref 153.718.
  - F5 is an "LCB 803" LED bar. Its brand is unconfirmed, probably BeamZ; find a matching manual.
  - F6 is the Event Lighting Lite PAR12X12L.
  - Look for each in the Open Fixture Library first, then the manufacturer manual.
  - If no trustworthy channel chart exists, don't guess. Ship what you can, and list the missing fixture with the exact info needed (the channel chart from the unit's manual or menu) under the return handoff's Open questions.
  - Don't edit `visualz/dmx/__init__.py` (T1 owns it).

### T3 — Engine and safety
- **Depends on:** T1, T2
- **Owns:** `visualz/dmx/engine.py`, `visualz/dmx/safety.py`, `tests/dmx/test_dmx_engine.py` (renamed 2026-12-03 to avoid clashing with `tests/render/test_engine.py`), `tests/dmx/test_safety.py`, `pyproject.toml` (add `pyserial` with its `# apt: python3-serial` comment only; T1 follow-up); from review r1 (2026-12-03): `visualz/dmx/output.py` and `tests/dmx/test_output.py`, for the stale-frame watchdog only
- **Acceptance:** spec AC4–AC8 at the engine level. It takes the audio features dict produced by `visualz/audio/analysis.py`, and the live palette.
- **Strobe cap with uncalibrated fixtures (from T2):** none of the six manuals gives a DMX-value-to-Hz curve, so a fixture's built-in strobe channel can't be capped by number. Default: built-in strobe channels are held at their "no strobe" value. They're unlocked per fixture in Settings with a maximum DMX value the operator measures during T6. Visualz-generated flashes (beat flash, chases) are capped at 3 Hz by timing. *Lead default, 2026-12-02; the human can change it.*
- **Review r1 decisions (lead, 2026-12-03; the human can change them):**
  - *Fail closed.* Blackout and fog shutoff are applied before any fallible evaluation. Invalid routes are rejected at registration. If evaluation raises at runtime, `tick` returns a frame with hazard channels at zero (or all zeros) rather than raising.
  - *Stale-frame watchdog.* `DMXOutput` gets a configurable stale timeout (default 0.5 s). If `set_frame` isn't called within it, the sender sends all zeros until the next frame. This covers a stalled producer holding a fog-on frame.
  - *Fog rearm.* A new fire is accepted only after the engine has actually emitted a fog-off frame; cooldown counts from that emitted frame, not from the theoretical deadline.
  - *Ownership.* Hold-to-fire requires a client id; unowned holds are rejected. A timed burst may be unowned because it ends by itself.
  - *Strobe calibration as an interval.* An unlocked built-in strobe stores the operator-measured safe DMX interval (or range plus direction), not a single maximum, so fast-to-slow ranges (F1, F5) clamp correctly. Unqualified ranges stay locked.
  - *Autonomous programs.* Sound-active and auto programs that may flash are locked like built-in strobes: not reachable from chases, flashes, routes, looks or raw until unlocked per fixture in Settings during T6.
  - *Colour on non-RGB fixtures.* The RGB picker and palette follow apply only to fixtures with RGB emitters. An explicit emitter-off maps into the channel's declared off range.

- **Review r2 decisions (lead, 2026-12-03; the human can change them):**
  - *Fog hard expiry.* `DMXOutput.set_frame` takes an optional monotonic `expires_at`. After it, the sender sends zeros until a newer frame arrives. The engine passes the fire deadline whenever any fog byte is non-zero, so a stalled producer can't carry fog past the burst maximum.
  - *Fog off boundary.* Cooldown has a floor of 1 s (a configured 0 is raised to 1 s), so the off state spans many sends and can't be coalesced away. Ticks with an invalid clock never start or credit cooldown.
  - *Reconnect.* After a reconnect the sender sends zeros until the next `set_frame` call. Cached frames are never replayed onto a new port.
  - *Modes with no safe static state.* If an autonomous program channel has no declared off or static range (F5 six-channel Auto), that fixture outputs all zeros in that mode until it is qualified in T6.
  - *Programs with companion channels.* A program whose speed or rate comes from another channel (F6 Programs + speed) stays locked until qualification can cover the companion channel too. No partial qualification.
  - *Static selectors aren't programs.* Static emitter or effect selectors (F1 Effect: All/Derby/...) stay normal slot controls. Only autonomous, sound-active or auto-running programs are locked.
- **Review r4 decision (human, 2026-12-03): deny by default.** It replaces case-by-case locks for anything the engine can't prove safe.
  - Startup is all zeros until the first operator action (control, look or route). The static fallback applies only after that.
  - Every strobe, program, macro, effect or speed channel is held at a value inside a declared off or static range. If the channel has no such range (including a fast-end 0, as on the F5 six-channel Strobe), the whole fixture stays dark until that channel is qualified in Settings.
  - Speed or companion metadata the engine can't resolve to a specific channel (by name or by number) is treated as linked to every program or macro channel in the mode. A single-channel qualification can't unlock it.
  - Some imported fixtures may stay dark until the operator qualifies them in T6. That is accepted.
- **Review r5 decision (human, 2026-12-03): remove the inference, final round.**
  - No parsing of comments or names to pair speed channels with programs. Every speed or companion channel in a mode is linked to every program, macro or effect channel in that mode. Unlocking any of them takes a joint qualification of the whole set.
  - Fallback and qualification ranges are computed at the emitted byte resolution. A range that projects ambiguously (one byte belonging to both an autonomous and a static range) counts as autonomous.
  - Grand master at zero sends every byte of each fixture's footprint to zero. It never picks a fallback or a qualified range.
  - After this round, merge if the review finds no defect affecting F1–F6 or the spec. Edge cases that only affect unusual imported profiles become follow-ups.
### T4 — Persistence and backup
- **Depends on:** T3, and 0024 merged (schema v4)
- **Owns:** `visualz/schema/**` (DMX additions and the migration), backup inclusion in `visualz/server/backup.py`, and their tests
- **Acceptance:** spec AC9.

### T5 — API and Lights UI
- **Depends on:** T4 and 0028 (the control UI split into ES modules). T5 owns a new `web/js/lights.js` module rather than `web/index.html`.
- **Owns:** DMX routes in `visualz/server/__init__.py`, the Lights section in `web/**`, and their tests
- **Acceptance:** spec AC3–AC6 end to end, plus the user-visible behaviour section.

### T6 — Hardware check
- **Depends on:** T5, and the 0025 7040 install
- **Route:** the human and the lead
- **Acceptance:** spec AC10. Flip profiles to `verified: true` per fixture.

## Merge order
T1 ∥ T2 → T3 → (0024) T4 → (0014, 0024-T3) T5 → T6

## Risks
- The dongle protocol is unknown. Open DMX timing from Python may flicker under load. Mitigations: auto-detection, a dedicated sender thread, and a recommendation to buy a Pro-type interface if flicker shows up during T6.
- Budget fixture manuals may be missing or wrong. T2 flags them rather than guessing, and T6 verifies on the units.
