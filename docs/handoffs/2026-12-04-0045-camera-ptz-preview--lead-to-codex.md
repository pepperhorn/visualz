# Handoff: 0045 — PTZ buttons and a live camera preview on the control page (lead → codex)

- **Date:** 2026-12-04
- **Type:** dispatch (human: "Go ahead"; an early slice of 0027-T5, built before the 0028 UI split)
- **Ledger:** 0045
- **Branch:** orch/0045-camera-ptz-preview · **Worktree:** created by T3
- **Base commit:** current main
- **Port (if running a server):** 5650
- **Status:** open

## Goal
The operator can frame the OBSBOT Tiny from a phone. The control page's **Camera** section gets:
- a small **live preview**
- **hold-to-move** pan and tilt arrows, and zoom in and out
- the **6 saved positions**: tap to recall, with a save and rename action

It uses the camera API merged in #50 and #55. 0027-T5 will later move this into `web/js/camera.js` when 0028 splits the UI. Keep the code self-contained so that move is easy.

## Context you need
- **Camera API:** T3's return handoff `docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md`, section "API for T5", has the commands, args and status shape. In short:
  - Send `POST /api/stage/command` or the WebSocket command envelope with `target: "camera"`.
  - Commands: `absolute`, `hold` (speeds; refresh faster than 500 ms), `stop_motion`, `save_position`, `rename_position`, `recall_position`.
  - Status: `camera_control` (ranges, values, PTZ availability) and `settings.camera.positions`.
- **Hold-to-move must use the WebSocket path.** Its per-connection dead-man stops the camera when the phone drops off (#50, #55). Send `hold` about every 200 ms while a button is pressed, and `stop_motion` on release, pointer cancel, blur or visibilitychange. Use pointer events, and make it work with touch.
- **Preview pattern to copy:** the On Air stage thumbnail (0034-t2 #53, 0037 #54) and its endpoint `GET /api/stage/image/stage-mirror`:
  - `track_image_demand`: each request renews demand, and the first request may return 404
  - poll only while the panel is visible and open, never overlapping
  - decode before swapping
  - include the 0037 short-viewport rules
- **Preview frames:** the capture service already decodes a 640×360 RGB preview frame (`visualz/capture/__init__.py`, `_read_frames`/`_frame`). Serve it as a small JPEG, about 480×270, through the same named-image route, for example `camera-preview`, only while there's demand. Encode off the request path or cheaply. Never block capture and never take `Service._lock` across encoding.
  - The 0039 change means unread preview frames are no longer counted as drops. Keep it that way.
  - If T4 later reads frames too, both readers must work. Note it in the return handoff.
- **Cameras without PTZ** (`camera_control.ptz == false`): hide the PTZ controls, but keep the preview.
- **No programmatic scrolling** (0033 rule). Use measured heights and CSS only.
- Relative URLs only. The page is served over both HTTP 3502 and HTTPS 443.

## Scope
- **In:** the Camera section UI, the preview endpoint and its demand tracking, and tests.
- **Out:** recording buttons (leave them for T5), the renderer live layer (T4), and changes to camera command semantics.

## Files you own
- `web/index.html`: the Camera section and its JS/CSS only
- `visualz/server/__init__.py`: the camera-preview image route and registration only
- `visualz/capture/__init__.py`: a small, additive accessor for the latest preview frame, if needed; list it in the return handoff
- a new small module for preview encoding if it helps, e.g. `visualz/camera/preview.py`
- new tests under `tests/web/`, `tests/server/` and `tests/capture/`
- your own 0045 handoff files

## Acceptance criteria
- [ ] AC1: With a PTZ camera, pressing and holding an arrow moves the camera, and releasing stops it. Closing the tab or losing the connection mid-hold stops it through the dead-man. A Playwright test with a stubbed WebSocket or API checks the hold refresh cadence, and that `stop_motion` is sent on release, pointer cancel and visibility change.
- [ ] AC2: Zoom in and out work. The 6 positions recall on tap, and save and rename work. Names come from `settings.camera.positions`.
- [ ] AC3: The live preview shows while the Camera section is open and the tab is visible. It polls at about 2–4 fps, never overlapping, and makes no requests when hidden or closed. A camera without live capture, or with no frames yet, shows a short message, and the page stays usable.
- [ ] AC4: The preview endpoint serves a JPEG of about 480×270 from the latest preview frame. Demand-gated, it does no encoding when nobody is watching. It never blocks capture. Tested with a fake capture service.
- [ ] AC5: A camera without PTZ hides the PTZ controls and keeps the preview.
- [ ] AC6: Works at 375×667, 667×375, 568×320 and 1280×900, with no nav or footer overlap. Scenes sticky preview and On Air tests still pass. No programmatic scrolling.
- [ ] AC7: `ruff check . && pytest` pass, with the Playwright web tests actually running (playwright 1.65.3; DISPLAY=:99 or xvfb-run if needed).

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota.

**Deploy freeze:** videopc is away at a gig. The lead deploys and tests on the hardware afterwards.

---
## Receiver ack

I will add a self-contained Camera panel with demand-driven preview, WebSocket hold refreshes and stop events, zoom and six named positions. I own only the listed UI, image-route/registration, optional capture accessor, preview module, new tests and 0045 handoffs. No deployment or recording controls. GBrain consulted: `projects/visualz-camera-api-0027-t3`. No open questions.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
