# Handoff: 0003-t4 — Batching failure and small buffers (lead → Codex)

- **Type:** dispatch addendum · **Date:** 2026-12-02 · **Ledger:** 0003
- **Branch:** `orch/0003-t4-recorder-pi-throughput` · [PR #20](https://github.com/pepperhorn/visualz/pull/20)
- **Reviewed head:** `dd7162dcc3d3800e0de41680a98e61adbdb8ffcd`

Fix both [independently reproduced findings](https://github.com/pepperhorn/visualz/pull/20#pullrequestreview-6146610526) while retaining the [original Pi throughput brief](2026-12-02-0003-t4-recorder-pi-throughput--lead-to-codex.md).

- A failing batch allocation must leave no consumed audio accounting or unfinished tasks stranded. The prefetched command must remain owned by the writer loop even if combining audio raises. Inject a single MemoryError on a batch of two or more blocks with prefetched Stop and verify Stop returns or surfaces failure, queue accounting is balanced, and a later take can start if the service is still healthy.
- Do not wait for another block if timed gathering itself leaves too little buffer capacity for a paced read. At 44.1 kHz with a configured 1,500-frame buffer, reproduce the original 24 × 1,024-frame paced input and require zero dropouts, exact PCM, and prompt Stop. Preserve the existing use of frame limits, responsive control handling and the default-buffer throughput gain.
- Retain R1-satisfied checks for guards, mounts, low space, checkpoint/alias recovery, overload, pause boundaries, exact 16/24-bit alignment and the fragmented-input benchmark.

Scope remains recorder code/tests and your return handoff. Rerun Ruff, the actual Bookworm recorder suite, full Xvfb/Chromium and orch-deslop. Push the same PR and report exact head and evidence. No Pi, merge, watch or child work.
