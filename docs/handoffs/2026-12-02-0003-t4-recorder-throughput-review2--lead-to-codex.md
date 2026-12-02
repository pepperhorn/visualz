# Handoff: 0003-t4 — Preserve queue ownership during batching (lead → Codex)

- **Date:** 2026-12-02 · **Type:** dispatch addendum
- **Branch:** `orch/0003-t4-recorder-pi-throughput` · [PR #20](https://github.com/pepperhorn/visualz/pull/20)
- **Reviewed head:** `565634d63c9eac43decf4707907130b906552e95`

Fix both [R2 reproductions](https://github.com/pepperhorn/visualz/pull/20#pullrequestreview-6146750593) in addition to the [original brief](2026-12-02-0003-t4-recorder-pi-throughput--lead-to-codex.md).

- The write loop owns each dequeued item immediately. Do not give a gathering helper hidden ownership of consumed frames or a prefetched transport command that must later be returned by allocation. Keep deferred-item and audio accounting available to failure cleanup, including failures during append and at batch completion. Reproduce a gather-time fault after multiple dequeues and queued Stop as well as failed NumPy assembly. Verify Stop returns and no queue charges/tasks are stranded.
- With 1,500-frame capacity, pace alternating 512/1,024-frame reads at 44.1 kHz, require zero loss and sample-exact output. Prefer draining already queued data without timed waiting when source headroom is insufficient, or gate on the actual maximum next read rather than the preceding block. Preserve the uniform-period case and default-buffer reduction in space checks.
- Preserve all take, mount/UUID, space, checkpoint, stop ordering and physical qualification boundaries from R1.

Own recorder code/tests and your return handoff. Run Ruff, real Bookworm recorder verification, full Xvfb/Chromium, and orch-deslop. Push same PR and report exact head. No Pi, merge, watch or child work.
