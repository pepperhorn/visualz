# 0024-t3 — Scene Builder and Live recall

- Dispatch · 2026-12-02 · base d3594ef · port 5443
- Branch `orch/0024-t3-scene-builder`
- [Spec](../specs/0024-scene-layers.md) · [Plan](../plans/0024-scene-layers.md) · [Cue contract](2026-12-02-0024-t1-scene-cue-contract--codex-to-lead.md) · [Preview contract](2026-12-02-0024-t2-scene-rendering--codex-to-lead.md)

Own Scene Builder and Live scene controls in web, browser tests, and minimal scene-only server/Store preconditions with matching tests where necessary for stale-write safety. No general queue changes, renderer changes, DMX or Pi. Scenes edits a draft with ordered add/edit/hide/remove/reorder, reusable template copies, generator/fixed image/solid, colour/look, text entry/exit/hold/repeat and scroll timing controls, and composite preview of unsaved edits. Save or Update explicitly. Do not mutate reusable templates. Keep legacy absent stack distinct from explicit empty. Live compact dropdown and same-scene Recall. Show live overrides; preserve independent Blackout and slide controls. Validate connected intent at click and dispatch; stale prior generation writes must not land after another cue, including two clients; use compare-at-commit for guarded writes instead of a GET/PATCH race. Prevent late preview results from replacing newer drafts. No unrelated autosave blocking time-critical controls.

Verify mobile and desktop layout/focus, live/preview behavior and explicit persistence, all layer and timing controls, stale/reconnect/two-client behavior, old shows and backup smoke, Ruff/diff/full Chromium/Xvfb with software GL and orch-deslop. Commit receiver ack and return per AGENTS. Open draft PR and report exact head. No Pi, merge, watch or children.

GBrain context: projects/visualz-scene-cue-pr-30 and projects/visualz-phone-layout-pr-22.

## Receiver ack

I will implement the Scenes draft editor and compact Live recall on the existing atomic snapshot and preview contracts. Own web UI/browser tests and minimal scene-generation preconditions in server/Store with matching tests. Preserve legacy absent stacks, template independence, Blackout and slide controls; guard pending writes and stale preview responses. No renderer, Pi, merge, watch or children. Verify Ruff, diff and full software-GL Chromium/Xvfb; run orch-deslop and return a committed handoff with draft PR and exact head. GBrain read: projects/visualz-scene-cue-pr-30 and projects/visualz-phone-layout-pr-22. No open questions.
