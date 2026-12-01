"""Control protocol tests run without a display, stage hardware or JS build."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from visualz.schema import SCHEMAS, defaults, validate

ROOT = Path(__file__).resolve().parents[2]
HTML = ROOT / "web/index.html"


def test_client_protocol_and_schema_seeds(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional; needed to exercise the browser protocol module")
    module = tmp_path / "control.mjs"
    module.write_text(HTML.read_text().split('<script type="module">')[1].split("</script>")[0])
    script = tmp_path / "test.mjs"
    script.write_text("""
import assert from 'node:assert/strict';
import {ControlClient,seed,uid,ordered} from './control.mjs';
const sockets=[], events=[], timers=[];
class Socket {
 constructor(url){this.url=url;this.readyState=1;sockets.push(this);}
 send(value){this.sent=JSON.parse(value);}
 close(){this.readyState=3;this.onclose();}
}
let response={ok:true,json:async()=>({ok:true})}, request;
const client=new ControlClient({Socket,location:{protocol:'https:',host:'stage:5214'},
 onState:s=>events.push(['state',s]),onTelemetry:s=>events.push(['telemetry',s]),
 onConnection:s=>events.push(['connection',s]),onError:s=>events.push(['error',s]),
 onResult:s=>events.push(['result',s]),timer:(fn,delay)=>timers.push({fn,delay}),
 fetcher:async(...args)=>{request=args;return response;}});
client.connect();const ws=sockets[0];
assert.equal(ws.url,'wss://stage:5214/ws');
ws.onmessage({data:JSON.stringify({type:'state',state:{mode:'plasma'}})});
assert.deepEqual(events.at(-1),['connection',true]);
const id=client.command('camera','snap',{set_id:'crowd'});
assert.deepEqual(ws.sent,{type:'command',target:'camera',name:'snap',args:{set_id:'crowd'},id});
assert.notEqual(id,uid());
ws.onmessage({data:JSON.stringify({type:'command',accepted:true,id})});
assert(client.pending.has(id));
ws.onmessage({data:JSON.stringify({type:'command_result',id,pending:false,error:'unplugged'})});
assert.deepEqual(events.at(-1),['error','unplugged']);
assert.equal(client.pending.size,0);
client.command('stage','restart');ws.close();
assert(events.some(e=>e[0]==='error'&&e[1].includes('may have run')));
assert.throws(()=>client.command('stage','restart'),/disconnected/);
assert.equal(timers[0].delay,500);timers[0].fn();
assert.equal(sockets.length,2);assert.equal(sockets[1].sent,undefined);
sockets[1].close();assert.equal(timers[1].delay,1000);
await client.patch({settings:{mode:'liquid'}});
assert.equal(request[0],'/api/state');assert.equal(request[1].method,'PATCH');
assert.equal(JSON.parse(request[1].body).settings.mode,'liquid');
response={ok:false,text:async()=>JSON.stringify({error:'Invalid palette'})};
await assert.rejects(client.patch({}),/Invalid palette/);
assert.deepEqual(ordered({b:{id:'b',order:1},a:{id:'a',order:0}}).map(v=>v.id),['a','b']);
const schemas=JSON.parse(process.argv[2]);
console.log(JSON.stringify(Object.fromEntries(Object.entries(schemas).map(([key,s])=>[key,seed(s)]))));
""")
    result = subprocess.run(
        [node, str(script), json.dumps(SCHEMAS)], text=True, capture_output=True, check=True
    )
    values = json.loads(result.stdout)
    # Generated required fields must produce schema-valid drafts (IDs/assets are selected later).
    for name in ("settings", "overlay", "scene", "picture_set"):
        value = values[name]
        if "id" in value:
            value["id"] = "draft"
        if name == "scene":
            value["mode"] = "plasma"
        if name == "overlay":
            value["logo"] = None
        if name == "settings":
            value["mode"] = "plasma"
            value["auto_cycle"]["modes"] = ["plasma"]
            value["source_asset"] = None
        validate(name, value)


async def test_packaged_control_and_off_device_contracts(api):
    client, store = api
    for path in ("/", "/control"):
        response = await client.get(path)
        assert response.status == 200
        html = await response.text()
        assert '<script type="module">' in html
        assert 'name="viewport"' in html
        assert "https://" not in html  # no CDN dependency
    schemas = await (await client.get("/api/schemas")).json()
    assert schemas["overlay"] == SCHEMAS["overlay"]
    async with client.ws_connect("/ws") as first, client.ws_connect("/ws") as second:
        await first.receive_json()
        await second.receive_json()
        response = await client.patch("/api/state", json={"settings": {"mode": "gallery"}})
        assert response.status == 200
        for ws in (first, second):
            while (message := await ws.receive_json())["type"] != "state":
                pass
            assert message["state"]["settings"]["mode"] == "gallery"
        seen = []
        store.runtime.register_command("camera", "snap", lambda set_id: seen.append(set_id))
        await first.send_json(
            dict(
                type="command",
                id="phone-unique-1",
                target="camera",
                name="snap",
                args={"set_id": "crowd"},
            )
        )
        while (message := await first.receive_json())["type"] != "command":
            pass
        assert message["accepted"]
        store.runtime.drain_commands()
        while (message := await first.receive_json())["type"] != "command_result":
            pass
        assert message["error"] is None
        assert seen == ["crowd"]
    # Preview and scene saving work with T1's neutral overlay/stage implementations.
    response = await client.get("/api/overlays/lower-third/preview")
    assert response.status == 200
    assert response.content_type == "image/png"
    settings = defaults()["settings"]
    scene = dict(
        id="saved",
        name="Saved",
        **{key: settings[key] for key in ("mode", "look", "modes", "picture_set", "source_asset")},
    )
    assert (await client.post("/api/scenes", json=scene)).status == 201
    assert (await client.post("/api/scenes/saved/live")).status == 200
    assert store.get()["settings"]["mode"] == "plasma"
