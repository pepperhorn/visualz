# Handoff: 0011 — One-based audio channel numbers (lead → Codex)

- **Date:** 2026-12-02
- **Type:** quick
- **Ledger:** 0011
- **Branch:** orch/0011-one-based-audio-channels
- **Base commit:** a20851b
- **Port:** 5310
- **Status:** closed (PR #13 merged)

## Goal

Show mixer channel numbers starting at 1 in the Audio UI without changing the API or stored channel indexes.

## Scope

- **Files you own:** web/index.html, tests/web/**, and task handoffs.
- **Out:** API, settings schema, audio capture and device channel-count changes.

## Acceptance criteria

- [ ] Stored defaults 0 and 1 appear as 1 and 2; selecting UI channel 32 saves index 31.
- [ ] Adapt displayed limits, labels and help; remove zero-based UI instructions, including the editor hint.
- [ ] Updates and remote rerenders round-trip without an extra offset; test with a 32-channel device.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Run the real Chromium browser regression with Playwright installed.

## Receiver ack

Acknowledged: show one-based audio channel numbers and limits in the UI, convert edits back to stored zero-based indexes, and cover 32-channel saves and remote rerenders in Chromium. Ownership is web/index.html, tests/web/** and task handoffs only. No API/schema/capture changes, Pi access or deployment. No open questions.
