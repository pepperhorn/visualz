# 0021 · Image thumbnails and editable names

- Dispatch · date 2026-12-02 · ledger 0021
- Branch `orch/0021-asset-thumbnails-and-names` · base `0eb42e1` · port 5410
- [Spec](../specs/0021-asset-thumbnails-and-names.md) · [plan](../plans/0021-asset-thumbnails-and-names.md)
- GBrain context: `projects/visualz-phone-layout-pr-22`

Own the Assets image rows and image picker label resolution in web/index.html, narrowly scoped asset metadata and save path where needed, 0021 tests and handoffs. Keep the original filename, immutable references, reconversion and backup compatibility. Use local same-origin processed image URLs and an accessible missing-thumbnail fallback. Implement a durable display name, with validation and focused regression tests for original file identity, new/old assets, concurrent/reload behavior and backup compatibility. Avoid broad server/form refactors or moving other Live/Look controls. Verify with Ruff, diff, full Chromium/Xvfb, real mobile widths and orch-deslop. Push draft PR and report exact head. No Pi, merge, watch or child work.

## Receiver ack
I will add image thumbnails and durable display names, preserving original names, paths, IDs, references and reconversion. I own the scoped UI, additive metadata/save path and regression tests. I will verify browser behavior, state and backup compatibility, run Ruff/full tests and orch-deslop, then open a draft PR at an exact head. No open questions.
