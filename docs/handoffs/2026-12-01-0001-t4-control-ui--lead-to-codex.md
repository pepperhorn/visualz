# Handoff: 0001-t4 — control-ui (lead → codex)

- **Date:** 2026-12-01
- **Type:** dispatch
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [0001](../plans/0001-audio-reactive-visuals.md) (T4)
- **Branch:** orch/0001-t4-control-ui · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** 67b08f9
- **Port:** 5214
- **Status:** closed (PR #9 merged; integration tracked in ledger)

## Goal

Build the actual phone-friendly Visualz control UI against the existing HTTP/WebSocket contracts. Verify against T1 test doubles while substantive stage workers are still under development.

## Scope

- **In:** Plan T4, its task-specific acceptance criteria, and the dispatch acknowledgement and return documents.
- **Out:** Other plan tasks, mixer control, recording and live Pi deployment.
- **Files you own:** web/**, tests/web/**
- **Do not touch:** Shared schemas or server contracts. Report missing seams in the return handoff.

## Acceptance criteria

- [ ] Meet the acceptance criteria and verification in plan T4, excluding hardware checks that require the physical Pi. Report any unverified criteria explicitly.
- [ ] Open a draft PR with test results and a committed return handoff.

## Verify with

Follow the plan task and run `.venv/bin/ruff check . && .venv/bin/pytest`.

## Known gotchas / decisions already made

T1 is merged. Read the [T1 return](2026-11-14-0001-t1-scaffold--codex-to-lead.md) for worker stubs, status fields and commands. The show Pi has no HDMI attached and intermittently reports undervoltage. Do not access it. Off-device work is unblocked, but the hardware smoke gate remains for T2 and deployment. No relevant project page found in GBrain search.

## Open questions

None. Report any needed changes outside your file ownership.

## Receiver ack

I will replace the placeholder with a phone-friendly, offline static control UI using the existing schemas, REST endpoints and reconnecting WebSocket. Scope is web/** and tests/web/** plus this acknowledgement and my return handoff. I will verify off-device with worker doubles, report hardware limitations, and push a draft PR to orch/0001-t4-control-ui. No open questions. GBrain search found no matching project page.
