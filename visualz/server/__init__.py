"""REST /api and /ws. WS receives {type:patch, patch:{...}} and emits full state.

State messages: {type:state,state:{...}}. Telemetry is a separate volatile message
{type:telemetry,audio:{...},stage:{...}} at 10 Hz; it is never persisted.
Collections are /api/{scenes,overlays,picture_sets}; POST creates, PUT replaces,
PATCH merges, DELETE removes. POST /api/overlays/{id}/live takes a slide live;
/api/overlays/{next,prev,clear,order} manages the slide list. Scene /{id}/live
recalls it. POST /api/assets?kind=image|logo|clip|font accepts a multipart file.
Overlay /{id}/export returns a ZIP; POST /api/overlays/import imports ZIP bytes.
Worker API: POST /api/stage/command {target,name,args}; GET /api/stage/status;
GET /api/stage/image/<name>. WS {type:command,target,name,args} uses the same
queue. See visualz.state.runtime for the initial command/status contract.
"""

import asyncio
import json
import logging
import math
import ssl
import time
from copy import deepcopy
import sysconfig
import threading
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from queue import Empty, Full, Queue
from zipfile import BadZipFile, ZipFile
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from visualz.server.backup import download_handler
from visualz import overlay
from visualz.media import MAX_UPLOAD, ingest
from visualz.media.archive import (
    checked_path,
    references as asset_refs,
    import_archive,
    loop_manifest,
)
from visualz.schema import SCHEMAS, validate, scene_asset_paths
from visualz.schema.profiles import media_options, archive_limit, resolve_profile, stage_size
from visualz.state import COLLECTIONS, merge, scene_revision, SceneConflict
from visualz.state.runtime import CommandQueueFull

DEFAULT_PORT = 3502
MAX_COMMAND_BODY = 64 * 1024


@web.middleware
async def errors(request, handler):
    if request.method == "POST" and request.path == "/api/stage/command":
        # Share the bounded request/cache with both the handler and error replies.
        request = request.clone(client_max_size=MAX_COMMAND_BODY)
    try:
        return await handler(request)
    except CommandQueueFull as exc:
        try:
            body = await request.json()
        except (ValueError, TypeError):
            body = {}
        return web.json_response(
            {"error": str(exc), "id": body.get("id") if isinstance(body, dict) else None},
            status=503,
            headers={"Retry-After": "1"},
        )
    except FileNotFoundError as exc:
        raise web.HTTPNotFound(text="Asset file not found") from exc
    except SceneConflict as exc:
        return web.json_response({"error": str(exc)}, status=409)
    except (ValueError, KeyError, TypeError, BadZipFile) as exc:
        return web.json_response({"error": str(exc)}, status=400)


def create_app(store, telemetry=None, web_dir=None, *, camera_control=None,
               recorder_url="http://127.0.0.1:5212"):
    """Build app; optional telemetry() returns JSON-safe audio/stage status."""
    if camera_control is not None and urlsplit(recorder_url).hostname not in {
        "127.0.0.1", "localhost", "::1"
    }:
        raise ValueError("The take link requires a loopback recorder URL (shared monotonic clock)")
    app = web.Application(client_max_size=MAX_UPLOAD, middlewares=[errors])
    clients = set()
    scene_preview_busy = False
    telemetry = telemetry or store.runtime.status
    root = store.data_dir

    async def send(ws, message):
        try:
            await asyncio.wait_for(
                ws.send_json(
                    store.runtime.coerce(message, "send"),
                    dumps=lambda value: json.dumps(value, allow_nan=False),
                ),
                0.5,
            )
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            clients.discard(ws)
            asyncio.create_task(ws.close())
        except Exception:
            logging.exception("Failed to send client message; keeping stream alive")

    async def broadcast(message):
        await asyncio.gather(*(send(ws, message) for ws in tuple(clients)))

    async def lifecycle(app):
        loop = asyncio.get_running_loop()
        event = asyncio.Event()
        pending = [None]

        def changed(state):
            pending[0] = state
            loop.call_soon_threadsafe(event.set)

        unsubscribe = store.subscribe(changed)

        async def states():
            while True:
                await event.wait()
                event.clear()
                try:
                    await broadcast({"type": "state", "state": pending[0]})
                except Exception:
                    logging.exception("State broadcast failed; continuing")

        async def meters():
            while True:
                await asyncio.sleep(0.1)
                try:
                    await broadcast(
                        {"type": "telemetry", **store.runtime.coerce(telemetry(), "telemetry")}
                    )
                except Exception:
                    logging.exception("Telemetry tick failed; continuing")

        async def supervise(name, factory):
            while True:
                child = asyncio.create_task(factory())
                try:
                    await child
                    logging.error("%s task exited; restarting", name)
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        child.cancel()
                        await asyncio.gather(child, return_exceptions=True)
                        raise
                    logging.warning("%s task cancelled unexpectedly; restarting", name)
                except Exception:
                    logging.exception("%s task failed; restarting", name)
                await asyncio.sleep(0.01)

        async def recorder_link():
            async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=2)) as session:
                while True:
                    try:
                        async with session.ws_connect(recorder_url.rstrip("/") + "/ws",
                                                      heartbeat=2) as socket:
                            store.runtime.publish_status("video", {"link_error": None})
                            async for message in socket:
                                if message.type == WSMsgType.TEXT:
                                    camera_control.recorder_status(message.json())
                                elif message.type == WSMsgType.ERROR:
                                    raise ConnectionError("Recorder WebSocket failed")
                            raise ConnectionError("Recorder disconnected")
                    except (OSError, ValueError, asyncio.TimeoutError) as exc:
                        store.runtime.publish_status("video", {"link_error": str(exc)})
                        await asyncio.sleep(0.5)

        tasks = [
            asyncio.create_task(supervise("states", states)),
            asyncio.create_task(supervise("telemetry", meters)),
        ]
        if camera_control is not None:
            tasks.append(asyncio.create_task(supervise("recorder link", recorder_link)))
        yield
        unsubscribe()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(ws.close() for ws in tuple(clients)))

    app.cleanup_ctx.append(lifecycle)

    def scene_generation(request):
        generation = request.headers.get("If-Scene-Generation")
        if generation is not None:
            if not generation.isdecimal():
                raise ValueError("Invalid scene generation")
            generation = int(generation)
        return generation

    async def state(request):
        if request.method == "PATCH":
            store.patch(await request.json(), scene_generation=scene_generation(request))
        return web.json_response(store.get())

    async def section(request):
        name = request.match_info["section"]
        if name not in ("settings", "now_playing"):
            raise web.HTTPNotFound()
        if request.method == "PATCH":
            store.patch({name: await request.json()})
        return web.json_response(store.get()[name])

    def scene_response(scene, *, status=200):
        return web.json_response(scene, status=status, headers={"Scene-Revision": scene_revision(scene)})

    async def collection(request):
        name = request.match_info["collection"]
        if name not in COLLECTIONS:
            raise web.HTTPNotFound()
        if request.method == "POST":
            value = validate(COLLECTIONS[name], await request.json())

            def change(state):
                if value["id"] in state[name]:
                    raise ValueError("ID already exists")
                state[name][value["id"]] = value

            store.transaction(change)
            if name == "scenes":
                return scene_response(value, status=201)
            return web.json_response(value, status=201)
        return web.json_response(list(store.get()[name].values()))

    async def item(request):
        name, key = request.match_info["collection"], request.match_info["id"]
        fenced_scene = name == "scenes" and request.method == "PUT" and "If-Scene-Revision" in request.headers
        if name not in COLLECTIONS or (key not in store.get()[name] and not fenced_scene):
            raise web.HTTPNotFound()
        body = await request.json() if request.method in ("PUT", "PATCH") else None

        if name == "scenes" and request.method == "PUT":
            return scene_response(store.replace_scene(
                key, body, expected_revision=request.headers.get("If-Scene-Revision")
            ))

        def change(state):
            if request.method == "DELETE":
                if name == "assets":
                    path = state[name][key]["path"]
                    refs = asset_refs({k: v for k, v in state.items()
                                       if k not in ("assets", "scenes", "live_scene")})
                    for scene in state["scenes"].values():
                        refs.update(scene_asset_paths(scene))
                        if scene.get("source_asset"):
                            refs.add(scene["source_asset"])
                    refs.update(scene_asset_paths(state["live_scene"]))
                    if path in refs:
                        raise ValueError("Asset is in use; remove its references before deleting")
                if name == "picture_sets":
                    if state["settings"]["picture_set"] == key:
                        state["settings"]["picture_set"] = None
                    for scene in state["scenes"].values():
                        if scene.get("picture_set") == key:
                            scene["picture_set"] = None
                del state[name][key]
                for field in ("active_overlay", "active_scene"):
                    if (
                        state[field] == key
                        and name == {"active_overlay": "overlays", "active_scene": "scenes"}[field]
                    ):
                        state[field] = None
            elif request.method == "PUT":
                state[name][key] = body
            elif request.method == "PATCH":
                merge(state[name][key], body, (name, key))

        if request.method != "GET":
            store.transaction(change)
            if request.method == "DELETE" and name == "assets":
                await asyncio.to_thread(shutil.rmtree, root / "assets" / key, True)
        value = store.get()[name].get(key)
        if name == "scenes" and request.method != "DELETE":
            return scene_response(value)
        return web.json_response(value)

    async def live(request):
        name, key = request.match_info["collection"], request.match_info["id"]
        fenced_scene = name == "scenes" and "If-Scene-Revision" in request.headers
        if name not in ("scenes", "overlays") or (key not in store.get()[name] and not fenced_scene):
            raise web.HTTPNotFound()

        if name == "scenes":
            return web.json_response(store.recall_scene(
                key, scene_generation=scene_generation(request),
                expected_revision=request.headers.get("If-Scene-Revision"),
            ))
        return web.json_response(store.patch({"active_overlay": key}))

    async def copy_scene_template(request):
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {"template_id"}:
            raise ValueError("Expected template_id")
        return web.json_response(store.copy_scene_template(request.match_info["id"], body["template_id"]))

    async def capture_scene(request):
        return web.json_response(store.capture_scene(request.match_info["id"]))

    async def slides(request):
        action = request.match_info["action"]
        body = (
            await request.json()
            if action == "order" or (action == "clear" and request.can_read_body)
            else {}
        )
        expected = None
        if action == "clear":
            from jsonschema import Draft202012Validator

            if not isinstance(body, dict) or set(body) - {"expected_overlay"}:
                raise ValueError("Clear expects an object with optional expected_overlay")
            if "expected_overlay" in body:
                expected = body["expected_overlay"]
                if not Draft202012Validator(SCHEMAS["overlay"]["properties"]["id"]).is_valid(
                    expected
                ):
                    raise ValueError("expected_overlay must be a valid overlay ID")

        def change(state):
            ordered = sorted(state["overlays"], key=lambda k: (state["overlays"][k]["order"], k))
            if action == "order":
                if (
                    not isinstance(body, list)
                    or len(body) != len(ordered)
                    or set(body) != set(ordered)
                ):
                    raise ValueError("Order must contain every overlay ID exactly once")
                for n, key in enumerate(body):
                    state["overlays"][key]["order"] = n
            elif action == "clear":
                if expected is None or state["active_overlay"] == expected:
                    state["active_overlay"] = None
            elif not ordered:
                state["active_overlay"] = None
            else:
                current = state["active_overlay"]
                index = (
                    ordered.index(current)
                    if current in ordered
                    else (-1 if action == "next" else 0)
                )
                state["active_overlay"] = ordered[
                    (index + (1 if action == "next" else -1)) % len(ordered)
                ]

        return web.json_response(store.transaction(change))

    async def blackout(request):
        body = await request.json()
        return web.json_response(store.patch({"settings": {"blackout": body}}))

    def stamp_camera_hold(body):
        if (isinstance(body, dict) and body.get("target") == "camera"
                and body.get("name") == "hold" and isinstance(body.get("args"), dict)):
            body = {**body, "args": {**body["args"], "_received_at": time.monotonic()}}
        return body

    async def websocket(request):
        ws = web.WebSocketResponse(max_msg_size=1024 * 1024, heartbeat=20)
        await ws.prepare(request)
        clients.add(ws)
        try:
            await ws.send_json({"type": "state", "state": store.get()})
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    body = None
                    try:
                        body = json.loads(msg.data)
                        if body.get("type") == "command":
                            if len(msg.data.encode("utf-8")) > MAX_COMMAND_BODY:
                                raise ValueError(f"Command message exceeds {MAX_COMMAND_BODY} bytes")
                            loop = asyncio.get_running_loop()

                            def result_ready(result):
                                loop.call_soon_threadsafe(
                                    lambda: asyncio.create_task(
                                        send(ws, {"type": "command_result", **result})
                                    )
                                )

                            ack = store.runtime.enqueue_command(
                                stamp_camera_hold({k: v for k, v in body.items() if k != "type"}), result_ready
                            )
                            await send(ws, {"type": "command", **ack})
                        elif body.get("type") == "patch":
                            store.patch(body["patch"])
                        else:
                            raise ValueError("Expected patch or command message")
                    except CommandQueueFull as exc:
                        await send(
                            ws,
                            {
                                "type": "error",
                                "error": str(exc),
                                "status": 503,
                                "retry_after": 1,
                                "id": body.get("id") if isinstance(body, dict) else None,
                            },
                        )
                    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
                        await send(
                            ws,
                            {
                                "type": "error",
                                "error": store.runtime.coerce(exc, "command.error"),
                                "id": body.get("id") if isinstance(body, dict) else None,
                            },
                        )
        finally:
            clients.discard(ws)
        return ws

    async def upload(request):
        reader = await request.multipart()
        part = await reader.next()
        if part is None or not part.filename:
            raise ValueError("Expected multipart file")
        content = bytearray()
        while chunk := await part.read_chunk():
            content.extend(chunk)
            if len(content) > MAX_UPLOAD:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=len(content))
        asset = await asyncio.to_thread(
            ingest,
            root,
            part.filename,
            bytes(content),
            request.query.get("kind", "image"),
            **media_options(store.snapshot()["settings"], store.runtime),
        )
        store.patch({"assets": {asset["id"]: asset}})
        return web.json_response(asset, status=201)

    async def export_template(request):
        template = store.get()["overlays"].get(request.match_info["id"])
        if template is None:
            raise web.HTTPNotFound(text="Unknown overlay")
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr("template.json", json.dumps(template))
            names = set()
            for ref in asset_refs(template):
                path = checked_path(root, ref)
                if path.name == "manifest.json":
                    manifest = loop_manifest(path.read_bytes())
                    names.add(ref)
                    names.update(
                        (path.parent / frame).relative_to(root).as_posix()
                        for frame in manifest["frames"]
                    )
                else:
                    names.add(ref)
            for name in sorted(names):
                archive.write(checked_path(root, name), name)
        return web.Response(body=output.getvalue(), content_type="application/zip")

    async def import_template(request):
        limit = archive_limit(store.snapshot()["settings"], store.runtime)
        payload = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            payload.extend(chunk)
            if len(payload) > limit:
                raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(payload))
        return web.json_response(
            await asyncio.to_thread(import_archive, store, payload), status=201
        )

    async def preview(request):
        state = store.get()
        template = state["overlays"].get(request.match_info["id"])
        if template is None:
            raise web.HTTPNotFound(text="Unknown overlay")
        image = await asyncio.to_thread(
            overlay.render_preview,
            template,
            state["now_playing"],
            (640, 360),
            data_dir=store.data_dir,
            theme=state["settings"]["theme"],
        )
        output = BytesIO()
        image.save(output, "PNG")
        return web.Response(body=output.getvalue(), content_type="image/png")

    async def scene_preview(request):
        nonlocal scene_preview_busy
        from visualz.render.preview import render_scene

        if scene_preview_busy:
            raise web.HTTPServiceUnavailable(
                text="Scene preview busy", headers={"Retry-After": "1"}
            )
        state = store.get()
        scene = state["scenes"].get(request.match_info["id"])
        if scene is None and request.method != "POST":
            raise web.HTTPNotFound(text="Unknown scene")
        elapsed = float(request.query.get("elapsed", "0"))
        if not math.isfinite(elapsed) or not 0 <= elapsed <= 86400:
            raise ValueError("elapsed must be finite seconds between 0 and 86400")
        if request.method == "POST":
            body = await request.json()
            if not isinstance(body, dict) or set(body) != {"scene"}:
                raise ValueError("Preview expects {scene: <complete scene document>}")
            scene = validate("scene", body["scene"])
            if scene["id"] != request.match_info["id"]:
                raise ValueError("Preview scene ID must match URL")
        candidate = {**state, "scenes": {**state["scenes"], scene["id"]: scene}}
        store._validate(candidate, previous=state)
        state = deepcopy({key: state[key] for key in ("settings", "picture_sets", "now_playing")})
        state["overlays"] = {}
        state["settings"].update(
            {
                key: deepcopy(scene[key])
                for key in ("mode", "look", "source_asset", "picture_set")
                if key in scene
            }
        )
        state["settings"]["modes"].update(deepcopy(scene["modes"]))
        validate("settings", state["settings"])
        stage = store.runtime.status().get("stage", {})
        state["settings"]["hardware_profile"] = resolve_profile(
            state["settings"]["hardware_profile"],
            stage.get("hardware_profile"),
        )
        state["settings"]["blackout"]["enabled"] = False
        state["live_scene"] = dict(
            generation=0, background=scene.get("background"), layers=scene.get("layers")
        )
        state["active_overlay"] = None
        if scene_preview_busy:
            raise web.HTTPServiceUnavailable(text="Scene preview busy", headers={"Retry-After": "1"})
        scene_preview_busy = True
        size = tuple(stage.get("resolution") or stage_size(state["settings"]))
        work = asyncio.create_task(asyncio.to_thread(render_scene, state, store.data_dir, elapsed, size))

        def preview_finished(task):
            nonlocal scene_preview_busy
            scene_preview_busy = False
            if not task.cancelled():
                task.exception()

        work.add_done_callback(preview_finished)
        try:
            payload = await asyncio.shield(work)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise web.HTTPServiceUnavailable(text="Offscreen scene preview unavailable") from exc
        return web.Response(
            body=payload, content_type="image/png", headers={"Cache-Control": "no-store"}
        )

    async def stage_command(request):
        try:
            body = await request.json()
        except RecursionError as exc:
            raise ValueError("Command JSON nesting is too deep") from exc
        ack = store.runtime.enqueue_command(stamp_camera_hold(body))
        return web.json_response(ack, status=202)

    async def command_result(request):
        key = request.match_info["id"]
        # HTTP paths are strings; permit integer correlation ids too.
        result = store.runtime.command_result(key)
        if result is None:
            try:
                result = store.runtime.command_result(int(key))
            except ValueError:
                pass
        if result is None:
            raise web.HTTPNotFound(text="Command result is not available")
        return web.json_response(store.runtime.coerce(result, "command_result"))

    async def stage_status(request):
        return web.json_response(store.runtime.coerce(store.runtime.status(), "status"))

    async def stage_image(request):
        result = store.runtime.image(request.match_info["name"])
        if result is None:
            raise web.HTTPNotFound(text="Image is not available")
        content, content_type = result
        return web.Response(body=content, content_type=content_type)

    async def asset_file(request):
        return web.FileResponse(checked_path(root, "assets/" + request.match_info["path"]))

    async def bundled_font(request):
        fonts = Path(__file__).resolve().parents[1] / "fonts"
        relative = Path(request.match_info["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise web.HTTPNotFound()
        path = (fonts / relative).resolve()
        if (
            not path.is_relative_to(fonts)
            or path.suffix != ".ttf"
            or not path.is_file()
        ):
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Type": "font/ttf"})

    async def schemas(request):
        contracts = dict(SCHEMAS)
        if request.query.get("scene_builder") != "1":
            # The existing editor seeds every published property, even optional ones.
            contracts["scene"] = {
                **SCHEMAS["scene"],
                "properties": {k: v for k, v in SCHEMAS["scene"]["properties"].items()
                               if k not in ("background", "layers")},
            }
        return web.json_response(contracts)

    source_web = Path(__file__).resolve().parents[2] / "web"
    static = (
        Path(web_dir)
        if web_dir
        else (
            source_web
            if source_web.exists()
            else Path(sysconfig.get_path("data")) / "share/visualz/web"
        )
    )

    async def index(request):
        return web.FileResponse(static / "index.html")

    app.router.add_get("/control/backup.zip", download_handler(store), allow_head=False)
    app.router.add_get("/api/stage/result/{id}", command_result)
    app.router.add_get("/api/stage/status", stage_status)
    app.router.add_post("/api/stage/command", stage_command)
    app.router.add_get("/api/stage/image/{name}", stage_image)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/api/schemas", schemas)
    app.router.add_get("/api/state", state)
    app.router.add_patch("/api/state", state)
    app.router.add_post("/api/blackout", blackout)
    app.router.add_post("/api/assets", upload)
    app.router.add_post("/api/overlays/import", import_template)
    app.router.add_post("/api/overlays/{action:next|prev|clear|order}", slides)
    app.router.add_get("/api/overlays/{id}/export", export_template)
    app.router.add_get("/api/overlays/{id}/preview", preview)
    app.router.add_get("/api/scenes/{id}/preview", scene_preview)
    app.router.add_post("/api/scenes/{id}/preview", scene_preview)
    app.router.add_post("/api/scenes/{id}/layers/from-template", copy_scene_template)
    app.router.add_post("/api/scenes/{id}/capture", capture_scene)
    app.router.add_post("/api/{collection}/{id}/live", live)
    for method in ("GET", "PUT", "PATCH", "DELETE"):
        app.router.add_route(method, "/api/{collection}/{id}", item)
    for name in ("settings", "now_playing"):
        for method in ("GET", "PATCH"):
            app.router.add_route(method, "/api/{section:" + name + "}", section)
    for method in ("GET", "POST"):
        app.router.add_route(method, "/api/{collection}", collection)
    app.router.add_get("/fonts/{path:.*}", bundled_font)
    app.router.add_get("/assets/{path:.*}", asset_file)
    app.router.add_get("/", index)
    app.router.add_get("/control", index)
    app.router.add_static("/web", static)
    return app


class Server:
    """Server thread lifecycle. start() reports bind failures; close() joins cleanly."""

    def __init__(self, store, port=DEFAULT_PORT, telemetry=None, *,
                 tls_cert=None, tls_key=None, tls_port=443, camera_control=None,
                 recorder_url="http://127.0.0.1:5212"):
        self.store, self.port, self.telemetry = store, port, telemetry
        self.camera_control, self.recorder_url = camera_control, recorder_url
        self.tls_cert, self.tls_key, self.tls_port = tls_cert, tls_key, tls_port
        self.loop = None
        self.error = None
        self.ready = threading.Event()

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(10)
        if self.error:
            raise RuntimeError(f"Control server failed: {self.error}") from self.error
        if not self.ready.is_set():
            raise RuntimeError("Control server start timed out")

    def _run(self):
        async def serve():
            runner = web.AppRunner(create_app(self.store, self.telemetry, camera_control=self.camera_control,
                                               recorder_url=self.recorder_url))
            try:
                await runner.setup()
                await web.TCPSite(runner, "0.0.0.0", self.port).start()
                tls_task = None
                if self.tls_cert or self.tls_key:
                    self.http_urls = self.store.runtime.status().get("stage", {}).get("control_urls", [])
                    tls_task = asyncio.create_task(self._watch_tls(runner))
                self.ready.set()
                try:
                    await self.stop.wait()
                finally:
                    if tls_task:
                        tls_task.cancel()
                        await asyncio.gather(tls_task, return_exceptions=True)
            finally:
                await runner.cleanup()

        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.stop = asyncio.Event()
        try:
            self.loop.run_until_complete(serve())
        except Exception as exc:
            self.error = exc
            self.ready.set()
        finally:
            self.loop.close()

    def _tls_paths(self):
        if not self.tls_cert or not self.tls_key:
            raise ValueError("TLS needs both a certificate and a key")
        try:
            cert, key = Path(self.tls_cert), Path(self.tls_key)
            if cert.parent == key.parent:
                generation = cert.parent.resolve(strict=True)
                return generation / cert.name, generation / key.name
            return cert.resolve(strict=True), key.resolve(strict=True)
        except Exception as exc:
            # Path.resolve raises RuntimeError for symlink loops on Python 3.11.
            raise ValueError(f"Cannot resolve TLS paths ({type(exc).__name__})") from None

    def _tls_context(self, cert_path, key_path):
        if not 1 <= self.tls_port <= 65535:
            raise ValueError("TLS port must be within 1..65535")
        # CPython's certificate decoder avoids adding a target dependency.
        cert = ssl._ssl._test_decode_cert(str(cert_path))
        expires = ssl.cert_time_to_seconds(cert["notAfter"])
        if expires <= time.time():
            raise ValueError("TLS certificate has expired")
        if ssl.cert_time_to_seconds(cert["notBefore"]) > time.time():
            raise ValueError("TLS certificate is not yet valid")
        names = [value for kind, value in cert.get("subjectAltName", ())
                 if kind == "DNS" and "*" not in value]
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2

        def encrypted_key():
            raise ValueError("Encrypted TLS keys are not supported")

        context.load_cert_chain(cert_path, key_path, password=encrypted_key)
        return context, expires, names

    async def _watch_tls(self, runner):
        site, fingerprint, expires = None, None, 0
        while True:
            try:
                paths = self._tls_paths()
                stats = [path.stat() for path in paths]
                current = tuple((stat.st_dev, stat.st_ino, stat.st_ctime_ns,
                                 stat.st_mtime_ns, stat.st_size) for stat in stats)
                if site is None or current != fingerprint or time.time() >= expires:
                    context, expires, names = self._tls_context(*paths)
                    if site:
                        await site.stop()
                        site = None
                    site = web.TCPSite(runner, "0.0.0.0", self.tls_port, ssl_context=context)
                    await site.start()
                    fingerprint = current
                    port = "" if self.tls_port == 443 else f":{self.tls_port}"
                    self.store.runtime.publish_status("stage", {
                        "tls": {"active": True, "port": self.tls_port, "error": None},
                        "control_urls": [f"https://{name}{port}/control" for name in names]
                        + self.http_urls,
                    })
            except (OSError, ValueError) as exc:
                if site:
                    await site.stop()
                    site = None
                message = f"TLS unavailable: {type(exc).__name__}: {exc}"
                self.store.runtime.publish_status("stage", {
                    "tls": {"active": False, "port": self.tls_port, "error": message},
                    "control_urls": self.http_urls,
                })
            await asyncio.sleep(2)

    def close(self):
        if self.loop and self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.stop.set)
            self.thread.join(10)


class CameraAPI:
    """Separate workers keep recording I/O independent of PTZ's hold deadline.

    Stage commands acknowledge worker submission. Completion/errors are published
    in camera_control status; capture metadata is published in video status.
    """

    def __init__(self, store, capture, ptz_factory=None, *, clock=time.monotonic):
        from visualz.camera.ptz import PTZController

        self.store, self.capture, self.clock = store, capture, clock
        self.ptz_factory = ptz_factory or PTZController
        self.motion_jobs, self.record_jobs = Queue(32), Queue(32)
        self.quit, self.release = threading.Event(), threading.Event()
        self.motion_lock = threading.Lock()
        self.recorder_lock = threading.Lock()
        self.recorder_pending = None
        self.epoch, self.deadline = 0, None
        self.ptz = None
        self.session, self.sequence, self.linked_take = None, 0, None
        self.link_enabled = False
        commands = {
            "absolute": self.absolute, "hold": self.hold, "stop_motion": self.stop_motion,
            "save_position": self.save_position, "rename_position": self.rename_position,
            "recall_position": self.recall_position,
            "start_recording": self.start_recording, "stop_recording": self.stop_recording,
        }
        for name, handler in commands.items():
            store.runtime.register_command("camera", name, handler)

    def _put(self, queue, job):
        try:
            queue.put_nowait(job)
        except Full as exc:
            raise CommandQueueFull("Camera worker queue is full; retry later") from exc
        return {"queued": True}

    def _motion(self, action, args):
        return self._put(self.motion_jobs, (self.epoch, action, args))

    def absolute(self, pan=None, tilt=None, zoom=None):
        return self._motion("absolute", dict(pan=pan, tilt=tilt, zoom=zoom))

    def hold(self, pan=0, tilt=0, zoom=0, _received_at=None):
        received = self.clock() if _received_at is None else _received_at
        return self._motion("hold", dict(pan=pan, tilt=tilt, zoom=zoom,
                                          expires=received + 0.5))

    def stop_motion(self):
        self.epoch += 1
        self.release.set()
        return {"queued": True}

    def save_position(self, slot):
        return self._motion("save", dict(slot=slot))

    def rename_position(self, slot, name):
        return self._motion("rename", dict(slot=slot, name=name))

    def recall_position(self, slot, duration=1.0):
        return self._motion("recall", dict(slot=slot, duration=duration))

    def start_recording(self):
        return self._put(self.record_jobs, "start")

    def stop_recording(self):
        return self._put(self.record_jobs, "stop")

    def recorder_status(self, status):
        # Full snapshots carry a bounded event log: retain the newest snapshot
        # while recording setup is busy, rather than queueing duplicate logs.
        with self.recorder_lock:
            self.recorder_pending = status

    def start(self):
        self.threads = [threading.Thread(target=work, daemon=True, name=name)
                        for work, name in ((self._motion_loop, "camera-control"),
                                           (self._record_loop, "camera-recording"),
                                           (self._watch_motion, "camera-deadman"))]
        self.capture.start()
        for thread in self.threads:
            thread.start()

    def _position(self, slot):
        if type(slot) is not int or not 0 <= slot < 6:
            raise ValueError("Position slot must be 0..5")
        return self.store.snapshot()["settings"]["camera"]["positions"][slot]

    def _execute_motion(self, action, args):
        slot = args.get("slot")
        if action in ("save", "rename", "recall"):
            position = self._position(slot)
        if action == "rename":
            name = args["name"]
            if not isinstance(name, str) or len(name) > 80:
                raise ValueError("Position name must be a string of at most 80 characters")
        elif self.ptz is None or not self.ptz.has_ptz:
            raise ValueError("PTZ unavailable")
        controls = {"pan": "pan_absolute", "tilt": "tilt_absolute", "zoom": "zoom_absolute"}
        if action == "absolute":
            values = {control: args[key] for key, control in controls.items()
                      if args[key] is not None}
            if not values:
                raise ValueError("Supply pan, tilt or zoom")
            self.ptz.set(**values)
            self.deadline = None
        elif action == "hold":
            if self.clock() >= args["expires"]:
                self.ptz.stop()
                self.deadline = None
                raise ValueError("Hold expired; refresh the hold command")
            speeds = {"pan_speed": args["pan"], "tilt_speed": args["tilt"],
                      "zoom_continuous": args["zoom"]}
            # A generic camera may expose only some axes; reject unsupported moves.
            speeds = {k: v for k, v in speeds.items() if v or k in self.ptz.controls}
            self.ptz.hold(**speeds)
            self.deadline = args["expires"]
        elif action == "recall":
            self.ptz.glide({control: position[key] for key, control in controls.items()
                            if control in self.ptz.controls}, duration=args["duration"])
            self.deadline = None
        elif action in ("save", "rename"):
            values = ({key: self.ptz.get(control) if control in self.ptz.controls else 0
                       for key, control in controls.items()} if action == "save"
                      else {"name": args["name"]})

            def change(state):
                state["settings"]["camera"]["positions"][slot].update(values)

            self.store.transaction(change)

    def _publish_ptz(self):
        values = {}
        if self.ptz and not self.ptz.status()["closed"]:
            try:
                values = {name: self.ptz.get(name) for name in self.ptz.controls}
            except OSError:
                pass  # PTZController latches the device fault and stops motion.
        status = self.ptz.status() if self.ptz else {"ptz": False, "message": "PTZ unavailable"}
        if status.get("closed") or status.get("gone"):
            status["ptz"] = False
        self.store.runtime.publish_status("camera_control", {**status, "values": values})

    def _watch_motion(self):
        while not self.quit.wait(0.025):
            try:
                with self.motion_lock:
                    if self.release.is_set() or (self.deadline is not None
                                                 and self.clock() >= self.deadline):
                        self.release.clear()
                        self.deadline = None
                        if self.ptz:
                            self.ptz.stop()
            except (OSError, ValueError) as exc:
                self.store.runtime.publish_status("camera_control", {"command_error": str(exc)})

    def _motion_loop(self):
        retry_at, publish_at = 0, 0
        try:
            while not self.quit.is_set():
                try:
                    now = self.clock()
                    if (self.ptz is None or self.ptz.status()["gone"]) and now >= retry_at:
                        retry_at = now + 2
                        try:
                            self.ptz = self.ptz_factory(self.capture.device)
                            self.ptz.stop()
                            self._publish_ptz()
                        except OSError as exc:
                            self.store.runtime.publish_status("camera_control", {
                                "ptz": False, "error": str(exc), "values": {},
                            })
                    try:
                        epoch, action, args = self.motion_jobs.get(timeout=0.025)
                    except Empty:
                        action = None
                    if action:
                        if action in ("save", "rename"):
                            self._execute_motion(action, args)
                        else:
                            with self.motion_lock:
                                if epoch == self.epoch:
                                    self._execute_motion(action, args)
                        if epoch == self.epoch:
                            self.store.runtime.publish_status(
                                "camera_control", {"last_action": action, "command_error": None})
                    if now >= publish_at:
                        publish_at = now + 0.2
                        self._publish_ptz()
                except Exception as exc:
                    self.store.runtime.publish_status("camera_control", {
                        "command_error": str(exc),
                        **({"ptz": False} if self.ptz is None else {}),
                    })
                    self.quit.wait(0.025)
        finally:
            if self.ptz:
                try:
                    self.ptz.close()
                except OSError as exc:
                    self.store.runtime.publish_status("camera_control", {"command_error": str(exc)})

    def _linked_start(self, event):
        if self.linked_take == event["take_id"]:
            return
        self.capture.start_recording(take_id=event["take_id"], start_at=event["start_at"],
                                     take_timestamp=event["take_timestamp"])
        self.linked_take = event["take_id"]
        self.store.runtime.publish_status("video", {"command_error": None})

    def _recorder_update(self, status):
        enabled = self.store.snapshot()["settings"]["camera"]["record_with_take"]
        if not enabled:
            if self.linked_take:
                self.capture.stop_recording()
                self.linked_take = None
            self.link_enabled = False
            self.session = status["take_session"]
            self.sequence = max((e["sequence"] for e in status["take_events"]), default=0)
            return
        events = status["take_events"]
        initial = self.session != status["take_session"] or not self.link_enabled
        self.session, self.link_enabled = status["take_session"], True
        if initial:
            if self.linked_take:
                self.capture.stop_recording()
                self.linked_take = None
            self.sequence = max((e["sequence"] for e in events), default=0)
            if status["state"] in ("recording", "paused"):
                self._linked_start(dict(take_id=status["take_id"], start_at=status["take_start_at"],
                                        take_timestamp=status["take_timestamp"]))
        else:
            if events and events[0]["sequence"] > self.sequence + 1:
                if self.linked_take:
                    self.capture.stop_recording()
                    self.linked_take = None
                self.session = None
                raise ValueError("Recorder take events were lost; reconnect the take link")
            for event in events:
                if event["sequence"] <= self.sequence:
                    continue
                self.sequence = event["sequence"]
                if event["action"] == "start":
                    self._linked_start(event)
                elif event["take_id"] == self.linked_take:
                    self.capture.stop_recording()
                    self.linked_take = None

    def _record_loop(self):
        while not self.quit.is_set():
            try:
                try:
                    action = self.record_jobs.get(timeout=0.1)
                except Empty:
                    action = None
                if action == "start":
                    self.capture.start_recording()
                elif action == "stop":
                    self.capture.stop_recording()
                    self.linked_take = None
                if action:
                    self.store.runtime.publish_status("video", {"command_error": None})
                with self.recorder_lock:
                    pending, self.recorder_pending = self.recorder_pending, None
                if pending is not None:
                    self._recorder_update(pending)
                if self.linked_take and not self.store.snapshot()["settings"]["camera"]["record_with_take"]:
                    self.capture.stop_recording()
                    self.linked_take = None
                    self.link_enabled = False
            except Exception as exc:
                self.store.runtime.publish_status("video", {"command_error": str(exc)})
            try:
                status = self.capture.status()
                offset = status.get("take_offset_ms")
                status["take_covered"] = (not status.get("pending", False)
                                          and offset is not None and offset >= 0
                                          and not status.get("preroll_fallback"))
                status["coverage_error"] = (
                    "Video pre-roll does not cover the audio take start"
                    if self.linked_take and not status["take_covered"] else None)
                status["linked_take"] = self.linked_take
                self.store.runtime.publish_status("video", status)
            except Exception as exc:
                self.store.runtime.publish_status("video", {"error": str(exc)})

    def close(self):
        self.quit.set()
        for thread in self.threads:
            if thread.ident is not None:
                thread.join()
        self.capture.close()
