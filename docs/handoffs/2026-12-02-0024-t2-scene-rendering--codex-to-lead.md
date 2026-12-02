# Handoff: 0024-t2 — Scene rendering (Codex → lead)

- Date: 2026-12-02 · Type: return · Ledger: 0024-t2
- [Spec](../specs/0024-scene-layers.md) · [Plan T2](../plans/0024-scene-layers.md) · [Dispatch](2026-12-02-0024-t2-scene-rendering--lead-to-codex.md) · [T1 exact contract](2026-12-02-0024-t1-scene-cue-contract--codex-to-lead.md)
- PR: https://github.com/pepperhorn/visualz/pull/32 (draft)
- Branch: `orch/0024-t2-scene-rendering`
- Worktree: `/home/t3box/.t3/worktrees/visualz/t3-a1518276-c517de10ce03fa43`
- Status: complete; awaiting lead independent review.
- Base: `57fb4df` (includes T1 `e0d753a`) · Port: 5442 (no server left running)
- Implementation commit: `5cef24dee5b62540c1307207c84f3e05bb6084d1`. Initial delivery head: `12ed5d5a55ea87dceda93a1e80f2d69c30d57679`. Review-round delivery head is reported with the PR.

## Goal and scope

Render the T1 atomic scene snapshot, ordered layers and deterministic animations with a composite preview for T3. Own `visualz/render/__init__.py`, new `visualz/render/preview.py`, `visualz/overlay/__init__.py`, new `visualz/overlay/scene.py`, the scene preview handlers/routes in `visualz/server/__init__.py`, `tests/overlay/test_scene.py` and T2 handoffs only. No editor, schema, Store, backup, Pi, deployment, merge, watch or child work.

## Acceptance criteria

- [x] Generator/image/solid backgrounds and ordered image/text/credits layers.
- [x] Independent cut/six entry and exit presets, hold/once/loop/gap and credits traversal.
- [x] Recall restart, hide cancellation, live snapshot consistency and standalone/Blackout compatibility.
- [x] Read-only saved/draft previews with shared clock, layout, compositor and look.
- [x] Deterministic pixels, resize/resource lifecycle, long credits and realistic mixed stacks.
- [x] Bounded texture cache and no layer-count cap; no Pi performance claim.

## Outcome

Stage generator, fixed-image and solid backgrounds share the look/postprocess pass. Fixed images use the existing coalescing decoder and fill crop; pending/missing images without a matching size/fit variant show black. Published decoder results must match the complete active request, and uploaded textures are invalidated when size/fit changes. The worker keeps only active asset/size/fit decoded variants. Scene images/text/credits draw back to front using the premultiplied compositor. The caller already passes one immutable Store snapshot to Engine and Overlay, so mode, look, background and stack use the same transaction.

Text entry/exit independently support cut, fade, four slide directions and scale. Stay, once, hold and post-exit repeat gaps use elapsed seconds, independent of the visual look speed. Cue generation changes restart all layers, visible additions start on first observation, hide/removal drops the clock, and re-show starts fresh. Content/timing/order edits preserve clocks for still-visible IDs; changing timing evaluates the new timing at the existing elapsed value. Zero-duration transitions cut; a zero-total-duration loop remains hidden.

Credits move upward at output pixels/second. Line spacing uses the styled font stride; traversal height is the maximum row offset plus that row's measured drawable height, including outline, shadow and padding. Culling includes any row whose measured drawable extent intersects the viewport. Each visible row uses the shared styled text rasterizer. Only rows crossing the viewport are rasterized, so credits can exceed the maximum texture height without cutting off later rows. Once disappears after traversal; loop adds a hidden gap. Position selects horizontal anchoring/x offset; scrolling owns y. Text expansion keeps the existing 4096-character bound and per-row rasterizer glyph/texture bounds. Still-image layers cap uploaded texture detail to the selected profile but retain configured display size. A copied animated-logo manifest becomes its first still frame.

Standalone overlays remain above scene layers, including explicit empty stacks. Null stacks preserve legacy composition. Overlay-inclusive Blackout covers both, while background-only Blackout preserves overlays. Resize recreates the overlay surface and drops any incompatible frozen legacy surface. Standalone animated logos prefetch the successor before acquiring the current frame, so cache eviction cannot invalidate the frame returned for immediate draw. Element textures retain at most 32 MiB, independent of layer count; no layer-count cap is added. This bounds memory, not frame time: stacks exceeding the working set can rerasterize each frame.

## T3 preview wire contract

`GET /api/scenes/{id}/preview?elapsed=3.25` previews the saved scene. Unknown saved ID returns 404 for GET and HEAD.

`POST /api/scenes/{id}/preview?elapsed=3.25` previews a **complete** scene document in `{"scene": document}`. The document ID must match the URL. It may be an unsaved new ID; no saved scene is required for POST. It never writes state, recalls, clears the stage, increments generation, or modifies a preset. Omitted optional background/layers preview generator/no layers; they do not inherit the running cue or standalone overlay.

Example new unsaved scene:

```http
POST /api/scenes/draft-act/preview?elapsed=0.2
Content-Type: application/json

{
  "scene": {
    "id": "draft-act",
    "name": "Draft act",
    "mode": "plasma",
    "look": {"style": "pixel", "pixel_size": 3, "colour_depth": 16, "dither": true, "palette": "neon", "brightness": 1, "contrast": 1, "saturation": 1, "speed": 1, "reactivity": 1, "halftone": {"dot_size": 6, "angle": 15, "shape": "dot", "style": "duotone", "ink": "@primary", "paper": "@background", "audio_pulse": 0}},
    "modes": {},
    "background": {"type": "solid", "colour": "#112233"},
    "layers": [{
      "id": "title",
      "type": "text",
      "visible": true,
      "variables": {},
      "texts": [{"text": "The Band", "position": "lower-third", "font": "Poppins", "size": 48, "colour": "@text"}],
      "timing": {
        "enter": {"preset": "slide-left", "seconds": 0.4},
        "exit": {"preset": "fade", "seconds": 0.6},
        "playback": "loop", "hold_seconds": 10, "gap_seconds": 5
      }
    }]
  }
}
```

The request above is literal JSON. Browser example using the current complete editor draft:

```js
const response = await fetch(`/api/scenes/${encodeURIComponent(draft.id)}/preview?elapsed=${elapsed}`, {
  method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({scene: structuredClone(draft)})
});
if (response.ok) {
  const url = URL.createObjectURL(await response.blob());
  // Set preview image src, then revoke the previous object URL.
}
```

Success: `200 image/png`, 640×360, `Cache-Control: no-store`. The renderer prefers the running stage status `resolution` (including a CLI `--size` override), falling back to configured stage output dimensions when no live resolution is published. It resolves the profile from the same status snapshot, then contains the result within 640×360 with black letterboxing. Theme and now-playing variables come from one request snapshot. Every visible layer starts at elapsed zero; finite `elapsed` accepts 0–86400 seconds, default zero. Layer clocks/layout/compositor/look are the same implementation as stage.

Errors: invalid JSON/document, ID mismatch, nonfinite elapsed/content, duplicate layer IDs, unknown palette/picture-set references or unknown registered asset references return 400 JSON via existing middleware. Draft validation runs the Store validator on a candidate of the same request snapshot, with no transaction or publication; its reference errors match save. Unknown GET/HEAD ID is 404. A concurrent render returns 503 with `Retry-After: 1`; unavailable EGL, renderer failure or the 20-second subprocess deadline returns 503. There is no server image cache and no persisted preview state. One isolated offscreen process runs per application at a time; client cancellation keeps the slot occupied until work completes. T3 should debounce/coalesce edits, keep one request in flight, ignore stale responses by draft revision/request sequence, revoke old object URLs, and retry busy responses without writing a live cue.

## Decisions and limitations

An isolated EGL pbuffer subprocess reuses Engine and Overlay without creating a Store or touching the live SDL context. No dependency was added; libEGL is part of the existing GLES platform. EGL tries the native default display then Mesa surfaceless. Host Mesa works with and without Xvfb; native Pi offscreen-context availability, throughput and USB capture coexistence require the lead's separately approved qualification. Failure is explicit 503, never a synthetic successful frame.

Previews use neutral audio, no camera capture, no boot address/standalone overlay and ignore Blackout to keep editing usable. Generator time is deterministic; preview does not reproduce the stage's audio, beat history, feedback textures or gallery transport position. Gallery and Kaleido preview readiness uses the same source selection as stage. Kaleido prefers an explicit `source_asset`; with null/no explicit source it uses the selected picture set’s initial item. Preview waits up to five seconds for the selected source. With neither source nor saved picture-set items, the existing procedural fallback remains. Camera capture/photos remain excluded from preview. Scene animation parity is tested at equal logical output size and elapsed times; scaled thumbnails can naturally round differently from full output. Solid backgrounds are opaque output; RGBA colours use RGB before the look pass.

No open scope questions. Lead next action: fresh independent exact-head review, then T3. Practical stack depth, Pi frame time and preview performance remain hardware qualification work, not claimed by these host tests.

## Verification

```text
.venv/bin/ruff check .
All checks passed!
LIBGL_ALWAYS_SOFTWARE=1 MESA_GLES_VERSION_OVERRIDE=2.0 xvfb-run -a .venv/bin/pytest -q tests/render tests/overlay
140 passed, 1 warning in 42.99s
xvfb-run -a .venv/bin/pytest -q tests/overlay/test_scene.py tests/server/test_scene_cues.py
42 passed, 1 warning in 36.70s
git diff --check
passed
```

Final full verification after orch-deslop:

```text
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
619 passed, 1 warning in 312.92s (0:05:12)
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
```

No skips. Playwright was installed in the worktree environment and uses the existing Chromium cache; no dependency files changed. The only warning is pygame's upstream pkg_resources deprecation.

One intermediate automatic-driver full run reached 618 passes but failed `test_crossfade_uses_shared_stage_mix_and_palette[star-tunnel]` during its initial plasma draw: EGL reported permission denied on host `/dev/dri` nodes and PyOpenGL could not retrieve a current context. That failure precedes the scene path. The original full run passed 617 tests before the final two preview/credits regressions were added; a subsequent 140-test render/overlay rerun and all 44 existing five-mode tests passed unchanged. Final qualification forces software GL to avoid host driver selection; the forced-GLES command above also uses software GL.

## Known gotchas and cleanup

GBrain search used `projects/visualz-overlays-pr-10`, `projects/visualz-stage-engine-pr-12`, `projects/visualz-five-mode-renderers-pr-24`, and `projects/visualz-overlay-integration-pr-11` as context; repo docs/T1 are the contract. Only the lead writes GBrain.

orch-deslop reviewed implementation, tests and this prose. Removed unrelated server formatting changes and avoided a separate preview animation/layout implementation. Cached credits font metrics and rasterized only visible rows. Final verification is rerun after cleanup.


## Review round 1

[Exact-head review](https://github.com/pepperhorn/visualz/pull/32#pullrequestreview-6160075998) identified four P2 findings on `12ed5d5a55ea87dceda93a1e80f2d69c30d57679`. All four are addressed within T2 ownership:

1. Decoder publications expose `ready_for(items, size, fit)` so consumers cannot upload a stale result from another request. Engine invalidates uploaded variants on size/fit changes and when switching between gallery and fixed-image sources. The worker prunes both at the start and publication of a request to exact active asset/size/fit keys. Gallery preserves its selected item and freezes its existing composed image while a new fit is prepared; resizing clears incompatible history. The blocked-decoder GL regression switches the same image from both fill and blurred-fill galleries to fixed fill, checks black while withheld, checks old texture deletion, exercises four sizes/cache cleanup, returns to gallery and resizes with the second item selected.
2. Shared `text_layout` measures the exact bounded rows rasterized by `text_image`, without allocating pixel surfaces. Credits cache these measurements, cull using drawable row heights and begin the loop gap only after the measured tail clears. Only intersecting rows are rasterized. Pixel regressions cover outlined, padded, shadowed `Ágj` credits in once and loop playback, including tail, end and gap/re-entry.
3. Preview uses the existing Store candidate validator for reference checks against its request snapshot; it does not call transaction or write state. Unknown palette and picture set drafts now return the same 400/error as save before invoking GL. Missing saved scene HEAD follows GET's 404 path.
4. Preview uses the live stage's published output resolution when present and settings-derived size otherwise. API pixel assertions check 80px side bars for a 1024×768 live override, a pixel-anchored layer's location, and the 16:9 settings fallback.

Additional renderer-owned changes cover `visualz/render/sources.py`, `visualz/overlay/layout.py`, new `tests/render/test_scene_sources.py` and the existing renderer source test double, within the plan’s file ownership. No Store/schema/editor files changed. No Pi, merge, watch or children.

Review-round checks:

```text
.venv/bin/ruff check .
All checks passed!
LIBGL_ALWAYS_SOFTWARE=1 MESA_GLES_VERSION_OVERRIDE=2.0 xvfb-run -a .venv/bin/pytest -q tests/render tests/overlay
146 passed, 1 warning in 43.30s
git diff --check
passed
```

The first full Chromium/Xvfb review-round run passed 624 tests (312.09s). Final post-cleanup verification adds the same-fit decoder case:

```text
.venv/bin/ruff check .
All checks passed!
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
625 passed, 1 warning in 304.55s (0:05:04)
git diff --check
passed
```

No skipped tests; full Chromium browser coverage ran. The only warning remains pygame/pkg_resources deprecation.

Review-round orch-deslop: removed the redundant variant check and replaced duplicated preview reference validation with the Store validator. Reviewed code/tests and updated the current wire contract above; retained shared measurement and decoder helpers instead of parallel rules. Ruff, diff, forced GLES and full Chromium/Xvfb passed again on the final diff. No dependencies, editor, schema or Store implementation changed.


## Review round 2

[Exact-head review](https://github.com/pepperhorn/visualz/pull/32#pullrequestreview-6160443596) identified two adjacent P2 regressions on `a0c1064c708aadc939f9070929618a44c33940b7`. Both reproduce before the fixes:

1. A three-frame standalone 512×512 animated logo lost its current GPU texture before draw under a 31-image scene cache. `_logo` now prefetches the successor first and acquires the current frame last; no cache allocation occurs between returning that texture and its draw. The retained 32 MiB byte budget is unchanged. A forced GLES regression runs six frames through two loops with 31 distinct 512×512 scene images, checks `glIsTexture` before and after each standalone draw, asserts the red/green/blue framebuffer pixels and checks retained cache bytes on every element draw.
2. Kaleido preview skipped waiting for a picture-set fallback when `source_asset` was null. Stage and preview now share Engine’s source selection helper, including explicit Kaleido asset precedence and picture-set fallback. The existing `_gallery` decode/readiness path remains shared. The endpoint regression recalls a saved scene, waits for the actual stage decode, and compares two HTTP preview PNGs to all stage pixels within one channel value. Parameter cases cover Kaleido picture-set fallback, explicit Kaleido source and Gallery; the decoded source center is `(17, 85, 51, 255)`. Explicit-source and Gallery controls passed before the fix; fallback failed before and passes after. The preview leaves saved/live state unchanged.

R1 decoder request keys/cache cleanup, credits measurements/gaps, draft reference validation/HEAD and live output geometry remain covered by the full and forced GLES suites. Only existing T2 renderer/overlay/preview/test files and this handoff changed. No API shape, dependency, editor, Store, schema, Pi, merge, watch or child work.

Pre-cleanup verification: Ruff and diff checks passed; full software-GL Chromium/Xvfb passed 629 tests with no skips (339.58s); forced software GLES 2.0 render/overlay passed 150 tests (54.36s). Only the existing pygame/pkg_resources deprecation warning.

R2 orch-deslop reviewed the code diff, regressions, return contract and PR prose. Removed the redundant current-frame temporary and the independent preview source predicate. Kept the shared source selector and bounded FIFO cache policy; no additional cleanup edits were needed. Final verification passed again after that review:

```text
.venv/bin/ruff check .
All checks passed!
LIBGL_ALWAYS_SOFTWARE=1 MESA_GLES_VERSION_OVERRIDE=2.0 xvfb-run -a .venv/bin/pytest -q tests/render tests/overlay
150 passed, 1 warning in 48.44s
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
629 passed, 1 warning in 325.17s (0:05:25)
git diff --check
passed
```

No skipped tests. Full Chromium coverage ran. Only the existing pygame/pkg_resources deprecation warning. Delivery head is the PR head reported with this return; the same draft awaits a fresh independent review.
