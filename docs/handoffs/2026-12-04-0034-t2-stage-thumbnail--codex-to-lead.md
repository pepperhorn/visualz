# Handoff: 0034-t2 — Stage thumbnail (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0034; quick task, no separate spec/plan
- **Dispatch / acceptance:** [T2](2026-12-03-0034-t2-stage-thumbnail--lead-to-codex.md)
- **Context:** [T1 return](2026-12-03-0034-t1-stage-mirror--codex-to-lead.md)
- **Remote branch:** orch/0034-t2-stage-thumbnail
- **Adoption branch:** t2-adopt
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-b93a06c8-233762029d3a13ee
- **Base:** origin/main 71d9dc7 after #52 merged as e918dc5; adoption merge 25f0fcb
- **Port:** 5542; no development server started
- **Status:** closed; outcome done (fix round 1)
- **PR:** https://github.com/pepperhorn/visualz/pull/53 (draft)

## Goal and scope
The operator can open a non-sticky Stage thumbnail on any control page. Owned
files are web/index.html, tests/web/test_stage_thumbnail.py and the two task
handoffs. The lead extended ownership for fix round 1 to visualz/state/runtime.py,
only the GET image handler in visualz/server/__init__.py, and new focused files
tests/state/test_image_snapshot.py and tests/server/test_image_snapshot_headers.py.
The lead also authorized the additive captured_monotonic metadata field in
visualz/render/mirror.py. Scenes behavior, other server code/tests, dependencies,
ledger and deployment remain outside scope.

## Adopted and rebased
Adopted existing PR #53 at 520d73b on lead instruction, using local branch
`t2-adopt` because the remote branch is checked out in the prior idle worktree.
Merged origin/main rather than rewriting shared branch history. Conflicts in
Scenes HTML, tests and return documentation retain main's final #52 code.
The earlier blocked-return commit was not carried onto this branch.

The Stage code introduces no programmatic scrolling. Main's existing picker
and compact-Look calls remain unchanged, as explicitly directed by the lead.
The lead confirmed that partial Text overlap at 375×667 and 1280×900 is accepted
under native browser focus behavior. The broad coexistence test now compares
open-panel overlap against closed-panel overlap for every tabbed control through
Text; the Stage panel must not make it worse. The scroll-call recorder also runs.

## What changed
- Show/Hide stage header toggle with aria-expanded and aria-controls. Collapsed
  by default; localStorage remembers the choice, with denied-storage fallback.
- A 16:9 panel immediately below the header in normal flow, bounded by 480 px,
  available width and viewport height. Neither header nor panel is sticky;
  existing nav/footer measurements continue to define the CSS focus clearance.
- Cache-busted relative GET requests at about 2 fps. A single fetch/blob/decode
  chain runs at a time, with an eight-second network timeout. Images decode
  before replacing the visible frame, and replaced object URLs are revoked.
- Closing, scrolling the panel off screen, hiding the document, disconnecting or
  leaving the page stops demand. Epoch checks discard late frames. Reopening,
  scrolling back, visibility restoration and reconnection resume demand.
- Initial 404s retry at the normal rate. Five seconds of failures shows the
  unavailable message and slows retries to five seconds. mirror_error displays
  its text and selects slow retries; clearing it resumes normal polling.
- Freshness is based entirely on the JPEG response's X-Frame-Seq and
  X-Frame-Age-Ms. The server reads one immutable snapshot containing bytes,
  content type, capture sequence and monotonic capture time. Responses disable
  caching. The panel first observes a sequence baseline, then requires an
  advancing sequence and server age plus fetch/decode elapsed time below five
  seconds before showing a frame. Unchanged sequences never replace an image;
  an expiry timer hides a stopped feed even while a request is pending. Browser
  Date.now is used only for cache busting, never for freshness.

## Fix round 1
Addresses [review on acb5f7c](https://github.com/pepperhorn/visualz/pull/53#pullrequestreview-6182243584).
- Delayed old responses cannot borrow fresh telemetry: headers identify the same
  atomic snapshot as their bytes. Status remains relevant only for mirror_error.
- Operator clock offsets of ±10 seconds cannot affect freshness. Server age uses
  monotonic time; client transfer/decode delay uses performance.now.
- Panel width/height now fits the measured viewport room after header, nav and
  fixed footer. Header and panel join the existing ResizeObserver; resize updates
  both room and existing scroll-padding measurements. Waiting/error text remains
  inside the reserved frame, so it cannot expand the panel across the nav.
- Scenes behavior and out-of-scope picker scrolling are unchanged.

## Acceptance and verification
Chromium tests cover AC1–AC5: all seven control pages, persistence and denied
storage; cache busting/rate, serialized requests and decode, hidden document,
reconnect and close/reopen; first/persistent 404 and mirror_error; corrupt frames;
layout/focus at 375×667, 667×375 and 1280×900. Nine cases reuse main's Scenes Tab,
late-image/resize and notice regression functions with the Stage panel open.
The original Scenes test file is unchanged relative to main.

The freshness regression uses the actual image route and Runtime publication.
It seeds a 60-second-old JPEG, confirms that the real route returns 200 while the
UI hides it, publishes a fresh sequence and verifies recovery, lets capture stop
while successful requests continue, verifies expiry, then publishes a new frame
and verifies recovery again. Existing stub tests publish realistic metadata.

Required commands (scratch in this worktree):
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff origin/main...HEAD --check
git diff --stat origin/main...HEAD
```
Setup: Python 3.11 editable dev install plus Playwright 1.65.3; cached Chromium
revision 1255. TMPDIR points to .scratch in this worktree. Full software GL
verification additionally sets SDL_VIDEODRIVER=offscreen, PYOPENGL_PLATFORM=egl,
EGL_PLATFORM=surfaceless, LIBGL_ALWAYS_SOFTWARE=1 and DISPLAY=:99.

Prior adoption verification (acb5f7c), before fix round 1:
```text
$ .venv/bin/ruff check .
All checks passed!
$ TMPDIR="$PWD/.scratch" SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest
1159 passed, 1 warning in 795.88s (0:13:15)
$ git diff origin/main...HEAD --check
(no output)
```
All tests ran, including Chromium and software EGL: no skips. The warning is
pygame's existing pkg_resources deprecation. The pre-cleanup full run also passed:
1,159 tests, one warning in 785.36 seconds. The 18 thumbnail cases passed separately
in 89.47 seconds. The unchanged Scenes module passed in both full runs.

## Orch-deslop
Reviewed the owned code diff and task prose. No additional code cleanup was needed.
Replaced obsolete stacked-PR and full-Text-clearance claims in the return notes
and PR description. The full required verification passed again after the review.

## Decisions made / known gotchas
- Main's Scenes implementation is preserved; no focus repair or scrolling added.
- Scope extension explicitly authorized by the lead: runtime atomic image
  snapshot; only the GET /api/stage/image/{name} handler in the server; the two
  new focused backend test files. No other server code changed.
- The lead additionally authorized an additive captured_monotonic timestamp
  at readback in visualz/render/mirror.py. Existing captured_at stays intact.
  Snapshot age includes worker queue/encoding delay and never uses wall clocks.
  No capture work, lock behavior or demand logic changed.
- Runtime.image() retains its existing (bytes, content_type) return shape for
  other callers. image_snapshot() renews demand and applies the same retirement
  checks while returning the atomic capture identity. Metadata-free camera
  images still work and omit freshness headers.
- The first valid sequence after resume is a baseline; another sequence is
  required before display. Fresh frames expire using their server age plus
  locally measured fetch/decode time. No client/server clock comparison occurs.
- IntersectionObserver pauses demand outside the viewport. Normal-flow Stage
  height does not add sticky clearance to the measured nav/footer variables.
- Hardware performance qualification remains T1/lead work. Browser tests do not
  qualify live Intel performance or Pi capture support.
- GBrain pages consulted during adoption: Visualz preview picker for styled
  choices (install Playwright to avoid silent skips); Visualz stage engine merged
  (hardware qualification separate). Original implementer consulted Visualz Scene
  Builder release, Visualz phone layout release and visualz 0030 — HTTPS control
  UI on videopc. Relative URLs work for HTTP and HTTPS. No GBrain writes.

## Open questions / follow-ups
Lead arranges exact-head independent review; no merge or deployment authorized.
The accepted Text overlap remains main's behavior. Picker/compact-Look scrolling
is unchanged and outside this task.

## For GBrain (lead to promote)
A demand-driven image route may retain its last JPEG after capture stops. A 200
response does not prove live output. Capture identity and monotonic age must
travel with the image bytes in one atomic snapshot; unrelated telemetry cannot
validate a delayed response.

## Fix round 1 verification
Pre-cleanup full verification: 1,168 passed, zero skipped, one existing pygame
warning in 832.60 seconds. Focused backend/Chromium/EGL run: 43 passed, one
existing warning in 127.73 seconds. The existing real-GL mirror test ran, including
its software benchmark; these measurements do not qualify Intel hardware.

New coverage includes atomic publication during concurrent reads, immutable
snapshot identity, capture time unchanged by a server wall-clock change, old
response identity despite replacement, metadata-free image compatibility,
delayed old red JPEG across fresh green telemetry with decoded pixel checks,
±10-second browser clocks with real advancing capture, and nav hit-testing at
667×375 before any click can scroll it into view.

Orch-deslop reviewed the fix-round diff and prose. Removed obsolete telemetry
metadata from the mirror-error recovery test and wrapped new metadata literals.
Final full verification after cleanup:
```text
$ .venv/bin/ruff check .
All checks passed!
$ TMPDIR="$PWD/.scratch" SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest
1168 passed, 1 warning in 825.27s (0:13:45)
$ git diff origin/main...HEAD --check
(no output)
```
All Chromium and software EGL tests ran: zero skips. The only warning is the
existing pygame/pkg_resources deprecation. The server diff is confined to the
image handler; mirror.py changes only the additive capture timestamp. No
programmatic scrolling was added and the Scenes tests are unchanged.

An earlier full run was intentionally interrupted after 91 passing tests when
the lead authorized the renderer timestamp, so it could restart against the
final implementation. No failure was masked by that interruption.
