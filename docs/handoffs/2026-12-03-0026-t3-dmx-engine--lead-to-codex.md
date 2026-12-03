# Handoff: 0026-t3 — DMX engine and safety (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0026 · **Spec:** docs/specs/0026-dmx-lighting.md · **Plan:** docs/plans/0026-dmx-lighting.md (task T3)
- **Branch:** orch/0026-t3-dmx-engine · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 358346e
- **Port (if running a server):** 5463
- **Status:** open

## Goal
A pure-Python engine that turns patched fixtures and operator intent into one 512-byte DMX frame per tick. Operator intent means control values, groups, looks with fades, audio routes, palette follow, and smoke fire actions. A safety layer runs last and can't be bypassed: grand master, blackout, the strobe and flash cap, and smoke limits. No persistence, HTTP or UI. Those are T4 and T5.

## Context you need
- Spec: G3–G8, the Safety section, Constraints, and Decisions (3 Hz cap, smoke rules).
- Plan T3, including the note "Strobe cap with uncalibrated fixtures (from T2)". That default is decided; implement it.
- Merged interfaces on main:
  - `visualz/dmx/output.py`: `DMXOutput` with `set_frame(bytes)`, `status()`, `close()`.
  - `visualz/dmx/profiles.py`: `load_profile`, `load_builtin_profiles`, `Profile`/`Mode`/`Channel`/`Capability`, control kinds, and the `hazard` tag (`fog`).
- Audio features: `visualz/audio/analysis.py` produces a dict with `level`, `bass`, `mid`, `treble`, `left`, `right` (0–1), `beat` (bool) and `beat_sequence` (int). Consume it as a plain dict; don't import the audio thread.
- Palettes: see `visualz/schema/palettes.json` and the palette code for the shape of a live palette (a list of colours). Accept a list of RGB tuples.

## Scope
- **In:**
  - `Patch` model: fixture id, profile, mode, start address 1–512, name. Validate footprint and range, and detect overlaps.
  - Per-fixture and per-group control state by capability kind: intensity, colour (RGB/RGBW/RGBAW/UV components, with the colour picker mapped to the fixture's emitters), pan/tilt including fine channels, strobe, wheel/macro/program slot selection, and raw.
  - Looks: snapshot plus recall, with a fade time and interpolation for continuous kinds. Slot kinds snap.
  - Audio routes: feature → capability on a fixture or group, with depth, min/max, attack/release smoothing. `beat` steps a chase or flashes.
  - Palette follow for colour fixtures.
  - `tick(now, audio, palette) -> bytes`, deterministic given its inputs and a clock.
  - Safety:
    - Grand master scales intensity only.
    - Blackout zeroes every channel within the same tick.
    - Strobe: a fixture's built-in strobe channels are held at their no-strobe value unless unlocked per fixture with an operator-set maximum DMX value. Visualz-generated flashes and chases are rate-limited to the cap, default 3 Hz, set only through a settings parameter.
    - Fog channels are only non-zero during an explicit fire action (hold or timed burst): maximum burst 5 s, cooldown 30 s by default. They're released on `release()`, on client-disconnect handling, and on engine start. Routes, looks, chases, palette and group controls can never write a fog channel.
    - Output starts all zeros.
  - Add `"pyserial>=3.5",  # apt: python3-serial` to `[project] dependencies` in pyproject.toml (T1 follow-up), in the same comment style as the existing entries.
- **Out:** schema and persistence, HTTP routes, web UI, OLA, and multi-universe.
- **Files you own:** `visualz/dmx/engine.py`, `visualz/dmx/safety.py`, `tests/dmx/test_engine.py`, `tests/dmx/test_safety.py`, `pyproject.toml` (the one dependency line only), and your own 0026-t3 handoff files.
- **Do not touch:** `visualz/dmx/output.py`, `visualz/dmx/profiles.py`, `visualz/dmx/__init__.py`, fixtures, schema, server, web, the ledger.

## Acceptance criteria
- [ ] Spec AC4–AC8 at engine level, proven by tests that use the six shipped profiles. Check exact channel values for at least: an F6 PAR colour change, F3 pan/tilt with fine channels, an F1 program slot, and F2 fog.
- [ ] Safety tests:
  - The fog channel stays zero under every non-fire path, including routes, looks, chases, palette, groups and raw controls.
  - Burst and cooldown limits are enforced.
  - Release and disconnect zero the fog channel.
  - Built-in strobe stays locked by default and is limited to the unlocked maximum.
  - Generated flashes never exceed the cap.
  - Blackout and grand master behave as specified.
- [ ] CPU budget: a benchmark test shows a tick for 6 fixtures with 4 routes takes well under 1 ms on the test host (report the figure).
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- Interface: DMXking USB DMX micro (Pro protocol, not isolated).
- Some profile ranges are raw because the manuals didn't document them (MultiRadiant programs, U'King reset). Never infer their behaviour.
- The U'King dimmer and strobe capabilities share a channel with separate ranges. Never treat it as one unrestricted intensity slider.
- Python must stay 3.11-compatible.

## Open questions
None.

---
## Receiver ack
I will implement a deterministic, single-universe engine and final safety pass in the owned files, using the six shipped profiles. Controls, groups, fades, routes, palette follow and capped beat actions must never bypass fog gating or strobe locks. I will add the pyserial dependency, verify the full suite, measure tick cost, and return a draft PR. No open questions.

---
## Return
