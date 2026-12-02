"""Wire cue contract and scene media protection through existing API paths."""

from io import BytesIO
import json
from threading import Event
from zipfile import ZipFile

from visualz.schema import defaults
from visualz.server.backup import build_archive, media_names
from visualz.state import Store


def scene(**extra):
    return dict(id="act", name="Act", mode="plasma", modes={},
                look=defaults()["settings"]["look"], **extra)


async def test_copy_cue_patch_capture_and_legacy_render_selection(api):
    client, store = api
    response = await client.post("/api/scenes", json=scene(background={"type": "generator"}))
    assert response.status == 201
    response = await client.post("/api/scenes/act/layers/from-template", json={"template_id": "lower-third"})
    assert response.status == 200
    saved = store.get()["scenes"]["act"]
    async with client.ws_connect("/ws") as ws:
        # Telemetry and state are separate messages; inspect cue state publications.
        for generation in (1, 2):
            response = await client.post("/api/scenes/act/live")
            assert response.status == 200
            result = await response.json()
            assert result["live_scene"]["generation"] == generation
            while True:
                message = await ws.receive_json(timeout=2)
                if message["type"] == "state" and message["state"]["live_scene"]["generation"] == generation:
                    break
            assert message["state"] == result
    response = await client.patch("/api/state", json={"live_scene": {"layers": []}, "settings": {"look": {"brightness": 0.4}}})
    assert response.status == 200
    assert store.get()["scenes"]["act"] == saved
    response = await client.patch("/api/state", json={"live_scene": {"generation": 99}})
    assert response.status == 400
    response = await client.post("/api/scenes/act/capture")
    assert response.status == 200
    assert store.get()["scenes"]["act"]["layers"] == []
    assert store.get()["scenes"]["act"]["look"]["brightness"] == 0.4
    # Standalone overlay selection is still the render-facing legacy field.
    response = await client.post("/api/overlays/title-card/live")
    assert response.status == 200
    assert store.get()["active_overlay"] == "title-card"


async def test_asset_deletion_respects_saved_and_live_references(api):
    client, store = api
    asset = dict(id="logo", path="assets/logo/image.png", original=None,
                 kind="image", name="Logo", warnings=[])
    store.patch({"assets": {"logo": asset}})
    response = await client.post("/api/scenes", json=scene(background={"type": "image", "asset": asset["path"]}))
    assert response.status == 201
    assert (await client.delete("/api/assets/logo")).status == 400
    await client.post("/api/scenes/act/live")
    await client.delete("/api/scenes/act")
    assert (await client.delete("/api/assets/logo")).status == 400
    await client.patch("/api/state", json={"live_scene": {"background": None}})
    assert (await client.delete("/api/assets/logo")).status == 200


async def test_scene_edit_validation_and_copy_errors_are_atomic(api):
    client, store = api
    await client.post("/api/scenes", json=scene())
    before = store.get()
    for body in ({"template_id": "missing"}, {}, {"template_id": "lower-third", "extra": True}):
        assert (await client.post("/api/scenes/act/layers/from-template", json=body)).status == 400
        assert store.get() == before
    assert (await client.patch("/api/scenes/act", json={"background": {"type": "image", "asset": "assets/missing/x.png"}})).status == 400
    assert store.get() == before


def test_new_show_backup_restores_independent_cue(tmp_path):
    store = Store(tmp_path / "source")
    try:
        path = store.data_dir / "assets/logo/image.png"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"image")
        asset = dict(id="logo", path="assets/logo/image.png", original=None,
                     kind="image", name="Logo", warnings=[])
        store.patch({"assets": {"logo": asset}, "scenes": {"act": scene(
            background={"type": "image", "asset": asset["path"]}, layers=[]
        )}})
        store.copy_scene_template("act", "lower-third")
        store.recall_scene("act")
        store.patch({"live_scene": {"layers": []}})
        expected = store.get()
        assert asset["path"] in media_names(expected)
        with build_archive(store.data_dir, expected, "2026-12-02", Event()) as file:
            content = file.read()
    finally:
        store.close()
    restored = tmp_path / "restored"
    with ZipFile(BytesIO(content)) as archive:
        archive.extractall(restored)
    assert json.loads((restored / "state.json").read_text()) == expected
    store = Store(restored)
    try:
        assert store.get() == expected
        assert store.get()["live_scene"]["layers"] == []
        assert len(store.get()["scenes"]["act"]["layers"]) == 1
        assert not store.runtime.status()["stage"]["state_recovered"]
    finally:
        store.close()


async def test_builder_contract_is_opt_in_for_existing_schema_editor(api):
    client, _ = api
    legacy = await (await client.get("/api/schemas")).json()
    builder = await (await client.get("/api/schemas?scene_builder=1")).json()
    assert "layers" not in legacy["scene"]["properties"]
    assert "background" not in legacy["scene"]["properties"]
    assert {"background", "layers"} <= builder["scene"]["properties"].keys()
    assert legacy["overlay"] == builder["overlay"]
