# Handoff: 0024-t1 — Scene cue contract (codex → lead)

- Date: 2026-12-02 · Type: return · Outcome: done
- Ledger: 0024 · [Spec](../specs/0024-scene-layers.md) · [Plan T1](../plans/0024-scene-layers.md)
- [Dispatch and acknowledgement](2026-12-02-0024-t1-scene-cue-contract--lead-to-codex.md)
- Branch: `orch/0024-t1-scene-cue-contract`
- Worktree: `/home/t3box/.t3/worktrees/visualz/t3-1a226212-8a732e14d31881b4`
- Base: `15fe065` (includes approved dispatch); port 5441, no server left running.
- PR: https://github.com/pepperhorn/visualz/pull/30; final PR body records delivery head.
- Initial implementation head: 7c68034746be79c04d4b0039c91b0de313ef6475

## Goal, scope and ownership

Persist scene backgrounds and owned layers, and publish independent atomic cue snapshots for T2. Own scene/state schema, Store, scene server handlers, backup references, matching state/server/schema tests and T1 handoffs. Renderer, standalone overlay schema, UI, Pi, rollout, merge and child work are out of scope and unchanged.

## Acceptance and verification

Implemented v4 migration, stable scene-local layer IDs, back-to-front order, visibility, template copies, three backgrounds, text and credits timing, absent-versus-empty compatibility, repeated cue generations, live override isolation, independent Blackout, reference validation and backup restoration.

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest -q
git diff --check
git diff --stat main...HEAD
```

Verification output:
```text
All checks passed!
597 passed, 1 warning in 284.61s (0:04:44)
```
No skipped tests. Chromium installed in the development venv; Xvfb supplied the host display. The warning is pygame's existing pkg_resources deprecation. `git diff --check` passed. Only T1-owned paths changed against the dispatch base. This is host verification, not Pi qualification.

## Contract for T2 and T3

`schema_version` is 4. Versions 0–3 migrate once by adding root `live_scene` with `{"generation":0,"background":null,"layers":null}`. Existing scene documents retain absent `background`/`layers`; standalone overlay schema is unchanged. `/api/schemas?scene_builder=1` includes the extended `scene` contract. Default `/api/schemas` omits the two new scene properties because the existing generic editor seeds every published property, including optional ones. Both responses include `live_scene`. New behavior has no UI exposure in T1.

Saved scenes retain all prior fields. Optional `background` is one of `{"type":"generator"}`, `{"type":"image","asset":"assets/logo/image.png"}`, or `{"type":"solid","colour":"#112233"}`. It selects the source before the existing live look is applied. Generator uses `settings.mode`, `settings.modes`, `settings.source_asset` and `settings.picture_set`. Image uses its explicit asset. Solid allows the existing hex/theme colour notation. Omitted background leaves the current live background unchanged; only a live PATCH may set background to null to return to legacy source selection.

`layers` is an array in back-to-front paint order. IDs are stable strings, unique within each scene or live stack. Reordering preserves IDs. Different scenes may use the same ID without sharing content. Visibility is independent. No fixed stack-depth limit is imposed by schema; normal HTTP/frame/body and available resources still apply. Missing saved layers leave current live stack and `active_overlay` unchanged. Explicit `layers: []` clears the live stack and `active_overlay`. Any configured stack recall clears `active_overlay`; standalone controls continue using `active_overlay` and T2 must preserve their existing behavior alongside scene composition. Null live layers mean legacy composition, distinct from an empty scene stack.

Layer types:
- `text`: `id`, `type`, `visible`, `texts`, `variables`, `timing`. Text style and substitutions use existing overlay text/variable shapes; no logo or library ID is embedded. Each text layer may contain up to 50 styled text blocks, as in the legacy shape; layer count has no schema cap.
- `image`: `id`, `type`, `visible`, `image` with the existing logo shape (`asset`, `corner`, `size`, `margin`, `opacity`). Static while visible.
- `credits`: `id`, `type`, `visible`, `text` (one existing styled text object with multiline string), `speed` (positive pixels/second), `playback` (`once` or `loop`), `gap_seconds`. Once disappears after traversal; loop starts again after its gap.

Text `timing` requires independent `enter` and `exit` objects with `preset` and `seconds`, plus `playback` (`stay`, `once`, `loop`), `hold_seconds` and `gap_seconds`. Presets: `none`, `fade`, `slide-left`, `slide-right`, `slide-up`, `slide-down`, `scale`. None cuts regardless of seconds. Entrance direction is the side it arrives from; exit direction is where it leaves toward. Stay remains after entry until hidden. Once runs entry → hold → exit → hidden. Loop adds a hidden post-exit gap before entry. Recall restarts all timelines, including credits; hiding cancels future repeats. Timing evaluation belongs to T2; T1 only stores the complete settings.

### Exact saved scene example

POST `/api/scenes` creates this independent preset; PUT `/api/scenes/act` replaces it; PATCH on that item recursively merges objects, replaces arrays and replaces the complete tagged background object. It is projected to `scenes/act.json` and included under `state.json.scenes.act`.

```json
{
  "id": "act",
  "name": "Act",
  "mode": "plasma",
  "look": {
    "style": "pixel",
    "pixel_size": 3,
    "colour_depth": 16,
    "dither": true,
    "palette": "neon",
    "brightness": 1,
    "contrast": 1,
    "saturation": 1,
    "speed": 1,
    "reactivity": 1,
    "halftone": {
      "dot_size": 6,
      "angle": 15,
      "shape": "dot",
      "style": "duotone",
      "ink": "@primary",
      "paper": "@background",
      "audio_pulse": 0
    }
  },
  "modes": {},
  "background": {
    "type": "solid",
    "colour": "#112233"
  },
  "layers": [
    {
      "id": "title",
      "type": "text",
      "visible": true,
      "texts": [
        {
          "text": "The Band",
          "position": "lower-third",
          "font": "Poppins",
          "size": 48,
          "colour": "@text"
        }
      ],
      "variables": {},
      "timing": {
        "enter": {
          "preset": "slide-left",
          "seconds": 0.4
        },
        "exit": {
          "preset": "fade",
          "seconds": 0.6
        },
        "playback": "loop",
        "hold_seconds": 10,
        "gap_seconds": 5
      }
    }
  ]
}
```

### Exact live cue fields

POST `/api/scenes/act/live` has no body and returns the full state. GET `/api/state` and WS `{type:"state",state:...}` expose the same shape. Below are the exact cue fields after the first recall; the full state also contains all settings, collections, now-playing and schema version.

```json
{
  "active_scene": "act",
  "active_overlay": null,
  "live_scene": {
    "generation": 1,
    "background": {
      "type": "solid",
      "colour": "#112233"
    },
    "layers": [
      {
        "id": "title",
        "type": "text",
        "visible": true,
        "texts": [
          {
            "text": "The Band",
            "position": "lower-third",
            "font": "Poppins",
            "size": 48,
            "colour": "@text"
          }
        ],
        "variables": {},
        "timing": {
          "enter": {
            "preset": "slide-left",
            "seconds": 0.4
          },
          "exit": {
            "preset": "fade",
            "seconds": 0.6
          },
          "playback": "loop",
          "hold_seconds": 10,
          "gap_seconds": 5
        }
      }
    ]
  }
}
```

The same transaction copies the saved mode/look/source/picture-set fields to `settings`, merges the saved mode map into the existing catalog, copies configured background/layers, selects `active_scene`, and increments `live_scene.generation`. Read **one Store snapshot** for settings and live_scene together. Recalling the same scene again yields generation 2 even if every other value is identical. Missing scene or validation failure commits nothing. Blackout is never changed. Subscribers see a complete transaction, never a partial cue; ordinary WS state coalescing can omit intermediate cues during a burst, while the final generation still changes.

Generation is persisted and only recall increments it. HTTP/WS state PATCH cannot write it. T2 should restart on a changed generation (and initialize timelines on first observation after process startup). Generation is an identity, not a wall-clock timestamp; T2 owns its shared monotonic clock and preview elapsed-time evaluation. No hardware timing claim is made here.

### Live overrides and explicit persistence

PATCH `/api/state` (or WS `{type:"patch",patch:...}`) with this body hides the stack and changes live brightness without editing `scenes.act`:

```json
{
  "settings": {
    "look": {
      "brightness": 0.4
    }
  },
  "live_scene": {
    "layers": []
  }
}
```

PATCH recursively merges objects; arrays replace as complete ordered stacks, and null is stored. Scene and live `background` objects always replace as complete tagged values, including same-kind edits. For example, PATCH `{"background":{"type":"generator"}}` on `/api/scenes/act`, or PATCH `{"live_scene":{"background":{"type":"generator"}}}` on `/api/state`, switches from solid/image without retaining `colour`/`asset` or publishing an intermediate source. A partial `{"type":"image"}` is invalid even when the prior background was an image. These rules also apply to saved-scene edits nested in `/api/state` and WebSocket patches; ordinary settings/mode parameter objects retain recursive merge behavior. There is no per-layer PATCH endpoint. Supply the edited array to change visibility/order/content. Live PATCH preserves cue generation; hiding/revealing a layer is a T2 visibility edge, not a whole-scene cue. Editing live settings, layers or background never mutates the saved preset, including after capture.

POST `/api/scenes/act/capture` with no body explicitly updates that existing preset from the current live mode, full mode catalog, look, picture_set, source_asset, background and layers in one transaction. Null live background/layers remove those optional fields from the saved scene. Name, ID and order remain. It does not recall, clear Blackout or change generation. Alternatively PUT/PATCH the scene document directly to save editor content without changing live state. Creating a new scene uses the existing POST scene contract.

POST `/api/scenes/act/layers/from-template` with `{"template_id":"lower-third"}` appends independent copies to the **saved** scene and returns full state; no recall occurs. A template logo creates an image layer followed by a text layer for any texts. Each new layer receives a UUID hex ID, retained in storage thereafter. Copies retain no template reference; deleting/editing the library template is safe. Unknown template IDs fail atomically. Copying an empty template (`logo:null`, `texts:[]`) is a no-op: an absent stack stays absent, an existing stack stays unchanged, and legacy recall still preserves the standalone overlay. Legacy transition mapping on copy: cut→none, fade→fade, slide→slide-left, mtv→scale; duration populates both transitions, show_seconds becomes hold, repeat_minutes becomes post-exit gap in seconds. These are new scene timing semantics, not changes to standalone playback.

## References, persistence and rollback

All background image, layer image and text font_asset paths must reference registered asset paths. Unknown fields (including dangling library-ID properties), duplicate layer IDs, invalid timing, nonfinite values and invalid styles are rejected before commit. Type-sensitive JSON comparisons guard validation and persistence: `true` is distinct from `1`, and `false` from `0`, even in nested layers. Invalid type-only edits fail without publication or disk changes. Valid type-only changes in open mode parameters persist, including document reload/flush adoption. Asset deletion checks saved and live references; deleting a scene does not discard its live copy, so referenced live assets remain protected until explicitly cleared. Library references are resolved only during copy and are never persisted.

Existing durable Store transaction, flush, backup rotation, recovery and document quarantine paths are reused. Backup media enumeration now includes scene and live layer/background/font references. New backup restore preserves a live override independently of its preset. Old state/backup data migrates to dormant null live fields. Version 4 files are rejected by older binaries: rollback requires a full pre-upgrade data backup (state and per-scene documents), not a version-number edit. Keep the original data before rollout; rotated state.json.bak alone cannot roll back new projected scene documents.

## Decisions, open questions and follow-ups

No open scope questions. Generation lives in durable state rather than Runtime so HTTP, WS, restart and backup share one contract. Preset capture is an explicit endpoint rather than implicit autosave. T2 must implement clock/compositing/timing and composite previews; T3 must implement editor/live controls and stale-write protections. Qualify practical layer depth on videopi only during a separately approved rollout.

GBrain read: `projects/visualz-overlays-pr-10`, `projects/visualz-five-mode-catalog-pr-29`, `projects/visualz-backup-backend-pr-15`. For lead promotion: use one immutable state snapshot for background/look/layers, restart on generation, and preserve a full pre-v4 data backup for rollback.

orch-deslop: Reviewed the code diff and return prose, simplified the nested text-reference conditional and kept reference detection limited to typed fields. Final Ruff, full Chromium/Xvfb and diff checks pass after cleanup.


## Review round 1 fixes

[Review](https://github.com/pepperhorn/visualz/pull/30#pullrequestreview-6159341667) requested three fixes at `ffbed3791ef3293bb3f13d3ab125c4ddd0fc93a7`:

1. Python equality treated boolean/integer values as unchanged. Added recursive type-sensitive comparison to validation guards, flush/projection writes, hand-edit conflict/adoption, reload and rejection-resolution comparisons. Tests cover saved/live invalid edits over item/state/WS paths and clean restart, adjacent settings/overlay validation, valid free-parameter type changes and hand-edit quarantine/adoption.
2. Recursive merge retained fields from the previous background kind. Background is now replaced as a unit at scene/live paths, including nested state/WS PATCH, while unrelated object merge behavior stays recursive. Tests cover all ordered kind pairs and one subscriber publication per replacement; incomplete replacements fail atomically.
3. Empty template copy created an explicit clear stack. Empty copies now leave the preset unchanged before any stack is created. API regression verifies legacy recall still preserves the standalone overlay.

T3 stale-cue protection and schema deduplication remain follow-ups; neither is part of this fix round. No Pi, merge, watch or child work.

Fix-round implementation head: `d0aabafb7a574ee1a0392a80e6a28d2af939bbd9`. Final delivery head is recorded in the PR body; later commits update this handoff only.

Fix-round verification:
```text
.venv/bin/ruff check .
All checks passed!
xvfb-run -a .venv/bin/pytest -q
597 passed, 1 warning in 284.61s (0:04:44)
git diff --check
passed
```
No skipped tests. Focused state/server/schema: 256 passed, 1 display-dependent skip outside Xvfb. The full run exercises that test under Xvfb. Only T1-owned files changed.

Fix-round orch-deslop: reviewed code, tests and prose; kept a single type-sensitive comparison for all durable change guards and scoped background replacement to scene/live paths. No casts or extra exception paths were introduced.

## Lead follow-up — deep v3 settings

Addressed review 6159563780 with an iterative type-sensitive JSON comparison. A projected v3 show with 340 nested mode-parameter objects failed on the prior head. It now loads, saves an unrelated Blackout edit, and reopens without recovery or data loss. Ruff, diff checks, and all 258 state/server/schema tests passed under Xvfb. The focused diff needed no additional cleanup. Full Chromium verification is part of the fresh independent review.
