# 0026 — DMX lighting: fixture catalogue, simple controls, audio and palette links

- **Status:** approved (2026-12-02; open questions answered by the human)
- **Ledger:** 0026 · **Plan:** ../plans/0026-dmx-lighting.md (after approval)
- **Author:** lead · **Date:** 2026-12-02

## Problem
The band owns DMX lights. Today a cheap controller or each light's own sound-active mode runs them, so they don't follow Visualz's palette or audio. Running them through a generic lighting console means learning channel numbers. The goal is lights that an operator drives from the Visualz phone UI with clicks and sliders, and that can follow the same audio analysis and palettes as the visuals.

## Fixture inventory (from photos, 2026-12-02)
| # | Fixture | What it does | Notes |
|---|---|---|---|
| F1 | BeamZ Magic1 UV Derby Strobe | derby beams, UV and white strobe | small channel count per the box |
| F2 | BeamZ 1500 W smoke machine with RGB 3-in-1 LEDs (stock code 160.715) | smoke plus coloured LED wash | **a hazard device:** see Safety |
| F3 | U'King Mini LED Moving Head | pan/tilt spot, colour, strobe | typically 9- and 14-channel modes; confirm on the unit |
| F4 | BeamZ LED MultiRadiant 5×3 W RGBAW (ref 153.718) | multi-beam effect | |
| F5 | LCB 803 LED bar (brand to confirm, likely BeamZ) | RGB bar wash | |
| F6 | Event Lighting Lite PAR12X12L (60 W) | 12×12 W multi-colour PAR | |

Quantities and the exact DMX modes are recorded at patch time. The catalogue must not assume one of each.

## Goals
- G1. **Output:** one DMX universe from a USB DMX interface. The band's interface is an older basic DMX USB dongle on a cable. Its chipset and protocol are unconfirmed, so the output layer supports both common types, and auto-detects which one it has by probing for a Pro widget reply: Enttec DMX USB **Pro** protocol (a microcontroller makes the timing, as in DMXking ultraDMX), and **Open DMX** (FTDI raw: host-generated break, 250 kbaud 8N2). A manual override is available in Settings. Output runs at a steady 30–40 frames per second in its own thread or process, independent of the render loop. It works on the 7040 (0025) and on the Pi.
- G2. **Fixture library:** profiles in the Open Fixture Library (OFL) JSON format.
  - Import a fixture straight from OFL where it exists.
  - Where it doesn't, the repo ships hand-written profiles (OFL format) for F1–F6, written from each fixture's manual.
  - An OFL-format profile file can be uploaded for new fixtures.
- G3. **Patch:** a named fixture instance is a profile + mode + DMX start address + name (for example "Stage L PAR"). The UI warns about overlapping addresses and shows the DIP or menu address to set on the unit.
- G4. **Generated controls:** controls come from each channel's capability, not from hand-made layouts.
  - Intensity becomes a slider.
  - RGB, RGBW and RGBAW become a colour picker, with sliders for amber, white and UV.
  - Pan and tilt become a 2D pad (combined with the fine channels where the fixture has them).
  - Strobe becomes a rate slider.
  - Wheel slots, macros and built-in programs become buttons.
  - Raw channel values stay available under "advanced".
- G5. **Groups and looks:** select several fixtures at once ("all PARs"). Save the current state as a named look, and recall it with one tap with a fade time.
- G6. **Audio links:** a route maps a Visualz audio feature (`level`, `bass`, `mid`, `treble`, `beat`) to a capability on a fixture or group, with depth, min/max and attack/release. `beat` can step a chase or flash.
- G7. **Palette link:** colour-capable fixtures can follow the live Visualz palette (spec 0019).
- G8. **Safety controls** that are always visible: grand master, blackout, and a strobe rate cap (see Safety).

## Non-goals
- More than one universe, Art-Net/sACN output, or RDM. The output layer keeps a backend interface so OLA or Art-Net can be added later.
- Timecode or a cue-list theatre console. Scene-cue integration with 0024 is a later item.
- A fixture-profile editor UI. Profiles are files.
- Camera PTZ (0027).

## Safety
- **Smoke machine (F2):**
  - Its fog-output channel is never driven by audio routes, chases, palettes or looks.
  - It is fired only by a hold-to-fire button or a timed burst, with a configurable maximum (default 5 s) and a cooldown (default 30 s).
  - Output returns to zero when the button is released, the control client disconnects, or Visualz restarts.
  - Its LED colour channels are treated like any other colour fixture.
- **Strobe and flash (photosensitivity):** flashing is capped at 3 Hz by default across all strobe channels and beat flashes. The cap is set in Settings, and can't be raised from the Live screen.
- **Startup and shutdown:** on start, output is all zeros until the operator recalls a look or the configured startup look runs. On Visualz stop or crash, the interface holds or blacks out according to the dongle's behaviour, which is documented in the guide.
- **Isolation:** the guide recommends an isolated interface (ultraDMX2 PRO class) or an inline opto-splitter for long cable runs, and termination at the end of the line.

## User-visible behaviour
- A new **Lights** section in the control UI has three parts:
  - **Patch:** add a fixture by choosing a profile and mode, then give it an address and name.
  - **Live:** per-fixture and per-group generated controls, plus looks.
  - **Links:** audio routes and palette follow.
- Blackout and the grand master stay visible at the top whenever Lights is open.
- The DMX status line shows: interface found, port, frames per second, and errors.

## Constraints
- **Stack:** ADR 0002 applies. The output is pure Python with `pyserial` (apt `python3-serial`). The Pro backend writes Enttec Pro "Send DMX" packets (label 6). The Open DMX backend sends a serial break, then the start code and 512 slots, at 250000 baud 8N2. Open DMX timing depends on the host, so it runs in its own thread or process at a fixed rate, and the guide notes it may flicker under heavy load where a Pro-type interface won't. No OLA dependency is required. An optional OLA backend can come later through the same interface.
- **Storage:** profiles, the patch, looks and routes are stored through the existing state store, with a schema version and a migration. They're included in the System backup ZIP (spec 0015).
- **Profile files:** the OFL JSON subset in use (fixture modes, channels, capabilities with DMX ranges) is validated with `jsonschema` on import. Unknown capability types degrade to raw sliders.
- **Device access:** the service user needs access to the serial device. A udev rule gives the dongle a stable name (`/dev/visualz-dmx`) on both the Pi and x86.
- **Performance:** output and audio-route evaluation add under 5 % CPU on the Pi 3. Under render-loop stalls, DMX output keeps going.
- **UI:** `web/index.html` is shared with other UI work (see suggestion S19). The plan has to keep Lights UI work from colliding with 0014 and 0024 T3.

## Acceptance criteria
- [ ] AC1 — With a DMXking interface connected, Visualz finds it and sends one universe at a measured 30–40 fps. The status line shows the interface and the rate. Unplugging and replugging recovers without a restart.
- [ ] AC2 — The repo ships OFL-format profiles for F1–F6, each citing its source (an OFL entry or the manufacturer manual). Each has at least the mode used at this venue, and they validate on import.
- [ ] AC3 — Patching all F1–F6 fixtures by profile, mode, address and name works. Overlapping addresses are flagged.
- [ ] AC4 — Each patched fixture gets generated controls matching its capabilities, and moving a control changes the right DMX channel values (checked against the profile in tests).
- [ ] AC5 — Looks save and recall with fades. Groups apply controls to several fixtures at once.
- [ ] AC6 — An audio route (for example bass → PAR intensity, beat → derby chase step) visibly follows the music. Palette follow sets colour fixtures from the live palette.
- [ ] AC7 — Smoke can't be fired by any route, chase, look or palette. Hold-to-fire stops on release and on client disconnect. Max-burst and cooldown limits are enforced (tests).
- [ ] AC8 — Strobe and beat flash never exceed the configured cap (tests). Blackout zeroes every channel within one frame.
- [ ] AC9 — Profiles, patch, looks and routes survive a restart and are included in the backup ZIP. Schema migration tests pass.
- [ ] AC10 — `ruff check . && pytest` pass. A hardware check on the 7040 with real fixtures is recorded.

## Decisions (human, 2026-12-02)
1. **Interface:** a DMXking single-universe USB interface on a cable (confirmed DMXking brand, 2026-12-02). DMXking interfaces speak the Enttec DMX USB Pro protocol and make the timing on board, so **Pro is the expected backend**. Open DMX support stays as a detected fallback for other dongles. Isolation advice: use an inline opto-splitter for long runs unless the model is an isolated PRO. *Model confirmed 2026-12-03: DMXking USB DMX micro (ultraDMX Micro class: Pro protocol, not isolated). Use an inline opto-splitter on long runs.*
2. **Smoke machine:** controlled from Visualz with the Safety rules (hold-to-fire or timed bursts, 5 s max, 30 s cooldown by default, never from routes, looks, chases or palettes).
3. **Strobe cap:** 3 Hz by default, raised only deliberately in Settings.

## Open questions
None. Fixture quantities and DMX modes are recorded at patch time.
