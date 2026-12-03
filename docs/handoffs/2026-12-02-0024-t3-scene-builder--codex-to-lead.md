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

Deliver the Scenes draft editor and Live recall over the existing atomic scene and composite preview contracts. Owned files: `web/index.html`, browser tests, the scene-generation and saved-scene preconditions in `visualz/state/__init__.py` and `visualz/server/__init__.py`, matching server tests, and this task's handoffs. No renderer, schema, dependencies, DMX, deployment or ledger changes.

## What changed and acceptance

Scenes opens an inline draft from a saved preset or **New scene from live**. Editing changes only the local draft. Save scene creates a preset; Update scene replaces it. Use current live values copies the running settings/background/layers into the draft, still requiring Save/Update. Closing or replacing an edited draft asks before discarding it. Unrelated broadcasts and reconnects retain the draft; page reload does not retain an unsaved draft. An explicit update replaces the complete preset only if it still matches the base token fetched when opening/reloading the draft. Conflicts preserve local edits and offer a confirmed reload; this is not a collaborative merge.

The builder includes generator/fixed-image/solid/legacy background selection, mode/look/palette/source settings, ordered back-to-front text/image/credits layers, independent visibility, add/remove and moves in both directions. Layers retain IDs when reordered. Template copies become independent local text/image layers and preserve the T1 legacy timing mapping. Text has multiline blocks, styling/variables, separate seven-choice entry and exit selectors and durations, stay/once/loop, hold and post-exit gap. Credits has multiline styled text, speed, once/loop and gap; images expose their positioning/size/margin/opacity. There is no fixed UI layer-count cap. Missing legacy background/layers remain absent until configured; explicit empty layers are distinct and persist as `[]`.

Composite preview POSTs `{scene: <draft>}` to T2 at a chosen elapsed time, including unsaved new scenes. It debounces 350 ms, allows one request in flight, coalesces later edits, retries 503 after 700 ms, and checks draft revision and connection epoch before publishing blobs. It revokes replaced/closed preview object URLs. Relevant theme/now-playing/asset/palette broadcasts invalidate preview. No preview request writes or recalls a scene. T2's neutral-audio/no-camera limits remain.

Live has a compact scene selector and explicit Recall button, including repeated recall of the same scene, with a live-override indicator. Choosing an option alone does not recall it. An explicit pending choice survives remote recalls; the separate On air label follows the authoritative active scene. Scenes also has per-preset Recall. Live changes do not update saved presets. Existing Blackout and overlay/slide actions bypass unrelated autosaves.

## Stale-write contract and decisions

HTTP PATCH `/api/state` and POST `/api/scenes/{id}/live` accept optional `If-Scene-Generation: <nonnegative decimal integer>`. Store compares it to `live_scene.generation` inside the transaction, before mutating the candidate. Mismatch returns the existing 400 JSON error shape with `Scene changed. Review the live controls and try again.` No state, cue generation or preset is changed. Invalid header syntax also returns 400. Omission preserves the old API contract, including old clients and existing WebSocket patch behavior.

The browser guards recall and live mode/look/source writes with the generation it acted on. Queued edits check connection epoch and cue generation before dispatch and after their preparatory read, then send the same generation precondition for commit-time protection. A typed Look field also remembers its initial generation/connection. Cue-owned settings are mode, modes, look, source_asset and picture_set; unrelated settings retain existing behavior. Recall is sent directly rather than waiting for the general autosave tail. This cue precondition remains separate from the saved-scene content condition below; the general queue is unchanged.

Saved-scene responses from POST `/api/scenes` and GET/PUT/PATCH `/api/scenes/{id}` add `Scene-Revision: <opaque content token>`, without changing the JSON body. The browser fetches the scene and token together when opening/reloading a saved scene. PUT `/api/scenes/{id}` accepts optional `If-Scene-Revision: <token>`. `Store.replace_scene` hashes and compares the current saved scene inside the transaction before replacing it. A changed or deleted scene returns 409 JSON with `Saved scene changed. Your draft was kept. Reload the saved scene before updating.` and commits nothing. The token is a SHA-256 of sorted JSON including all scene fields; clients treat it as opaque. Identical content yields the same token, including after a restart; this is a content condition rather than an incrementing persisted revision. No migration or schema change is needed. PUT without the header retains the legacy replacement contract. Other legacy write paths remain unfenced.

On 409, the browser preserves the entire draft and original token and shows a persistent conflict message and **Reload saved scene**. Reload fetches the current document/token, then confirms before discarding unsaved edits; cancel retains the draft. New edits to that reloaded base can be updated normally. Reload responses are checked against the local draft revision and connection epoch before they can replace a draft.

Only the current WebSocket publishes live state. Recall HTTP responses are acknowledgements, and Save uses only its returned scene/token for its draft baseline; it does not fetch/publish a full HTTP state snapshot. Late recall/save responses cannot replace newer live state. Closed/replaced sockets are cleared/ignored, including delayed messages after reconnect. Existing protected-scope refresh reads retain their abort/invalidation checks and do not publish a full state snapshot.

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


## Review round 1

[Review 6161047816](https://github.com/pepperhorn/visualz/pull/36#pullrequestreview-6161047816) requested changes at `878008522e98326f889c32aa56e6ae656752b44a`. All three findings are addressed:

1. Pending target is retained independently of remote active-scene broadcasts, with a distinct On air label. The two-client test selects Intended while Current is live, recalls Remote on the other client, and verifies the first client's next Recall still sends Intended.
2. Recall and Save never publish HTTP live snapshots. Socket identity checks reject messages from a closed/replaced socket. Tests hold a real successful recall response across a newer two-client cue, repeat across reconnect and inject an obsolete socket frame, then verify mode/on-air status and a subsequent guarded recall. Save/read tests hold an HTTP state snapshot generated during a real save across another client's recall, with and without reconnect. Save completion does not wait for that state read, and late delivery cannot roll live state back.
3. The opt-in scene content token is checked at commit, preserving unfenced clients. Two clients open the same legacy preset; the first adds/saves a text layer, the second's name-only stale Update returns 409 without removing that layer. Its local name remains editable. Canceling Reload preserves edits; accepting Reload gets the saved layer/base token and a subsequent rename succeeds. Blackout remains enabled during the conflict. Server tests cover successful conditional PUT/new token, stale rejection, deletion, unchanged legacy bodies/PUT, and an intervening saved-scene change after request parsing but before the Store transaction.

Focused scene Chromium/API/protocol verification: `38 passed in 25.30s`. Production fixes are in `4656b29c8ea7c488c290189c0580a373f5cb9ba8`; the deterministic dialog test synchronization is in `721ede72e2c57c4ade84c92ed2cd73106b8dd033`. The intermediate full run passed 643 tests but exposed overlapping reload-dialog handlers in the new test. That test now awaits each actual dialog, its decision and the pending click's completion. Final full verification after orch-deslop on `721ede72e2c57c4ade84c92ed2cd73106b8dd033` (2026-12-03 UTC):

```text
.venv/bin/ruff check .
All checks passed!
git diff --check
passed
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a .venv/bin/pytest -q
644 passed, 1 warning in 358.48s (0:05:58)
```

No skipped tests; real Chromium and software-GL stage/preview coverage ran. Only the existing pygame/pkg_resources deprecation warning. Delivery head includes this updated return; code/tests are unchanged after the verified commit. No general queue, renderer, schema, dependency, Pi, merge, watch or child work.

R1 orch-deslop reviewed the fix diff, tests, wire contract and PR prose. Removed the obsolete HTTP state publication paths rather than adding a second live-state ordering scheme. Kept the preset condition scene-only and reused the Store transaction; no general revision store or merge engine. Removed formatter changes outside the edited script. Ruff, diff and full software-GL Chromium/Xvfb run on the cleaned diff.
