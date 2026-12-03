# Handoff: 0031 — x86 display output: native 1080p, vsync, progressive mode (lead → codex)

- **Date:** 2026-12-03
- **Type:** quick
- **Ledger:** 0031 (suggestions S21, S22, S23 in docs/wip/LEDGER.md, accepted by the human) · **Spec:** docs/specs/0025-x86-show-host.md (G2, AC3)
- **Branch:** orch/0031-x86-display-output · **Worktree:** created by T3
- **PR:** —
- **Base commit:** e900bdb
- **Port (if running a server):** 5510
- **Status:** open

## Goal
The 0025 hardware qualification on videopc (Intel HD 530, HDMI screen whose EDID prefers 1920×1080i) found three display defects. With default settings (stage width/height `auto`), Visualz on x86 must open the **progressive 1920×1080 @ 60 Hz** mode, render with **vsync**, and report a real fps at or below the refresh rate. Behaviour on the Pi (low profile, 1280×720 output) stays the same.

1. **S21:** `visualz/__main__.py:60` calls `stage_size(settings)` before hardware detection. `auto` resolves to `low`, so x86 opens at 1280×720. Detection runs later, from the GL renderer string (`visualz/render/__init__.py:25`, `Engine.__init__`).
2. **S22:** no swap interval is set (`visualz/gl/__init__.py:63` flips). At 1080p the stage status reports 300–474 fps with `target_fps` 60.
3. **S23:** SDL kmsdrm picks `1920x1080i` because the screen lists it first and marks it preferred, even with `video=HDMI-A-1:1920x1080@60` on the kernel command line. A progressive `1920x1080` 60 Hz mode (148.5 MHz) is available.

## Files you own
- `visualz/gl/__init__.py`
- `visualz/schema/profiles.py`
- `visualz/render/__init__.py` (detection only)
- new or existing tests under `tests/gl/`, `tests/render/`, `tests/schema/` (pick unique basenames; pytest uses rootdir-relative module names and basenames clash)
- your 0031 handoff files

**Do not touch `visualz/__main__.py`**. Quick item 0029 (port change) owns it right now. If the fix truly needs a change there, describe it in your return handoff and the lead will sequence it. Prefer a design that doesn't need one, for example:
- detect the profile before GL from `platform.machine()`, `/proc/device-tree/model` or `/sys/class/drm`, inside `stage_size` or `profiles.py`; or
- have `Context` pick the output size when it's given `auto`.

## Acceptance criteria
- [ ] With default settings on x86 (non-Pi), the output size is the connector's progressive 1920×1080 (or the display's largest progressive mode up to 1920×1080). The Pi still gets 1280×720 output for the `low` profile. Explicit `stage.width/height` settings still win.
- [ ] Vsync is requested (`SDL_GL_SetSwapInterval(1)` or the pygame equivalent, e.g. `pygame.display.gl_set_attribute`/`SDL_HINT`), with a fallback if refused. Reported fps never exceeds the refresh rate by more than rounding.
- [ ] When the preferred mode is interlaced, a progressive mode of the same size and refresh is chosen. Interlaced modes are used only when nothing progressive fits. Research how SDL 2.32 kmsdrm chooses modes (`SDL_GetClosestDisplayMode`, `SDL_GetDesktopDisplayMode`, `SDL_WINDOW_FULLSCREEN` vs `FULLSCREEN_DESKTOP`, hints such as `SDL_VIDEO_KMSDRM_*`) and document the mechanism in Decisions made. If SDL gives no control over interlacing, say so and propose the least invasive fix (e.g. a documented kernel `video=`/`drm.edid_firmware` step) rather than hacking around it.
- [ ] Unit tests cover the size and profile choice (Pi vs x86, auto vs explicit) and the progressive-mode preference, using fakes rather than a GPU.
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```
The lead checks on videopc after merge with `curl http://localhost:<port>/api/stage/status` and `sudo grep -m1 "mode:" /sys/kernel/debug/dri/1/state`.

## Receiver ack
I will resolve auto output size before GL renderer detection, preserve explicit sizes and Pi low output, request vsync with a paced fallback, and research SDL 2.32 progressive-mode selection. I will edit only the owned GL/profile/detection files, tests, and 0031 handoffs; `visualz/__main__.py` stays untouched. SDL interlace selection limits and any required host workaround will be documented in the return handoff.
