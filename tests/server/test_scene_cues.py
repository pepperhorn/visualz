"""Wire cue contract and scene media protection through existing API paths."""

from copy import deepcopy
from io import BytesIO

import pytest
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


async def patch_scene_path(client, path, patch):
    if path == "item":
        return await client.patch("/api/scenes/act", json=patch)
    owner = {"scenes": {"act": patch}} if path.endswith("saved") else {"live_scene": patch}
    if path.startswith("ws"):
        async with client.ws_connect("/ws") as ws:
            await ws.receive_json(timeout=2)  # Initial state precedes this edit.
            await ws.send_json({"type": "patch", "patch": owner})
            while True:
                message = await ws.receive_json(timeout=2)
                if message["type"] == "error":
                    return message
                if message["type"] == "state":
                    config = message["state"]["scenes"]["act"] if path.endswith("saved") else message["state"]["live_scene"]
                    if all(json.dumps(config.get(k), sort_keys=True) == json.dumps(v, sort_keys=True)
                           for k, v in patch.items()):
                        return message
    return await client.patch("/api/state", json=owner)



@pytest.mark.parametrize("path", ["item", "state-saved", "state-live", "ws-saved", "ws-live"])
@pytest.mark.parametrize("invalid", ["visibility", "duration"])
async def test_type_coercion_edits_are_rejected_and_restart_cleanly(api, path, invalid):
    client, store = api
    store.debounce = 3600
    await client.post("/api/scenes", json=scene())
    await client.post("/api/scenes/act/layers/from-template", json={"template_id": "lower-third"})
    layers = store.get()["scenes"]["act"]["layers"]
    layers[0]["timing"]["hold_seconds"] = 1
    store.patch({"scenes": {"act": {"layers": layers}}})
    store.recall_scene("act")
    store.flush()
    expected = store.get()
    if invalid == "visibility":
        layers[0]["visible"] = 1  # Python equality used to skip validation.
    else:
        layers[0]["timing"]["hold_seconds"] = True
    result = await patch_scene_path(client, path, {"layers": layers})
    if path.startswith("ws"):
        assert result["type"] == "error"
    else:
        assert result.status == 400
    assert store.get() == expected
    store.flush()
    reopened = Store(store.data_dir)
    try:
        assert reopened.get() == expected
        assert not reopened.runtime.status()["stage"]["state_recovered"]
        assert not list(store.data_dir.glob("*.corrupt-*"))
        assert not list((store.data_dir / "scenes").glob("*.invalid*.json"))
    finally:
        reopened.close()


@pytest.mark.parametrize("path", ["item", "state-saved", "state-live", "ws-saved", "ws-live"])
async def test_background_patch_replaces_each_tagged_kind_atomically(api, path):
    client, store = api
    store.patch({"assets": {"image": dict(id="image", path="assets/image/file.png", original=None,
                                          kind="image", name="Image", warnings=[])},
                 "scenes": {"act": scene(background={"type": "solid", "colour": "#112233"})}})
    store.recall_scene("act")
    backgrounds = [{"type": "generator"}, {"type": "image", "asset": "assets/image/file.png"},
                   {"type": "solid", "colour": "#334455"}]
    published = []
    store.subscribe(published.append)
    # Every ordered pair of background kinds, including same-kind replacement.
    for original in backgrounds:
        for replacement in backgrounds:
            await patch_scene_path(client, path, {"background": original})
            published.clear()
            result = await patch_scene_path(client, path, {"background": replacement})
            assert result["type"] == "state" if path.startswith("ws") else result.status == 200
            assert len(published) == 1
            config = published[0]["scenes"]["act"] if path.endswith("saved") or path == "item" else published[0]["live_scene"]
            assert config["background"] == replacement
    before = deepcopy(store.get())
    result = await patch_scene_path(client, path, {"background": {"type": "image"}})
    assert result["type"] == "error" if path.startswith("ws") else result.status == 400
    assert store.get() == before


async def test_empty_template_copy_retains_legacy_recall(api):
    client, store = api
    store.patch({"scenes": {"act": scene()}, "active_overlay": "title-card"})
    expected = store.get()["scenes"]["act"]
    response = await client.post("/api/scenes/act/layers/from-template", json={"template_id": "logo-bug"})
    assert response.status == 200
    assert store.get()["scenes"]["act"] == expected
    assert "layers" not in store.get()["scenes"]["act"]
    response = await client.post("/api/scenes/act/live")
    assert response.status == 200
    assert store.get()["active_overlay"] == "title-card"
    assert store.get()["live_scene"]["layers"] is None


async def test_guarded_live_patch_compares_generation_at_commit(api):
    client, store = api
    await client.post("/api/scenes", json=scene(layers=[]))
    headers = {"If-Scene-Generation": "0"}
    assert (await client.patch("/api/state", headers=headers,
                              json={"settings": {"look": {"brightness": 0.4}}})).status == 200
    await client.post("/api/scenes/act/live")
    before = store.get()
    assert (await client.post("/api/scenes/act/live", headers=headers)).status == 400
    assert store.get() == before
    response = await client.patch("/api/state", headers=headers,
                                  json={"settings": {"mode": "liquid"}, "live_scene": {"layers": []}})
    assert response.status == 400
    assert "Scene changed" in (await response.json())["error"]
    assert store.get() == before
    # Blackout and old clients retain the existing unguarded contract.
    assert (await client.patch("/api/state", json={"settings": {"blackout": {"enabled": True}}})).status == 200
    assert (await client.patch("/api/state", headers={"If-Scene-Generation": "bad"}, json={})).status == 400
    assert (await client.patch("/api/state", headers={"If-Scene-Generation": "1"},
                              json={"settings": {"mode": "liquid"}})).status == 200
    assert store.get()["scenes"]["act"]["mode"] == "plasma"


def test_scene_guard_is_inside_store_transaction(tmp_path):
    store = Store(tmp_path)
    try:
        store.patch({"scenes": {"act": scene(layers=[])}})
        transaction = store.transaction

        def intervening_cue(change):
            store.transaction = transaction
            store.recall_scene("act")
            return transaction(change)

        store.transaction = intervening_cue
        with pytest.raises(ValueError, match="Scene changed"):
            store.patch({"settings": {"mode": "liquid"}}, scene_generation=0)
        assert store.get()["live_scene"]["generation"] == 1
        assert store.get()["settings"]["mode"] == "plasma"
    finally:
        store.close()


async def test_scene_revision_guard_and_legacy_put(api):
    client, store = api
    original = scene()
    created = await client.post("/api/scenes", json=original)
    token = created.headers["Scene-Revision"]
    read = await client.get("/api/scenes/act")
    assert read.headers["Scene-Revision"] == token
    assert await read.json() == original
    changed = {**original, "name": "Other operator", "layers": []}
    saved = await client.put("/api/scenes/act", json=changed, headers={"If-Scene-Revision": token})
    assert saved.status == 200
    assert saved.headers["Scene-Revision"] != token
    assert await saved.json() == changed
    before = store.get()
    stale = await client.put("/api/scenes/act", json={**original, "name": "Stale"},
                             headers={"If-Scene-Revision": token})
    assert stale.status == 409
    assert "draft was kept" in (await stale.json())["error"]
    assert store.get() == before
    # Existing clients still replace without a condition; body shapes are unchanged.
    assert (await client.put("/api/scenes/act", json=original)).status == 200
    assert store.get()["scenes"]["act"] == original
    await client.delete("/api/scenes/act")
    assert (await client.put("/api/scenes/act", json=original,
                             headers={"If-Scene-Revision": token})).status == 409
    assert "act" not in store.get()["scenes"]
    assert (await client.put("/api/scenes/act", json=original)).status == 404


async def test_scene_revision_compares_inside_transaction(api):
    client, store = api
    original = scene()
    created = await client.post("/api/scenes", json=original)
    token = created.headers["Scene-Revision"]
    transaction = store.transaction
    intervening = {**original, "name": "Committed between request and transaction", "layers": []}

    def concurrent_change(change):
        store.transaction = transaction
        store.replace_scene("act", intervening)
        return transaction(change)

    store.transaction = concurrent_change
    response = await client.put("/api/scenes/act", json={**original, "name": "Loses race"},
                                headers={"If-Scene-Revision": token})
    assert response.status == 409
    assert store.get()["scenes"]["act"] == intervening
    assert store.get()["live_scene"]["generation"] == 0


async def test_recall_revision_rejects_changed_replaced_and_deleted_selection(api):
    client, store = api
    original = scene()
    created = await client.post("/api/scenes", json=original)
    token = created.headers["Scene-Revision"]
    headers = {"If-Scene-Revision": token, "If-Scene-Generation": "0"}
    replacement = {**original, "name": "Replacement", "mode": "liquid"}
    await client.delete("/api/scenes/act")
    assert (await client.post("/api/scenes/act/live", headers=headers)).status == 409
    await client.post("/api/scenes", json=replacement)
    before = store.get()
    response = await client.post("/api/scenes/act/live", headers=headers)
    assert response.status == 409
    assert "Choose it again" in (await response.json())["error"]
    assert store.get() == before
    new_token = (await client.get("/api/scenes/act")).headers["Scene-Revision"]
    assert new_token != token
    assert (await client.post("/api/scenes/act/live", headers={**headers, "If-Scene-Revision": new_token})).status == 200
    # Omission is still a valid legacy recall; no body change or new mandatory field.
    assert (await client.post("/api/scenes/act/live")).status == 200
    assert store.get()["live_scene"]["generation"] == 2


async def test_recall_revision_compares_at_atomic_boundary(api):
    client, store = api
    original = scene()
    created = await client.post("/api/scenes", json=original)
    token = created.headers["Scene-Revision"]
    transaction = store.transaction
    replacement = {**original, "mode": "liquid"}

    def replace_before_commit(change):
        store.transaction = transaction
        transaction(lambda state: state["scenes"].pop("act"))
        transaction(lambda state: state["scenes"].update(act=replacement))
        return transaction(change)

    store.transaction = replace_before_commit
    response = await client.post("/api/scenes/act/live", headers={"If-Scene-Revision": token})
    assert response.status == 409
    assert store.get()["scenes"]["act"] == replacement
    assert store.get()["active_scene"] is None
    assert store.get()["live_scene"]["generation"] == 0
    assert store.get()["settings"]["mode"] == original["mode"]
