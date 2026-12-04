"""Frame headers belong to the returned JPEG, even across a new publication."""

import time


async def test_image_headers_keep_snapshot_identity(api, monkeypatch):
    client, store = api
    runtime = store.runtime
    runtime.publish_image("stage-mirror", b"old", metadata={
        "seq": 1, "captured_at": time.time() - 60, "captured_monotonic": time.monotonic() - 60,
    })
    original = runtime.image_snapshot

    def replace_after_snapshot(name):
        snapshot = original(name)
        runtime.publish_image(name, b"new", metadata={
            "seq": 2, "captured_at": time.time(), "captured_monotonic": time.monotonic(),
        })
        return snapshot

    monkeypatch.setattr(runtime, "image_snapshot", replace_after_snapshot)
    response = await client.get("/api/stage/image/stage-mirror")
    assert await response.read() == b"old"
    assert response.headers["X-Frame-Seq"] == "1"
    assert 60000 <= float(response.headers["X-Frame-Age-Ms"]) < 62000
    assert response.headers["Cache-Control"] == "no-store"
    monkeypatch.setattr(runtime, "image_snapshot", original)
    response = await client.get("/api/stage/image/stage-mirror")
    assert await response.read() == b"new"
    assert response.headers["X-Frame-Seq"] == "2"
    assert float(response.headers["X-Frame-Age-Ms"]) < 2000


async def test_metadata_free_image_and_missing_image_remain_compatible(api):
    client, store = api
    store.runtime.publish_image("latest", b"camera")
    response = await client.get("/api/stage/image/latest")
    assert await response.read() == b"camera"
    assert "X-Frame-Seq" not in response.headers
    assert response.headers["Cache-Control"] == "no-store"
    response = await client.get("/api/stage/image/missing")
    assert response.status == 404
    assert response.headers["Cache-Control"] == "no-store"
