# Handoff: 0044 — Intel VA driver on amd64 (codex → lead)

- **Date:** 2026-12-05
- **Type:** return
- **Ledger:** 0044 (quick lane, S32)
- **Branch:** orch/0044-intel-va-driver
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-94686d58-daad061acfd0a061
- **PR:** https://github.com/pepperhorn/visualz/pull/61 (draft)
- **Implementation commit:** 1295135
- **Base commit:** 3a5b348
- **Status:** closed

## Goal and context
Install the missing Intel VA-API driver on amd64 hosts so capture can use hardware decoding. See the [dispatch handoff](2026-12-04-0044-intel-va-driver--lead-to-codex.md) and [x86 qualification record](../guides/x86-qualification.md).

## Scope and files owned
- In: `install_packages` in `deploy/install.sh`, the VA-API line in `docs/guides/x86-qualification.md`, installer tests under `tests/`, and the two 0044 handoffs.
- Out: capture decoder selection, fallback behavior, live deployment, and hardware qualification.
- Changed: the installer, qualification line, `tests/test_install_packages.py`, receiver ack, and this return handoff.

## Acceptance criteria
- [x] amd64 keeps an installed iHD provider or installs `intel-media-va-driver`; other architectures do not try to.
- [x] `bash -n deploy/install.sh` passes.
- [x] Ruff and pytest pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p .venv/tmp
TMPDIR="$PWD/.venv/tmp" bash -c 'bash -n deploy/install.sh && .venv/bin/ruff check . && .venv/bin/pytest'
```

## Known gotchas
- GBrain consulted: “Visualz x86 setup guide merged (OptiPlex 7040)” (`projects/visualz-x86-setup-guide-pr-33`) and “Visualz preview picker for styled choices” (`projects/visualz-preview-picker-pr-31`). The latter notes that browser tests skip without optional Playwright; this worktree has no Playwright or display.
- The deploy freeze is still active. videopc has not been changed.

## Open questions
None.

## Return
- **Outcome:** done
- **What changed:** `dpkg --print-architecture` gates the extra apt install on amd64. Seven mocked Bash cases cover clean amd64, installed free/non-free/vendor providers, residual package metadata, arm64 and armhf. Base packages are retained in every case.
- **Verification output:**

```text
bash -n deploy/install.sh: exit 0
All checks passed!
1002 passed, 318 skipped in 256.18s (0:04:16)
```
- **Decisions made:** Include `vainfo` on amd64 so the documented qualification command is available after installation. No ADR needed.
- **Deslop:** Reviewed the full diff and authored prose; no cleanup needed. Re-ran syntax, Ruff and the full test suite afterwards.
- **Out-of-scope issues found:** None.
- **Follow-ups:** Lead deploys after the freeze, runs `vainfo --display drm --device /dev/dri/renderD128` as `visualz`, then checks `video.decoder` and capture CPU use on videopc.
- **For GBrain (lead to promote):** Record the hardware result after qualification; repository tests only verify architecture-based package selection.

## Fix round 1
- **Review:** [r1 changes requested](https://github.com/pepperhorn/visualz/pull/61#pullrequestreview-6200290890).
- **Root cause:** The free and non-free Intel driver packages conflict. Requesting the free package could remove an operator's installed full-feature driver.
- **Fix:** On amd64, query package ownership of `*/iHD_drv_video.so` and verify the owning package is installed. Preserve that provider and install only `vainfo`; otherwise install the free driver and `vainfo`. Non-amd64 package behavior is unchanged.
- **Decision:** Detect the file's installed package owner rather than checking only the non-free package name, so vendor iHD packages are preserved too. Ignore residual metadata from removed packages. Unpackaged manual driver files are outside this package-preservation check.
- **Tests:** Clean amd64 requests both packages. Installed free, non-free and vendor providers request only `vainfo`. Removed-provider metadata still requests the free driver. ARM cases retain the base APT calls.
- **Verification:** Bash syntax and Ruff pass; 1002 passed, 318 skipped in 256.18s (0:04:16). Repeated the full verification after orch-deslop; no cleanup needed.
- **Deployment:** Not performed; the deploy freeze and hardware follow-up remain with the lead.
