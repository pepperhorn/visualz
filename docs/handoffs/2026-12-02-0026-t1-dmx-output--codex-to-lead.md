# Handoff: 0026-t1 — DMX output layer and device setup (codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0026 · **Spec:** [0026](../specs/0026-dmx-lighting.md) · **Plan:** [T1](../plans/0026-dmx-lighting.md)
- **Branch:** orch/0026-t1-dmx-output
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-e72e05f9-494d376e8b171631
- **PR:** https://github.com/pepperhorn/visualz/pull/34
- **Base commit:** ef9d403
- **Port:** 5461 (no server started)
- **Status:** closed

## Goal
Send one universe through Pro or Open DMX independently of the renderer, recover from device loss, and install stable device access.

## Context you need
- [Dispatch and acknowledgement](2026-12-02-0026-t1-dmx-output--lead-to-codex.md)
- [Native stack ADR](../decisions/0002-native-renderer.md)
- The lead confirmed DMXking hardware during implementation, referring to spec decision 1 at commit 7fb5eac. Pro is the default.
- GBrain page used: `projects/visualz-stage-engine-pr-12` (native stage stack; physical Pi qualification is separate).

## Scope
- In: plan T1 output transport, fake-serial tests and device installer.
- Out: profiles, engine, safety policy, schema, server, web and hardware qualification.
- Files owned and changed: `visualz/dmx/__init__.py`, `visualz/dmx/output.py`, `tests/dmx/test_output.py`, `deploy/udev/99-visualz-dmx.rules`, `deploy/install.sh`, `deploy/test_install_dmx.py`, and the two 0026-t1 handoffs.

## Acceptance criteria
- [x] Pro label-6 output and Open DMX break/start code/512 slots tested byte for byte.
- [x] Automatic Pro probe, Open fallback and manual overrides tested.
- [x] Dedicated 35 fps sender continues while caller stalls; the first successful DMX send and orderly shutdown are zero.
- [x] Missing device, unplug/replug, short writes and unplug during detection recover in tests.
- [x] FTDI 0403:6001 udev symlink and dialout access installed; python3-serial added to apt packages.
- [x] Ruff and application/deployment tests pass without DMX hardware.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
.venv/bin/pytest deploy
git diff --stat main...HEAD
git diff --check
```

## Known gotchas / decisions made
- `DMXOutput(port='/dev/visualz-dmx', protocol='pro', fps=35)` starts its worker in the constructor. `protocol='auto'` probes Pro parameters (label 3) for 300 ms before Open fallback; `protocol='open'` forces raw output.
- `set_frame(bytes)` requires 512 slots without a start code. `status()` returns connected, port, protocol, measured fps, frame/error counts and last_error. `close()` joins the worker and attempts a final zero frame.
- The sender retains the latest submitted buffer across reconnect. T3 must continue updating safety state even when disconnected, particularly fog release and timeout. The transport deliberately has no fixture policy.
- Serial read/write timeouts and Open DMX queue-drain waits are bounded. Scheduling skips missed deadlines instead of sending catch-up bursts.
- The FTDI rule assumes one 0403:6001 dongle. Its comment tells operators to qualify by serial number if another matching adapter is attached.
- pyserial is loaded only when opening a real device. Pip developers need `pip install pyserial`; pyproject.toml is outside this task's ownership. Production apt installation includes it.
- ENTTEC packet reference: https://cdn.enttec.com/pdf/assets/70304/70304_DMX_USB_PRO_API.pdf . Serial API: https://pyserial.readthedocs.io/en/latest/pyserial_api.html .

## Open questions
None for T1. Real DMX timing, load/CPU measurements, exact dongle identity and crash/hold behaviour remain T6 hardware checks.

## Receiver ack
Lead to acknowledge through the ledger.

## Return
- **Outcome:** done (off-device T1 acceptance)
- **Verification output:**
```text
All checks passed!
449 passed, 177 skipped in 28.81s
127 passed in 3.92s
```
- **Cleanup:** ran orch-deslop; removed a redundant stored fps field, wrapped the interface documentation and formatted the new Python files. Re-ran verification afterward.
- **Out-of-scope issues found:** pyserial is not declared in the pip project dependency list; apt is covered here.
- **Follow-ups:** lead may assign the pip dependency declaration; T3 consumes the interface above; T6 checks real hardware.
- **For GBrain (lead to promote):** DMXking is the confirmed interface; Pro is the default, with an explicit auto mode for Pro detection/Open fallback. No deployment performed.

## Review fixes (review 6160820535 at 056591f)
- Open DMX now clears RTS before sending. The fake port starts with RTS asserted and rejects Open writes until RTS is cleared, covering forced Open and automatic fallback.
- A worker-local startup flag keeps the first successful send at zero, even if set_frame runs before serial opening finishes. Gated-factory tests cover Pro, Open and auto, and check that the pending frame follows at the next tick.
- Pro detection now scans for the expected label-3/five-byte reply instead of waiting for lengths from unrelated headers. Tests cover truncated unrelated and expected headers, repeated start bytes, split replies, read pauses and the existing timeout budget.
- No files outside the assigned scope changed. No hardware attached or deployment performed.
- Re-ran orch-deslop on the branch and review diff. The probe now has fewer parsing branches; no further cleanup was needed. Reviewed the return text and PR reply for plain wording.
- Verification after cleanup: ruff clean; 445 application tests passed, 177 skipped; all 127 deployment tests passed. The 24 DMX tests include all three regression cases. Diff whitespace check passed.

## Review fixes (review 6160899195 at e439d4f)
- Linux pySerial can raise termios.error during input-buffer reset; on Python 3.11 that exception is outside OSError. The worker now handles it through the existing serial-error path for connection setup, probing and sending, including backoff, error status and reopening.
- Added four fake-port regression cases: two successive termios failures during opening, reset_input_buffer, probe write or probe read, followed by a working Pro port. Each case checks both retry delays, two recorded errors, cleanup of failed ports and successful zero-first output after recovery. The DMX suite now has 28 tests.
- No new retry mechanism or broad exception handler was added. The existing event-based wait prevents busy-looping and still allows close to interrupt backoff.
- Ran orch-deslop again: reviewed the code diff, return text and PR reply; no further cleanup was needed. Re-ran verification afterward: ruff clean; 449 application tests passed, 177 skipped in 28.81s; all 127 deployment tests passed in 3.92s. Diff whitespace check passed. No hardware check or deployment performed.
