# Handoff: 0026-t2 — Fixture profiles and loader (codex → lead)

- Date: 2026-12-02
- Type: return
- Ledger: 0026
- Spec: [0026 DMX lighting](../specs/0026-dmx-lighting.md)
- Plan: [0026 task T2](../plans/0026-dmx-lighting.md), including scope amendment d9e16c7
- Dispatch: [lead-to-codex](2026-12-02-0026-t2-dmx-fixture-profiles--lead-to-codex.md)
- Branch: orch/0026-t2-dmx-fixture-profiles
- Worktree: /home/t3box/.t3/worktrees/visualz/t3-ba58166e-f08c2502821a1707
- Base commit: ef9d403 (dispatch base); acknowledgement commit 92302e7
- PR: https://github.com/pepperhorn/visualz/pull/35 (draft)
- Port: 5462 (unused)
- Status: closed

## Goal
Load validated OFL-subset profiles and expose capability-based control descriptions for the six fixtures, without sending DMX.

## Scope
- In: profile loader, bundled subset schema, six fixture JSON files, profile tests, package-data entry.
- Files owned: `visualz/dmx/profiles.py`, `visualz/dmx/ofl-subset.schema.json`, `visualz/dmx/fixtures/**`, `tests/dmx/test_fixture_profiles.py`, task handoffs, and the one approved `pyproject.toml` package-data line.
- Out: output, engine, safety enforcement, state schema, server, UI, deployment, hardware verification.
- No changes to `visualz/dmx/__init__.py` or the ledger.

## Acceptance criteria
- [x] Six source-cited profiles load and validate; all remain `verified: false`.
- [x] Capability mapping covers intensity, colour components, pan/tilt fine channels, strobe, wheel slots, colour macros, programs, fog and raw fallback.
- [x] Fog channel has explicit `hazard: fog`; imported OFL fog/haze capability types also infer that hazard.
- [x] Tests run without hardware.
- [x] Ruff and full pytest pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

Additional packaging check: built a wheel with `.venv/bin/pip wheel --no-deps . --wheel-dir /tmp/0026-t2-wheel`, checked its JSON entries, extracted it outside the checkout and loaded all six profiles with the extracted package on PYTHONPATH.

## Known gotchas
GBrain consulted: `projects/visualz-stage-engine-pr-12` (native stack and separate hardware qualification). ADR [0002](../decisions/0002-native-renderer.md) applies. No new dependencies.

## Open questions
No missing fixture chart. Before enabling hardware output, confirm the U’King unit matches the RGBW 9/14-channel manufacturer sheet rather than the OFL gobo spot 9/11-channel variant, and confirm LCB803 is BeamZ 150.561. These are hardware qualification checks; no guessed spot/gobo channels were added.

## Receiver ack
Lead to record receipt in the ledger.

## Return
- Outcome: done; hardware verification remains T6.
- What changed: loader checks JSON shape, references, duplicate modes/channels, fine aliases and complete ordered DMX ranges. It preserves capability parameters and extra OFL metadata. Unsupported matrix/switching mode entries fail validation.
- Verification output:
  ```text
  All checks passed!
  478 passed, 177 skipped
  Installed wheel: all 6 profiles load successfully
  ```
  57 profile tests pass. Existing optional graphics/browser/process tests skip on this host. No DMX hardware was used.
- Deslop: reviewed code, fixtures, tests and prose. In the fix round, moved repeated test-local JSON imports to the module imports. Re-ran the exact verification command after cleanup.

### Interface for T3
- `load_profile(path_or_mapping) -> Profile`, raising `ProfileError` for invalid profile content.
- `load_builtin_profiles() -> dict[str, Profile]`, keyed by fixture filename stem.
- `Profile`: `name`, `modes`, `verified`, original JSON `data`.
- `Mode`: `name`, `short_name`, physical `channel_count`, coarse `channels`.
- `Channel`: `key`, zero-based `offset`, ordered zero-based `fine_offsets`, `resolution_bits` for capability ranges, `capabilities`, `hazard`.
- `Capability`: OFL `type`, generated control `kind`, inclusive `dmx_range`, original `parameters`.
- Fine aliases do not become separate controls. Null channels count toward footprint. `resolution_bits` describes OFL DMX range units (8-bit by default); fine offsets describe available output precision.
- Kinds: `intensity`, `colour`, `pan`, `tilt`, `strobe`, `wheel`, `macro`, `program`, `fog`, `raw`. Colour name is in capability parameters.
- Mixed channels retain separate capabilities and ranges: U’King dimmer/strobe must not be treated as one unrestricted intensity slider.

### Catalogue
| Fixture | Modes shipped | Source |
|---|---|---|
| F1 Magic1 153.733 | 7 | BeamZ manual V2.0, DMX chart p35 |
| F2 Rage 1500LED 160.715 | 6 | BeamZ manual V1.1, DMX chart p26, retailer mirror |
| F3 U’King Mini LED Moving Head | 9, 14 | Manufacturer user sheet mirrored by Manuals+ |
| F4 MultiRadiant 153.718 | 8 | BeamZ manual ver2, DMX chart p6, Billebro mirror |
| F5 LCB803 150.561 | 3, 6 | BeamZ manual V1.4, DMX chart p27, MaxiAxi mirror |
| F6 PAR12X12L | 6, 11 | Event Lighting manual V1.0, DMX chart pp4–5 |

Each JSON contains the source title and URL. OFL was checked first: no exact BeamZ/PAR12X12L entries; the U’King gobo redirect has different modes. F5 ships whole-bar modes; segmented 12/24/48-channel modes are not included.

### Decisions made
- Lead approved renaming the test file from `test_profiles.py` to `test_fixture_profiles.py` to avoid the existing media-test module collision. No test package marker was added because T1 also owns tests under `tests/dmx`.
- Lead approved only `"visualz.dmx" = ["*.json", "fixtures/*.json"]` in `pyproject.toml` package data (scope amendment d9e16c7). Built-wheel readback passed.
- Use manufacturer charts rather than substitute similarly named OFL fixtures.
- Magic1's manual labels channel 4 a master dimmer, but its chart selects effect combinations; expose program slots, not intensity.
- Preserve undocumented MultiRadiant program values 0..10 and U’King reset values outside 150..200 as raw ranges. Do not infer their behaviour.
- Strobe speed stays qualitative where charts provide no calibrated DMX-to-Hz curve. No numeric calibration was invented. T3 must account for unknown rates when enforcing the cap; F2/F4/F5 charts do not specify an off interval.
- OFL matrix insertion and switching channel aliases are outside the supported subset; mode references that require them are rejected.

### Follow-ups
T3 must enforce fog restrictions and strobe caps using these capability descriptions. T6 must check channel charts and calibrate strobe rates on the physical units before marking profiles verified.

### For GBrain (lead to promote)
Fixture identity can differ despite similar budget moving-head names: the OFL U’King gobo fixture uses 9/11 channels, while the titled RGBW manufacturer sheet uses 9/14. Preserve source identity through hardware qualification.

## Review fix round — review 6160873735 at 88e2a04
- Shared fog classification now covers `Fog`, `FogOutput`, `FogType` and capability types beginning with `Fog`, `Haze` or `Smoke`. Control mapping and physical-channel hazard inference use the same rule. This conservatively protects future related types; file and mapping imports are covered.
- The subset schema requires a nonempty string colour for `ColorIntensity` and rejects any explicit range on singular `capability`. Accepted integral JSON-decimal endpoints are normalized to Python integers. Invalid JSON mapping values raise `ProfileError`.
- Updated both F5 manual URLs to the working [MaxiAxi mirror](https://www.maxiaxi.com/amfile/file/download/file/3892/product/14948/) and corrected its revision to V1.4. Reviewer checked both shipped modes against p27; the replacement cover was checked in this fix round.
- Applied the non-blocking metadata suggestions: all bundled profiles point to the shipped subset schema, and F6's program-speed capability records the channel-9 precondition.
- Added 28 regression cases, for 53 profile tests. Ruff and the complete suite pass: 474 passed, 177 skipped. No hardware used. Changes remain within T2 ownership.

## Review fix round 2 — review 6161155175 at fe66994
- Moved the colour string constraint into the `ColorIntensity` conditional. Unknown capability metadata stays opaque and imports as raw; mapped colour controls still reject malformed or missing colours.
- Added four regression cases covering list/object colour metadata in file and mapping imports. Each checks raw fallback and metadata preservation. The existing malformed-`ColorIntensity` tests remain in place.
- Verification: Ruff passed; pytest reported 478 passed, 177 skipped, including 57 profile tests. Re-ran the full verification after orch-deslop review; no cleanup edits were needed.
