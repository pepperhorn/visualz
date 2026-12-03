# Handoff: 0036 — Friendly Audio input picker (lead → codex)

- Date: 2026-12-03 · Type: quick · Ledger: 0036 · Status: open
- Branch: orch/0036-audio-input-picker · Base: 6f3fcc610c5ea2026436de6c29130a793d5763bc · Port: 5560

## Goal

Replace the phone's flat, repetitive ALSA list on the Audio tab with a short list of recognizable physical inputs and an Advanced choices disclosure or group.

## Files you own

Audio device presentation in web/index.html and targeted tests/web coverage, plus 0036 handoffs. No ALSA probing, backend/API, routing, deployment, Camera or Recorder changes.

## Acceptance criteria

- The standard list shows distinct physical capture endpoints with human labels and known counts, e.g. Behringer X-USB · 32 channels, OBSBOT Tiny mic · 1 channel, and Built-in audio with distinct endpoint labels if more than one. Use reported friendly names when available and sensible fallback for unknown IDs. Do not infer a mixer model from XUSB alone.
- Tuck duplicated ALSA aliases behind Advanced but keep all IDs selectable there, including named shared/custom PCMs. Current advanced or unavailable choices remain identifiable and unchanged across refresh. Do not silently map a chosen or saved alias to a hardware ID. No writes on refresh, switch between basic and Advanced, or reconnect. Selecting another input writes only the original device ID.
- Channel selectors stay one-based and use the exact chosen device metadata as before. Keep mobile tap/keyboard usability, current selection, and existing defaults.

## Verify with

Ruff, diff check, and real Chromium tests for a videopc-like device list, a selected advanced alias, refresh/no writes, and device-only saves. Run existing audio-channel browser tests and orch-deslop. No deployment.

## Receiver ack

Implement the Audio device presentation in web/index.html and targeted Chromium coverage. Show distinct endpoints with friendly labels, expose all original ALSA IDs through Advanced, preserve saved aliases and unavailable IDs, and retain exact device channel metadata. No backend, Camera, Recorder or deployment changes. Verify, run orch-deslop, commit a return handoff, push this branch and open a draft PR. No open questions.

GBrain background: projects/visualz-audio-dropdowns-pr-26 and projects/visualz-preview-picker-pr-31 (browser dependency caveat).
