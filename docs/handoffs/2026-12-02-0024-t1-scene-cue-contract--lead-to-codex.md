# 0024-t1 — Scene cue contract

- Type: dispatch · date 2026-12-02 · base: d253717
- Branch: `orch/0024-t1-scene-cue-contract` · port 5441
- [Approved spec](../specs/0024-scene-layers.md) · [Plan](../plans/0024-scene-layers.md)

## Goal and ownership

Implement T1 model and atomic cue contract only. Own `visualz/schema/`, `visualz/state/`, scene-specific code in `visualz/server/__init__.py` and backup reference handling, corresponding state/server/schema tests, and task handoffs. No renderer, overlay schema changes for standalone templates, UI, Pi or rollout. Reuse existing serialization and transaction paths. Document exact examples for saved scene, live snapshot and cue generation, including live PATCH behavior and explicit save/update.

## Acceptance and verification

Use T1 acceptance in the plan. Preserve legacy recall, render-facing active overlay behavior, Blackout, existing scene settings and store rollback/recovery. Cover repeated recall, copied layer independence, empty vs absent stacks, asset deletion/reference behavior, validation and old/new backup restore. Keep the new contract dormant in existing UI. Note any rollback limits. Run Ruff, focused and full Chromium/Xvfb, diff and orch-deslop. Open a draft PR and return exact head. No merge, watch, child work or Pi.

Known context: GBrain `projects/visualz-overlays-pr-10` and `projects/visualz-overlay-integration-pr-11`. Existing stage and preview paths diverged before integration, so define a shared, deterministic cue snapshot for T2. Broad ordered queues previously harmed live cue responsiveness; don't serialize unrelated controls.

## Receiver ack
Acknowledged: implement versioned scene-owned backgrounds/layers and an atomic live cue snapshot with repeatable generation resets. Preserve legacy recall, standalone overlays and Blackout; cover storage, API, validation and backup compatibility. No renderer/UI changes, Pi, merge, watch or child work. GBrain read: projects/visualz-overlays-pr-10, projects/visualz-five-mode-catalog-pr-29 and projects/visualz-backup-backend-pr-15.
