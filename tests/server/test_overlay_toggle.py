"""Conditional tile clear and unconditional operator clear share the existing route."""

import json

import pytest


async def test_expected_overlay_compares_inside_transaction(api, monkeypatch):
    client, store = api
    store.patch({"active_overlay": "title-card"})
    transaction = store.transaction

    def changed_before_commit(change):
        transaction(lambda state: state.update(active_overlay="lower-third"))
        return transaction(change)

    monkeypatch.setattr(store, "transaction", changed_before_commit)
    response = await client.post("/api/overlays/clear", json={"expected_overlay": "title-card"})
    assert response.status == 200
    assert (await response.json())["active_overlay"] == "lower-third"
    assert store.get()["active_overlay"] == "lower-third"
    monkeypatch.setattr(store, "transaction", transaction)
    response = await client.post("/api/overlays/clear", json={"expected_overlay": "lower-third"})
    assert response.status == 200
    assert (await response.json())["active_overlay"] is None
    store.patch({"active_overlay": "title-card"})
    response = await client.post("/api/overlays/clear")
    assert response.status == 200
    assert (await response.json())["active_overlay"] is None
    response = await client.post("/api/overlays/clear", json={"expected_overlay": "deleted-id"})
    assert response.status == 200
    assert (await response.json())["active_overlay"] is None


@pytest.mark.parametrize(
    "body",
    [None, [], "title-card", {"other": "title-card"}]
    + [{"expected_overlay": value} for value in (None, 3, [], "", "../title-card", "x" * 101)],
)
async def test_invalid_clear_body_does_not_change_stage(api, body):
    client, store = api
    store.patch({"active_overlay": "title-card"})
    response = await client.post(
        "/api/overlays/clear",
        data=json.dumps(body),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 400
    assert store.get()["active_overlay"] == "title-card"
