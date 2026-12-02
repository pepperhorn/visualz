# 0025 — OptiPlex 7040 as the show machine (x86 host)

- **Status:** draft
- **Ledger:** 0025 · **Plan:** ../plans/0025-x86-show-host.md (after approval)
- **Author:** lead · **Date:** 2026-12-02

## Problem
The Pi 3 (videopi) is the show machine, and it's at its limits:
- It renders at a low internal resolution (480×270, upscaled to 720p).
- In the first X32 hardware test the recorder dropped 109,406 frames and Stop timed out (spec 0003, ledger 0003). The Pi shares one USB 2.0 bus between the mixer, the recording drive, Ethernet and any camera.
- It can't keep two USB cameras open.

The human has picked a Dell OptiPlex 7040 SFF to replace it. The 7040 has a 6th-gen Intel Core CPU, HD 530 graphics, USB 3.0, DisplayPort ×2 + HDMI, and runs on mains power.

x86 already has a secondary install path: `deploy/install.sh` accepts Ubuntu Server 24.04+ amd64, `docs/guides/pi-setup.md` has an "Ubuntu Server" section, and spec 0001 defines a `high` hardware profile for desktop-class GPUs. None of it has been tried on real hardware (ledger suggestion S3, which proposed a NUC). This item makes the 7040 the qualified primary show machine.

## Goals
- G1. The 7040 runs Visualz from the existing installer on Ubuntu Server 24.04 LTS (amd64). It boots straight to the stage, with no desktop.
- G2. The `high` profile is detected automatically: internal resolution equal to the output (up to 1920×1080) at 60 fps.
- G3. The recorder (spec 0003) installs and records on the 7040 without dropouts at the mixer's full channel count.
- G4. Two USB (UVC) cameras can be connected at once, and Visualz can use either one as a camera source.
- G5. An operator guide section for the 7040: BIOS settings, Ubuntu install, Visualz and recorder install, and how to verify.
- G6. A recorded hardware qualification run (the template in `pi-setup.md` "Verify after reboot") for the 7040.

## Non-goals
- OBS, streaming and video switching. OBS placement is undecided; the current candidate is a separate HP 800 G2 running headless. It gets its own item.
- DMX (0026).
- Dropping Pi 2/3 support. The Pi stays the low-end baseline and its tests and install path must not regress.
- Debian or other distributions. Ubuntu Server 24.04 LTS is the supported x86 OS, and the installer's existing `24.04+` check stays.
- Hardware video encode (VAAPI/QuickSync) in Visualz's media pipeline. That's a later optimisation.
- Changes to mixer profiles (0002, 0004).

## User-visible behaviour
- After power-on, including when mains power returns after a cut, the stage is on the projector within about 60 s with the last-used settings. The control UI is at `http://<hostname>.local:5211/control`, as on the Pi.
- The System page shows the detected hardware profile, `high`, and the GL renderer string. If it doesn't already, it is added.
- The recorder phone UI works unchanged. Takes go to the storage target chosen in Open question 1.
- With two cameras connected, the camera source picker lists both by name. Switching between them doesn't restart the stage.

## Constraints
- **OS:** Ubuntu Server 24.04 LTS amd64, minimal install with OpenSSH. Packages come from apt only (`universe` enabled), as `install.sh` already does. No pip on the target.
- **Python:** `requires-python >= 3.11` stays. 24.04 ships 3.12. Code must not use features newer than 3.11, because the Pi still runs Bookworm (3.11).
- **Display:** SDL2 `kmsdrm` on i915/Mesa, exactly as on the Pi. No X or Wayland and no display manager. The service owns tty1.
- **Connector mode:** use the connector the projector is on (HDMI-A-1 or DP-n). A forced mode is set in GRUB only when EDID picks the wrong one, as the guide already says.
- **Ownership:** every x86-specific change stays in `deploy/` and `docs/guides/`. Exception: profile detection, which must recognise Intel HD 530 (Mesa) as `high`. Nothing Pi-specific may run on x86, and nothing x86-specific may run on the Pi.
- **Recorder storage:** the recorder installer currently requires a real USB mount and pins its UUID (PR #16). If Open question 1 allows internal storage, the same safety checks (a real mount and UUID pinning) apply to an internal partition.
- **Firmware and BIOS:** "AC power recovery: On", sleep/S3 disabled, and the boot order set to the internal SSD. These are documented in the guide, not scripted.
- **No regressions:** existing deploy tests (`deploy/test_*.py`) and the full `pytest` suite stay green. New installer branches get tests in the same style as `deploy/test_install_paths.py`.

## Acceptance criteria
- [ ] AC1 — On a fresh Ubuntu Server 24.04 LTS install on the 7040, `sudo bash deploy/install.sh` completes, and after a reboot `visualz.service` is active as the non-root `visualz` user on tty1.
- [ ] AC2 — `tools/smoke.py` passes on the 7040, and the reported GL renderer is Mesa Intel (HD 530). It's hardware-accelerated, not llvmpipe.
- [ ] AC3 — The detected profile is `high`. At 1920×1080 output, every visual mode holds at least 55 fps, measured from the stage status endpoint, for 60 s per mode.
- [ ] AC4 — Boot to stage takes 60 s or less from power-on. With "AC power recovery: On", pulling and restoring mains power brings the stage back without anyone touching the machine.
- [ ] AC5 — The recorder installs on the 7040 with `deploy/recorder-install.sh`. A 30-minute take at the mixer's full channel count and native rate finishes with zero dropped frames, and Stop finalises within the recorder's existing timeout.
- [ ] AC6 — Two UVC cameras (OBSBOT Tiny 1080p and Zoom Q2n HD) enumerate at the same time. Each one can be chosen as the Visualz camera source. Switching between them doesn't restart the stage.
- [ ] AC7 — `docs/guides/pi-setup.md`, or a new `docs/guides/x86-setup.md` it links to, covers the 7040: BIOS settings, Ubuntu install options, connector and GRUB mode, recorder storage, and the qualification checklist. It reads as a step-by-step for someone who has never installed Ubuntu Server.
- [ ] AC8 — A filled-in qualification record is committed (OS, CPU, RAM, disk, GL renderer, output mode, fps per mode, boot time, recorder result, cameras, reboot restore).
- [ ] AC9 — `ruff check . && pytest` pass, and no Pi deploy test changes behaviour.

AC2–AC6 and AC8 need the physical machine. Implementers deliver the code and docs. The human, or the lead over SSH, runs the hardware checks, and the plan schedules them as a separate qualification task.

## Open questions
1. **Recorder storage:** keep recording to a USB drive (portable takes, the current design), allow the 7040's internal disk, or support both? Lead recommendation: support both, with internal as the default. A USB 3 drive stays an option for taking recordings home.
2. **Mixer for qualification:** X32 Rack (32 tracks, spec 0004) or XR18 (18 tracks)? Lead recommendation: test with whichever is used at the next show. If that's the X32, AC5 also closes the throughput issue left open in 0003.
3. **Hardware details:** confirm the 7040's CPU (i5 or i7), RAM and disk. If the system disk is a spinning HDD, fit an SSD before qualification. Recommendation: SSD for the OS, 8 GB RAM or more.
4. **Hostname:** keep `videopi` (operators' bookmarks keep working, and the Pi is retired) or a new name such as `videopc`? Lead recommendation: reuse `videopi` once the Pi is retired.
