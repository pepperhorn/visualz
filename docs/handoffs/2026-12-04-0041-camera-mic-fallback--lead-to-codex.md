# Handoff: 0041 — Camera mic falls back to video-only when the mic is taken (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0041 (follow-up to 0039, #56; human decision)
- **Branch:** orch/0041-camera-mic-fallback · **Worktree:** created by T3
- **Base commit:** current main (includes #56, a30dfa7)
- **Port (if running a server):** 5610
- **Status:** open

## Goal
**Human decision (2026-12-04):** "If the mic is taken it can go to stage audio; otherwise it can go on the video."

On videopc, the stage's audio-reactive input (`settings.audio.device`, the Audio input picker, served by the audio Analyser) is set to `hw:CARD=Tiny,DEV=0`. ALSA allows one reader. So live capture with the camera mic (`plughw:CARD=Tiny,DEV=0`, the 0039 default) fails with "cannot open audio device … (Device or resource busy)" and exit 251, and loops on restart. The 0039 stderr tail made this visible in the journal.

Live capture must keep working whether or not the mic is free:
- **Mic free:** record the camera's mic track as now.
- **Mic busy, or it fails to open:** run capture video-only rather than failing or looping. Report it in status, for example `video.microphone: {state: "unavailable", reason: "<stderr line>"}`, with `"active"` when the track is recorded.
- **Recovery:** when the mic may have become free (tomorrow the stage audio moves to the X18 input), capture should pick it up again without a service restart.
  - Never restart the ffmpeg stream while a recording is in progress, or while a pre-roll is needed for a pending start.
  - A reasonable rule: retry the mic at most every 30–60 s, and only while idle and not recording, or at the next natural capture restart.
  - Your design; record it under "Decisions made".
- **Preferred check:** a cheap pre-check, such as trying to open the ALSA device briefly, or detecting the specific "Device or resource busy" exit and restarting without `-f alsa`, over guessing from the stage audio settings. Keep it independent of the audio Analyser; don't couple the two modules.

## Files you own
- `visualz/capture/__init__.py`
- new tests under `tests/capture/`, plus existing `tests/capture/*` only where status shape or restart behaviour must change (explain each)
- your own 0041 handoff files
- **Added in fix round 1 (lead, 2026-12-04):** `visualz/camera/service.py`, and tests for it under `tests/capture/` or `tests/camera/`. Keep the change small and additive: only what's needed to stop a mic retry while a linked or manual start is queued or pending. Keep the T3 inbox and state-machine design (one ordered inbox, no I/O under locks), and list the change under "Decisions made".

## Acceptance criteria
- [ ] **Busy mic:** with a fake ffmpeg that fails with the busy-device error when `-f alsa` is present, capture comes online video-only within one restart. The status shows the mic as unavailable with its reason, and there's no restart loop.
- [ ] **Recovery:** once the fake mic becomes free, capture picks it up again only while idle, never during a recording or a pending pre-rolled start.
- [ ] **Mic free from the start:** behaviour is unchanged.
- [ ] **Lock rules:** no I/O under `Service._lock`. The T1/T7 lock rules and the 0039 stderr and poll behaviour still hold.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota. After merge, the lead removes `--camera-microphone ""` from videopc's `zz-live-camera.conf` and checks both states on the hardware.

---
## Receiver ack

I will keep capture online without audio when ffmpeg reports a microphone-open failure, expose the microphone state and reason, and retry while idle without interrupting a recording or reserved pre-roll. I will preserve stderr draining and nonblocking owner polling. Scope is the capture module, capture tests, and these 0041 handoffs. No open questions.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
