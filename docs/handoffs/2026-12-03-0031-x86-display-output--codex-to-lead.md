# Handoff: 0031 — x86 display output (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0031 · **Spec:** [0025](../specs/0025-x86-show-host.md), G2 / AC3
- **Dispatch:** [0031](2026-12-03-0031-x86-display-output--lead-to-codex.md)
- **Branch:** orch/0031-x86-display-output
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-9784f2c6-f2625678f8d076f9
- **Base commit:** 06fa33d
- **PR:** https://github.com/pepperhorn/visualz/pull/39 (draft)
- **Port:** 5510
- **Status:** closed

## Goal and scope
Resolve default x86 output before GL startup, request vsync, pace actual frames, and establish how to avoid the venue screen's interlaced preference. Owned files changed: `visualz/gl/__init__.py`, `visualz/schema/profiles.py`, `tests/gl/test_display_pacing_0031.py`, `tests/schema/test_output_sizing_0031.py`, `tests/schema/test_schema.py`, and the two 0031 handoffs. No changes to `visualz/__main__.py`, renderer detection, deployment, dependencies, or other task files.

## Outcome
**Outcome: partial pending host qualification.** Implementation complete within SDL's public controls. Progressive scanout on videopc still needs the host EDID workaround below and physical qualification. This PR does not claim to select a particular DRM timing when SDL collapses identical size/refresh modes.

## Acceptance criteria
- [x] Pre-GL x86 auto defaults use high output; a single connector's largest progressive mode name within 1920×1080 wins. Pi/ARM auto and explicit low remain 1280×720. Explicit dimensions win independently. Missing/ambiguous connector data uses the profile default.
- [x] On the pre-GL x86/high host profile, `set_mode(..., vsync=1)` requests swap interval 1; an error retries without vsync. Software pacing also covers drivers which only warn or ignore the request, at min(60, SDL current refresh). Render and flip time count toward the interval; status still measures completed frames without fabricating an fps cap. Pi/ARM keeps the original default-interval set-mode and flip-only swap behavior.
- [ ] Reported-fps cap remains pending the lead sampler follow-up after PR #40 merges.
- [x] Fake tests cover sizing, profile choice, mode-name preference, explicit settings, connector failures, vsync fallback, refresh lookup and timing.
- [ ] Same-size interlaced/progressive scanout selection needs the host fix below; SDL cannot expose this choice safely. No live host changes made.
- [x] Full verification passes after cleanup.

## Decisions made
1. Keep GL renderer detection authoritative for render quality. Architecture detection only supplies an early output-size default. Read DRM sysfs only when high output has an auto dimension; use its data only for a single connected connector to avoid guessing across displays or GPUs.
2. Query refresh through `SDL_GetCurrentDisplayMode(0)` in pygame's linked library (`ctypes.CDLL(pygame.base.__file__)`). Loading an arbitrary system SDL could query an uninitialised second SDL instance with pip wheels. The public SDL2 struct is stable; missing symbols or unknown refresh fall back to 60 Hz with a warning. SDL reports integer refresh, so fractional refresh precision is limited to rounding. Hardware verification must confirm actual pacing and fps.
3. [SDL 2.32 KMSDRM source](https://github.com/libsdl-org/SDL/blob/release-2.32.0/src/video/kmsdrm/SDL_kmsdrmvideo.c): `KMSDRM_AddDisplay` uses the active CRTC or preferred mode for its desktop default. `KMSDRM_GetDisplayModes` exports dimensions, integer refresh and format, retaining DRM mode index privately. SDL deduplicates those public values, so 1080i60 and 1080p60 cannot be distinguished through pygame. Sysfs mode-name preference chooses dimensions only, not the final DRM timing.
4. [SDL video source](https://github.com/libsdl-org/SDL/blob/release-2.32.0/src/video/SDL_video.c): `SDL_GetClosestDisplayMode` matches size/format/refresh, defaulting refresh to desktop. `SDL_GetDesktopDisplayMode` returns that default. Exclusive `FULLSCREEN` requests a mode; `FULLSCREEN_DESKTOP` preserves desktop timing and would preserve the interlaced problem. [KMSDRM hints](https://github.com/libsdl-org/SDL/blob/release-2.32.0/include/SDL_hints.h) select device/master access, not scan flags. Do not dereference private driverdata or modeset behind SDL.
5. Least invasive remaining host fix: prepare a connector-specific corrected EDID which advertises the screen's verified 1920×1080p60 timing as preferred and removes interlaced duplicates. Install it under `/lib/firmware/edid/`, include it in initramfs, and add `drm.edid_firmware=HDMI-A-1:edid/visualz-1080p.bin` to GRUB. Back up the existing EDID and GRUB settings first, rebuild initramfs/GRUB, reboot, and verify CRTC mode and stage status. Restore GRUB and reboot to roll back. This is a proposal for the lead, not an applied deployment. The existing `video=HDMI-A-1:1920x1080@60` failed qualification; forcing size alone cannot resolve SDL's duplicate timing choice. [Kernel EDID documentation](https://docs.kernel.org/admin-guide/edid.html) describes the supported firmware override.

## Verify with
```bash
xvfb-run -a sh -c '.venv/bin/ruff check . && .venv/bin/pytest'
git diff --stat main...HEAD
```

Verification output (post-cleanup, exit 0):
```text
All checks passed!
================= 762 passed, 93 warnings in 353.57s (0:05:53) =================
```
Warnings include the Xvfb driver's unavailable-vsync warning; software pacing remains active. Targeted schema/GL verification also passed all 25 tests. `git diff --check` passed. Only owned files appear in the branch diff. Implementation commit: `bfc3e41`; receiver acknowledgement: `3c2d3dd`.

## Known gotchas and cleanup
GBrain search `visualz display x86` returned no exact topic matches. Related pages read: `projects/visualz-stage-engine-pr-12`, `projects/visualz-overlays-pr-10`, `projects/visualz-five-mode-catalog-pr-29`; no display-mode workaround was recorded there. No GBrain writes.

The existing profile contract test now fakes absent connector modes; the host has a physical 1366×768 connector, which correctly changes high auto sizing. Initial pip setup hit cache disk quota; `--no-cache-dir` succeeded. Playwright was installed into the local venv only. First verification exposed fake-context SDL environment leakage; tests now isolate it. An exact floating-point sleep-count assertion was replaced with total-time tolerance.

Orch-deslop: reviewed the full code diff, tests, return document and PR prose. Kept the SDL fallback because the external driver may refuse vsync; kept sysfs error handling because connectors can disappear. Formatted only owned files. Final verification follows the cleanup.

## Follow-ups
- Lead: validate on videopc after merge, including `curl http://localhost:<port>/api/stage/status` and `sudo grep -m1 'mode:' /sys/kernel/debug/dri/1/state`; rerun 0025 mode fps qualification.
- `visualz/__main__.py` timestamps fps before drawing/swapping; its first reporting interval can include one extra startup frame. Actual swaps are paced, but strict first-sample accuracy requires moving fps sampling after `context.swap()` after 0030 (PR #40) merges, as a lead-owned quick follow-up. I did not edit it because the dispatch explicitly prohibits that change.
- Lead: sequence the connector-specific EDID override if SDL still selects interlaced output. Progressive scanout remains unqualified until then.
- For GBrain: SDL2's public mode identity omits interlace; same-size/refresh scanout fixes belong in a corrected host EDID rather than private SDL structure manipulation.


## Review round 1
Review on `c4daa93` found that the swap interval request and software pacing changed Pi presentation. Both are now gated by the existing pre-GL `host_profile() == "high"` check, which identifies x86. Other hosts call `set_mode(size, flags)` without a vsync argument and `swap()` only calls `flip()`; they do not query refresh, sample the pacing clock or sleep. New mocked ARMv7 and AArch64 tests assert those calls, alongside the existing x86 vsync/fallback tests.

The fps sampler finding remains a follow-up in `visualz/__main__.py`, owned by 0030 / PR #40. The lead will fix matching sample/count boundaries after #40 merges. This round leaves that file untouched and does not claim the reported-fps acceptance criterion is complete.

Round 1 validation:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 670 passed, 94 skipped in 311.89s (0:05:11) ==================

$ xvfb-run -a sh -c '.venv/bin/ruff check . && .venv/bin/pytest'
All checks passed!
================= 764 passed, 93 warnings in 342.37s (0:05:42) =================
```
The second run followed orch-deslop and covered the GL tests skipped without a display. The 27 targeted schema/GL tests also passed. `git diff --check` passed; only the owned GL module, GL tests and this return handoff changed during round 1. Orch-deslop reviewed the full branch diff and prose; no further cleanup was needed.
