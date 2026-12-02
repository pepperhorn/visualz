"""Display names leave asset identity and retained originals intact."""

from io import BytesIO
import json
from zipfile import ZipFile

from aiohttp import FormData
from PIL import Image
import pytest

from visualz.media import reconvert
from visualz.state import Store


async def upload(client):
    image = BytesIO()
    Image.new("RGB", (32, 24), "red").save(image, "PNG")
    form = FormData()
    form.add_field("file", image.getvalue(), filename="original.png", content_type="image/png")
    response = await client.post("/api/assets?kind=image", data=form)
    assert response.status == 201
    return await response.json()


async def test_rename_identity_reconvert_reload_and_backup(api, tmp_path):
    client, store = api
    asset = await upload(client)
    key = asset["id"]
    store.patch({"settings": {"source_asset": asset["path"]}})
    response = await client.patch(f"/api/assets/{key}", json={"display_name": "Stage <red> 🎸"})
    assert response.status == 200
    renamed = await response.json()
    assert renamed == {**asset, "display_name": "Stage <red> 🎸"}
    assert store.get()["settings"]["source_asset"] == asset["path"]
    result = reconvert(store.data_dir, renamed)
    assert result["name"] == "original.png"
    assert result["display_name"] == renamed["display_name"]
    assert (store.data_dir / asset["path"]).is_file()
    store.flush()
    reloaded = Store(store.data_dir)
    try:
        assert reloaded.get()["assets"][key] == renamed
    finally:
        reloaded.close()

    response = await client.get("/control/backup.zip")
    assert response.status == 200
    restored_dir = tmp_path / "restored"
    restored_dir.mkdir()
    with ZipFile(BytesIO(await response.read())) as archive:
        archive.extractall(restored_dir)
        assert json.loads(archive.read("state.json"))["assets"][key] == renamed
    restored = Store(restored_dir)
    try:
        assert restored.get()["assets"][key] == renamed
        assert (restored_dir / asset["original"]).read_bytes() == (
            store.data_dir / asset["original"]
        ).read_bytes()
    finally:
        restored.close()


@pytest.mark.parametrize("name", ["", "   ", "x" * 121, None, 42])
async def test_invalid_name_is_atomic(api, name):
    client, store = api
    asset = await upload(client)
    before = store.get()
    response = await client.patch(f"/api/assets/{asset['id']}", json={"display_name": name})
    assert response.status == 400
    assert store.get() == before
