# Handoff: 0003-t2 — Shared capture and recorder installation (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T2)
- **Branch:** `orch/0003-t2-recorder-install` · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** `b5c3522` (plus this brief)
- **Port:** 5232 for development
- **Status:** closed

## Goal

Prepare the Pi test setup for shared ALSA capture and the independent recorder service. Verification is off-device in this task.

## Context you need

Videopi's current Visualz install is working. Direct X32 X-USB negotiated 32 channels at 44.1 kHz S32_LE. Test both that profile and an XR18 configuration with selectable actual sample rate. The existing thumb drive is FAT32. Keep the installer separate from the working Visualz installer and use the CLI contract in the plan. Compare the systemd patterns in `deploy/visualz.service` and ALSA implementation in `visualz/audio/device.py`, without modifying either.

## Scope

- **In:** reversible shared capture using both processes' full-width PCM, non-root recorder systemd unit, separate installer, tests, and human hardware-test/rollback guide. Use an explicitly mounted USB destination. No formatting, data deletion, global mount edits or write fallback.
- **Out:** changes to main Visualz unit/installer, actual production install, Pi access, and recorder application logic.
- **Files you own:** `deploy/alsa/**`, `deploy/visualz-recorder.service`, `deploy/recorder-install.sh`, `deploy/test_recorder_install.py`, `docs/guides/recording.md` and this task's handoffs.

## Acceptance criteria

- [ ] Preflight catches unavailable drive/invalid audio settings before changes; never touch existing takes or silently write to SD.
- [ ] Document how to enable shared capture and revert to the existing direct ALSA device. Test config/shell behaviour and systemd syntax locally. Document 16-bit small-channel smoke and full count follow-up with X32 first, then XR18.
- [ ] Run as an unprivileged service with read/write access limited to the specified USB recording destination, audio access and configured web port.

## Verify with

```bash
shellcheck deploy/recorder-install.sh
.venv/bin/ruff check .
.venv/bin/pytest -q deploy
```

## Known gotchas

GBrain read: “Visualz stage engine merged”, “Visualz Pi installer merged”. Keep USB mount/profile choices explicit and preserve the Pi's working audio route. No access to the live Pi for this task.

## Open questions

None for off-device work. Return any incompatibilities with T1's agreed CLI.

---
## Receiver ack

I will add a separate installer, full-width dsnoop configuration and non-root recorder unit, with USB-only preflight and a manual rollback guide. I will test off-device, keep the existing installer/unit untouched, and use the plan's CLI flags. No open questions.

Review round 1 ack: I will reject stacked and sandbox-masked destinations, verify visible device identity, pin the app UUID, package the T3 page using fixtures only, and clarify rollback/base-installer interaction. Criteria read from commit 32b888c36629491f8632f99aefb84b09ebbad31b.
