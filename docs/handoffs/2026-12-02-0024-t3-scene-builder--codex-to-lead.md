# Handoff: 0024-t3 — Scene Builder and Live recall (codex → lead)

- Date: 2026-12-02 · Type: return · Outcome: done
- Ledger: 0024 · [Spec](../specs/0024-scene-layers.md) · [Plan T3](../plans/0024-scene-layers.md)
- [Dispatch and acknowledgement](2026-12-02-0024-t3-scene-builder--lead-to-codex.md)
- [Cue contract](2026-12-02-0024-t1-scene-cue-contract--codex-to-lead.md) · [Renderer/preview contract](2026-12-02-0024-t2-scene-rendering--codex-to-lead.md)
- Branch: `orch/0024-t3-scene-builder`
- Worktree: `/home/t3box/.t3/worktrees/visualz/t3-f2f72284-8b6dcfdb3d5df578`
- Base: `9b07043`, includes renderer merge `d3594ef`; implementation commit `4e48568`.
- Port: 5443; no development server left running.
- PR: https://github.com/pepperhorn/visualz/pull/36; final response and PR body identify delivery head.
- Status: ready for independent exact-head review; no Pi, merge, watch or children.

## Goal and scope

Deliver the Scenes draft editor and Live recall over the existing atomic scene and composite preview contracts. Owned files: `web/index.html`, browser tests, the scene-generation precondition in `visualz/state/__init__.py` and `visualz/server/__init__.py`, matching server tests, and this task's handoffs. No renderer, schema, dependencies, DMX, deployment or ledger changes.

## What changed and acceptance

Scenes opens an inline draft from a saved preset or **New scene from live**. Editing changes only the local draft. Save scene creates a preset; Update scene replaces it. Use current live values copies the running settings/background/layers into the draft, still requiring Save/Update. Closing or replacing an edited draft asks before discarding it. Unrelated broadcasts and reconnects retain the draft; page reload does not retain an unsaved draft. An explicit update replaces the complete preset; it is not a collaborative merge of two editors' drafts.

The builder includes generator/fixed-image/solid/legacy background selection, mode/look/palette/source settings, ordered back-to-front text/image/credits layers, independent visibility, add/remove and moves in both directions. Layers retain IDs when reordered. Template copies become independent local text/image layers and preserve the T1 legacy timing mapping. Text has multiline blocks, styling/variables, separate seven-choice entry and exit selectors and durations, stay/once/loop, hold and post-exit gap. Credits has multiline styled text, speed, once/loop and gap; images expose their positioning/size/margin/opacity. There is no fixed UI layer-count cap. Missing legacy background/layers remain absent until configured; explicit empty layers are distinct and persist as `[]`.

Composite preview POSTs `{scene: <draft>}` to T2 at a chosen elapsed time, including unsaved new scenes. It debounces 350 ms, allows one request in flight, coalesces later edits, retries 503 after 700 ms, and checks draft revision and connection epoch before publishing blobs. It revokes replaced/closed preview object URLs. Relevant theme/now-playing/asset/palette broadcasts invalidate preview. No preview request writes or recalls a scene. T2's neutral-audio/no-camera limits remain.

Live has a compact scene selector and explicit Recall button, including repeated recall of the same scene, with a live-override indicator. Choosing an option alone does not recall it. Scenes also has per-preset Recall. Live changes do not update saved presets. Existing Blackout and overlay/slide actions bypass unrelated autosaves.

## Stale-write contract and decisions

HTTP PATCH `/api/state` and POST `/api/scenes/{id}/live` accept optional `If-Scene-Generation: <nonnegative decimal integer>`. Store compares it to `live_scene.generation` inside the transaction, before mutating the candidate. Mismatch returns the existing 400 JSON error shape with `Scene changed. Review the live controls and try again.` No state, cue generation or preset is changed. Invalid header syntax also returns 400. Omission preserves the old API contract, including old clients and existing WebSocket patch behavior.

The browser guards recall and live mode/look/source writes with the generation it acted on. Queued edits check connection epoch and cue generation before dispatch and after their preparatory read, then send the same generation precondition for commit-time protection. A typed Look field also remembers its initial generation/connection. Cue-owned settings are mode, modes, look, source_asset and picture_set; unrelated settings retain existing behavior. Recall is sent directly rather than waiting for the general autosave tail. This is a scene-specific precondition, not a redesign of the general queue or a saved-document revision protocol.

Explicit Save/Update is independent of scene recall, so a running cue cannot autosave a draft into a preset. A save already dispatched may finish after disconnect; it is not automatically retried. The user must inspect the saved preset if a network response is lost.

## Verification

Commands:

```bash
.venv/bin/ruff check .
git diff --check
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q tests/web/test_scene_builder.py tests/server/test_scene_cues.py
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
git diff --stat main...HEAD
```

Focused verification: **28 passed in 15.98s**. Covers phone/desktop overflow, explicit create/update, all layer types and timing controls, independent template copies, actual composite preview, empty/legacy persistence, repeated recall/override reporting, two-client delayed PATCH rejection, typed-before-cue rejection, preview response coalescing, local draft retention across reconnect, no queued Look dispatch after reconnect, and independent Blackout/slide transport. Server regressions exercise stale recall/PATCH and an intervening cue at the Store transaction boundary. Existing full-suite coverage includes legacy shows, backup round-trips and stage/preview rendering.

Final verification after cleanup on implementation commit `4e48568374b428fa79b679b1fc6156d9b02fc923`:

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
636 passed, 1 warning in 337.47s (0:05:37)
```

No skipped tests. Chromium and Xvfb ran; the warning is pygame's existing pkg_resources deprecation. The earlier in-progress run was interrupted after UI labels changed; an exploratory browser run used old autosave/dialog expectations, which are now updated to explicit Save and the inline builder. Those are not final qualification results.

## orch-deslop

Read the code diff, tests and return prose. Removed unrelated CSS/formatting changes and redundant Live-select click handler setup. Reused the generic field editor for draft controls and the existing Store transaction and T2 renderer instead of introducing parallel schemas, persistence or rendering. Ruff/diff and the full software-GL Chromium suite run after cleanup. No additional behavior was added during cleanup.

## Known gotchas, open questions and follow-ups

GBrain read: `projects/visualz-scene-cue-pr-30` and `projects/visualz-phone-layout-pr-22`. Only the lead writes GBrain. No open scope questions. Hardware stack-depth, Pi performance/offscreen preview support and deployment remain the lead's separately approved qualification work. This return claims host Chromium/Xvfb/software-GL verification only. Version 4 rollback still requires T1's full pre-upgrade data backup.

Lead next action: fresh independent review of the exact PR head. No watcher is registered.
