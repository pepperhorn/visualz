# Handoff: 0001-t6 — overlay integration (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T6](../plans/0001-audio-reactive-visuals.md#t6--overlay-integration)
- **Dispatch:** [lead → codex](2026-12-01-0001-t6-overlay-integration--lead-to-codex.md)
- **Branch:** orch/0001-t6-overlay-integration
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-3987251f-75ea694c95bbfe12
- **Base commit:** 5c7b6d5 (contains dispatch; follows b4d4748)
- **PR:** https://github.com/pepperhorn/visualz/pull/11 (draft)
- **Port:** 5216 in stage regression; HTTP tests use ephemeral ports
- **Status:** closed (PR #11 merged)

## Goal

Connect the merged renderer to stage runtime and HTTP preview context, and deliver the overlay assets in wheel installs.

## Scope

- **In / files owned:** `visualz/__main__.py`, `visualz/server/__init__.py`, `pyproject.toml`, new `tests/overlay/test_integration.py`, T6 dispatch acknowledgement and this return handoff.
- **Out:** public contracts, renderer implementation, T2, other docs and ledger, Pi access and deployment. No merge or watching.

## Acceptance criteria

- [x] Stage constructs Overlay with Store runtime. A one-frame main-loop regression uses real SDL/ES 2 drawing and verifies the boot texture contains runtime hostname/IP control URLs. Host address discovery and server start are stubbed.
- [x] Real HTTP preview endpoint uses a single current state read for template, variables and theme, plus Store data directory. Regression uploads a logo and VT323 font over HTTP, saves a template with theme references, checks rendered pixels, changes variables/theme and checks the refreshed preview. It also compares uploaded-font output against Poppins fallback and retains unknown-template 404.
- [x] Wheel includes all 27 bundled TTFs, 17 family OFL notices plus LICENSES.md, and three example JSON templates. Archive entries match source bytes; all extracted fonts load through Pillow and all examples parse.
- [x] No public-contract change; only owned files changed.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
.venv/bin/pip wheel --no-deps --wheel-dir /tmp/visualz-t6-wheel .
```

Wheel inspection command (executed with `.venv/bin/python`):

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from PIL import ImageFont

wheel = Path('/tmp/visualz-t6-wheel/visualz-0.1.0-py3-none-any.whl')
fonts = list(Path('visualz/fonts').glob('*/*.ttf'))
notices = list(Path('visualz/fonts').glob('*/OFL.txt')) + [Path('visualz/fonts/LICENSES.md')]
examples = list(Path('visualz/overlay/examples').glob('*.json'))
with ZipFile(wheel) as archive, TemporaryDirectory() as unpacked:
    for path in fonts + notices + examples:
        assert archive.read(path.as_posix()) == path.read_bytes(), path
    archive.extractall(unpacked)
    for path in fonts:
        assert ImageFont.truetype(str(Path(unpacked) / path), 24).getname()
    for path in examples:
        assert json.loads((Path(unpacked) / path).read_text())['id']
print(f'Wheel verified: {len(fonts)} loadable fonts, {len(notices)} notices, '
      f'{len(examples)} valid example templates; all bytes match source.')
```

## Decisions made

- Preview reads Store once to keep template, now-playing and theme consistent while rendering in a worker thread. Route, PNG size and public signatures remain unchanged.
- Package-data patterns include the actual font family subdirectories; no new dependency or external font fetch.
- Wheel inspection is a build-time manual check rather than a network-dependent build inside pytest.
- No ADR proposed.

## Known gotchas / GBrain

Read `projects/visualz-overlays-pr-10` and `projects/visualz-web-controls-pr-9`: both identify these integration seams as outstanding. No GBrain writes.

Playwright is absent in this new worktree, so 13 optional browser tests skip. Both new integration tests and all GL coverage run under Xvfb. Hardware readability, timing and Pi acceptance remain with the lead's existing hardware gate.

## Open questions

None.

## Return

- **Outcome:** done; ready for independent review.
- **Commits:** acknowledgement ed21a81; implementation and return handoff 477c101; final docs commit records the PR URL.
- **Deslop:** reviewed branch code and prose, removed a redundant font comment, moved a local import to module scope and replaced deprecated Pillow test calls. No behavior changes during cleanup. Required checks rerun afterward.
- **Follow-ups:** independent review, then lead handles merge policy and existing Pi qualification.
- **For GBrain:** stage runtime, HTTP preview context and wheel assets are now integrated; hardware gates remain open.

Post-deslop verification output:

```text
All checks passed!
213 passed, 13 skipped, 1 warning in 16.75s
Successfully built visualz
Wheel verified: 27 loadable fonts, 18 notices, 3 valid example templates; all bytes match source.
```

The warning is pygame's upstream pkg_resources deprecation. Wheel SHA256: `dabe99e99c6e0c06f498874fe2860d91c5179baf01b47204e15109ef4fea956c`.
