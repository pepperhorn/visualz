# Handoff: 0001-t3 — overlay (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [0001 T3](../plans/0001-audio-reactive-visuals.md)
- **Dispatch:** [lead → codex](2026-12-01-0001-t3-overlay--lead-to-codex.md)
- **Branch:** orch/0001-t3-overlay
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-ff6c1914-9b17096db83c277b
- **Base commit:** 67b08f9 (dispatch base)
- **PR:** https://github.com/pepperhorn/visualz/pull/10
- **Port:** 5213 (no server started)
- **Status:** blocked on caller/package wiring outside ownership; owned renderer work complete

## Goal

Implement T3's shared Pillow preview/layout, cached ES 2 overlay drawing, animations, logo loops, example templates, fonts and boot control address.

## Scope

- **In / files owned:** `visualz/overlay/**`, `visualz/fonts/**`, `tests/overlay/**`, task acknowledgement and this return document.
- **Out:** shared schema/server/main/package configuration, T2/T4/T5, Pi access and deployment. Ledger untouched.

## Acceptance criteria and current result

- AC7: image/loop logos support corner, margin, aspect-preserving size and opacity. Profile controls texture resolution, frame rate and count; requested display size is independent of texture resolution. Current/next textures only remain cached per live loop. Simulated GL checks cover bounded allocations over repeated loops.
- AC8: fonts, weight, tracking, uppercase, RGBA colours/background, padding, outline, shadow, multiline alignment, anchors and offsets. Uploaded fonts resolve under data/assets. All mockup families bundled, including Poppins weights and four pixel families; per-family upstream OFL notices and LICENSES.md included.
- AC10 stage: cut/fade/slide/MTV entry and leave; periodic MTV visibility; outgoing overlay fades on clear or replacement. Hidden MTV overlays do not flash when cleared. State remains the source of active selection. UI ordering/next/previous remain T4.
- AC11/AC12 stage: referenced variables and theme changes invalidate cached text; unrelated variables preserve textures. Layout code is shared by stage and preview.
- Three example JSON files mirror the existing first-run schema defaults. Logo bug intentionally has no asset until the user uploads/selects a logo; store seeding was already implemented by T1.
- Boot address rendering is implemented for the first 20 seconds, with hostname/IP/IPv6 URLs taken from the runtime stage registry, but requires the caller wiring below.
- Off-device tests pass. Physical Pi drawing, performance and projector readability remain unverified. No Pi access performed.

## Required caller/package changes (outside ownership)

1. `visualz/__main__.py`: instantiate `Overlay(context, args.data_dir, runtime=runtime)`. Current caller supplies no runtime. Without this change the boot URL is absent and an automatically detected high profile cannot be used by overlays (explicit high still works). The optional keyword preserves T1 callers.
2. `visualz/server/__init__.py`, preview handler: pass `data_dir=store.data_dir` (Store stores a Path at this attribute) and `theme=store.get()['settings']['theme']` to `render_preview`. Current handler passes only template/variables/size, so it uses the default theme and a relative `data` directory. Custom-theme/uploaded-asset endpoint previews are therefore not integrated yet. Renderer tests exercise both keyword inputs directly.
3. `pyproject.toml`: include fonts, licences and examples in package data for wheel installs, e.g. under `[tool.setuptools.package-data]`, `"visualz" = ["fonts/*/*.ttf", "fonts/*/OFL.txt", "fonts/LICENSES.md"]` and `"visualz.overlay" = ["examples/*.json"]`. Source checkout runs work; wheel asset delivery needs this explicit packaging seam.

Please dispatch these shared-file changes before marking T3 integrated. No shared contracts were edited.

## Verify with

```bash
.venv/bin/ruff check . && .venv/bin/pytest
xvfb-run -a .venv/bin/pytest tests/overlay -q
```

Final post-deslop result:

```text
All checks passed!
171 passed, 4 skipped in 11.87s
16 passed, 1 warning in 0.86s (Xvfb overlay tests)
```

A further full verification after normalizing licence line endings passed: 171 passed, 4 skipped in 11.97s. Four headless skips require a display. All display-dependent coverage also passed in a combined Xvfb run: overlay, media ingest/GL, smoke and application-process tests, 28 passed. The sole Xvfb warning is pygame's upstream pkg_resources deprecation.

## Decisions made

- Texture animation uses shader uniforms, with a shared quad rather than allocating geometry every frame. Cache eviction releases inactive elements and superseded loop frames. Transitioning between two templates can retain two loop pairs temporarily.
- Loop frames are separate files, decoded/uploaded at most current/next per draw; low profile resamples high-profile manifests. This avoids eagerly allocating all frames. Decode/upload cost on the Pi remains unmeasured.
- Text raster dimensions cap at 2048 per axis to bound allocations and fit the Pi texture limit; excessively long text clips. Sizes and offsets are output pixels, as specified by T1. Preview callers that want proportional thumbnails should render at output size and downscale the returned Pillow image.
- Missing/deleted media skips the logo with a logged error. Missing font files fall back to bundled Poppins. Animation and blackout still advance.
- Font notices copied from google/fonts/ofl; only line endings and trailing whitespace normalized. Fonts are never fetched at runtime.
- No ADR proposed.

## Known gotchas / GBrain

GBrain search `visualz overlay` found no keyword-matching project page; unrelated semantic results were not used. No GBrain writes performed.

## Open questions

No product questions. Integration is blocked only on the three scoped-out caller/package changes above.

## Return

- **Outcome:** partial integration; owned renderer and tests complete, ready for review.
- **Deslop:** reviewed the code diff and prose; moved repeated imports, retained only explanatory comments and media/font error handling, normalized upstream notice whitespace. Required verification passed again.
- **Follow-ups:** wire runtime/preview/package data; review draft PR; run the human Pi smoke/performance gate before deployment.

## Renderer review round 1

Review: https://github.com/pepperhorn/visualz/pull/10#pullrequestreview-6127174628 against e71eda6029017e50fb73ec04f5568d7eaa16eb91. All five renderer findings addressed in this round; the runtime, HTTP and package seams above remain outside scope.

1. Normalize trailing newlines on template colours and resolved theme colours. Store accepts these because the schema regex ends with `$`. Regression saves an active template and theme through Store and draws its immutable snapshot, covering direct hex and theme references on text, background, outline and shadow.
2. Bound text expansion to 4096 characters before font work. Default tracking uses whole-line shaping, exponential prefix measurement and binary search to retain only a texture-width prefix. Explicit tracking has a 128-glyph work budget per block, including overlapping/backward glyphs; both paths bound vertical work to texture height. Excess content is omitted. Regressions measure font call sizes/counts for literal and substituted titles of 1000, 5000 and 50000 characters with default, positive and negative tracking; output and work stay bounded. Host measurements for default-tracking 40 px Poppins titles were 5.72, 4.36 and 3.95 ms respectively in one run. Pi timing remains unverified.
3. Rasterize fill, stroke and shadow coverage to separate masks, then alpha-composite coloured layers over the background box. Regression requires a half-alpha red glyph interior over opaque blue to be `(128, 0, 127, 255)`. Xvfb tests compare stage RGB against composed previews for opaque and translucent text.
4. Use the same stroked bounds for each line's width and position. Single-line output is identical across left/centre/right alignment; multiline tests require preserved stroke coverage and padding. Integer alignment offsets avoid subpixel shifts in mask coverage.
5. Retain entry opacity and displacement in the outgoing pose. Fade leaves hold that position; slide leaves interpolate from that position toward off-screen. Tests interrupt slide entry with both fade and slide leave and require continuity at the switch.

Verification before deslop: Ruff clean; 184 passed, 5 display skips headless; combined Xvfb overlay/media/GL/smoke/process coverage: 42 passed, one pygame pkg_resources warning. Post-deslop verification is recorded below. No Pi access, merge, runtime/HTTP/package edits or PR watching.

Deslop reviewed the changed renderer, regressions and this prose; grouped the work-budget constants beside the other layout constants. No generic exception handling or unrelated refactor added.

Post-deslop verification:

```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
184 passed, 5 skipped in 12.22s
$ xvfb-run -a .venv/bin/pytest tests/overlay -q
30 passed, 1 warning in 1.19s
```

The five skips are display-dependent coverage (including two foreground variants of the stage/preview test). The Xvfb runs above cover these paths. The only warning is pygame's upstream pkg_resources deprecation.

## Renderer review round 2

Review: https://github.com/pepperhorn/visualz/pull/10#pullrequestreview-6127374537 against 7f23327000d0d811f00c1d495221dc5ca088dac5. All three remaining renderer findings addressed. Runtime/main, HTTP previews and wheel packaging remain separate work, as described above.

- **Narrow-title work:** default tracking now has a 256-glyph budget per block, independent of glyph width. This supersedes round 1's default-tracking limit: expansion still stops at 4096 characters, but shaping/rasterisation stops at 256 glyphs (128 with explicit tracking). Pixel/height bounds still apply. Narrow literal and substituted 8 px Poppins titles of 256, 4096 and 50000 i's produce identical output. Regressions count cumulative getbbox/getmask2 input, rather than relying on host timing. Seven-sample median measurements here were 4.92 ms for 256 i's and 4.49 ms for 4096 i's. These limits omit excess text; Pi timing is unverified.
- **Outline seam:** generate the full stroked coverage and fill coverage separately; subtract fill to obtain the outline-only coverage. Add their colour/alpha contributions in premultiplied space, then composite the combined glyph layer once over shadow and background. White fill plus white outline now matches every alpha pixel of a solid Pillow stroked reference, including the fully covered inner boundary. Tests cover both opaque and half-alpha white stroke/fill.
- **Rapid selection:** if a selection interrupts an existing leave, evaluate the visible layers at that timestamp and flatten them into one output-size RGBA image. The flattened image becomes the outgoing layer while the newly selected template enters. Further interruptions replace that image with the current composite, preserving A/B visibility through C and subsequent taps. Boot address and blackout are excluded from the frozen image and remain live. Outgoing logo motion freezes in this flattened image. No chain of old overlays accumulates.

### Transition resource budget

Raster source images are retained beside their cached GL textures to assemble an interrupted composite. After a draw, at most one frozen full-output image/texture remains, alongside the selected template's element textures and loop current/next pair. During replacement, the old and new frozen images/textures may coexist briefly before cache eviction. At 1920×1080 one frozen RGBA image is 8,294,400 bytes (7.91 MiB); retaining CPU bytes plus its GPU texture costs about 15.82 MiB, excluding driver overhead. Compositing and upload happen on selection, so peak Pi selection latency still needs hardware measurement.

A → B → C regressions compare complete RGBA composites at the same timestamp for fade and slide entry, then repeat twenty further taps. They assert continuity, no more than one retained frozen texture, bounded live textures, and cleanup after clear/expiry. Real ES 2 tests compare framebuffer RGB before/after the third selection under Xvfb, within two intensity levels of rounding.

### Verification

Before deslop: Ruff clean; 190 passed and 7 display skips headless; combined Xvfb overlay/media/GL/smoke/process run: 50 passed, one pygame pkg_resources warning. Deslop reviewed renderer code, regressions and prose; replaced a nested conditional expression in transition capture with explicit branches. Post-deslop results follow below. No Pi access, runtime/HTTP/package edits, merge or PR watching.

Post-deslop verification:

```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
190 passed, 7 skipped in 12.32s
$ xvfb-run -a .venv/bin/pytest tests/overlay -q
38 passed, 1 warning in 1.56s
```

All seven headless skips require a display; corresponding coverage passed in the combined Xvfb run. The warning remains pygame's upstream pkg_resources deprecation.
