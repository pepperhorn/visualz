# 0020 · Audio channel dropdowns

- Date: 2026-12-02 · quick brief · ledger 0020
- Branch: `orch/0020-audio-channel-dropdowns` · Port: 5400
- Dispatch after 0019 releases `web/index.html`.

Replace only the Audio Left channel and Right channel numeric controls with native dropdowns. Display one-based USB capture slots and save existing zero-based integers via the current save path. Use the selected device's existing `status.audio.devices[].channels` when it reports a positive valid count; bound options to the schema range. When the count is unknown use the schema range without inventing device capacity or mixer label names. Keep a saved out-of-range channel visible as unavailable, without resetting it or writing on refresh, reconnect or device change. Update hint text so it does not imply mixer physical inputs always match USB routing.

Own `web/index.html`, focused browser tests and 0020 handoffs. Verify real form behavior with a 32-slot device, a smaller device, unknown/absent metadata, reload and remote updates. Selecting 32 saves 31. No backend, hardware, schema, new device discovery or routing changes. Ruff, diff, full Chromium/Xvfb and orch-deslop. Open a draft PR and report exact head. No Pi access, merge, watch or child work.

## Receiver ack

I will replace only the Audio Left/Right controls with USB-slot dropdowns using the selected device count and schema bounds. Stored indexes stay zero-based; unavailable saved slots stay visible without refresh writes. I will verify browser/network persistence and regressions, run the full suite and deslop review, and open a draft PR. No open questions.
