"""Transport and full status snapshots for the recorder frontend."""

import asyncio
from pathlib import Path
from aiohttp import web

from .service import TakeMismatch


def create_app(recorder):
    sockets = set()
    shutting_down = False
    accepting_transport = True
    app = web.Application(client_max_size=4096)

    async def status(request):
        return web.json_response(recorder.status())

    async def transport(request):
        if not accepting_transport:
            raise web.HTTPServiceUnavailable(text="Recorder is closing")
        try:
            data = await request.json() if request.can_read_body else {}
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            action = request.match_info["action"]
            if action == "record":
                if set(data) - {"channels", "bit_depth", "gig_name"}:
                    raise ValueError("Unknown record options")
                result = await asyncio.to_thread(recorder.record, **data)
            elif action in ("pause", "resume", "stop"):
                if set(data) - {"expected_take"}:
                    raise ValueError("Unknown transport options")
                result = await asyncio.to_thread(getattr(recorder, action), **data)
            else:
                raise web.HTTPNotFound()
            return web.json_response(result)
        except TakeMismatch as error:
            return web.json_response({"error": str(error)}, status=409)
        except (ValueError, TypeError) as error:
            return web.json_response({"error": str(error)}, status=400)

    async def websocket(request):
        if shutting_down:
            raise web.HTTPServiceUnavailable()
        socket = web.WebSocketResponse(heartbeat=20)
        sockets.add(socket)
        try:
            await socket.prepare(request)
            while not socket.closed and not shutting_down:
                await socket.send_json({"type": "status", **recorder.status()})
                try:
                    message = await socket.receive(timeout=0.1)
                    if message.type in (
                        web.WSMsgType.CLOSE,
                        web.WSMsgType.CLOSED,
                        web.WSMsgType.ERROR,
                    ):
                        break
                except asyncio.TimeoutError:
                    pass
        finally:
            sockets.discard(socket)
            await socket.close()
        return socket

    async def shutdown(app):
        nonlocal shutting_down, accepting_transport
        accepting_transport = False
        # Publish the final take-stop event before retiring the status transport.
        await asyncio.to_thread(recorder.close)
        await asyncio.gather(
            *(socket.send_json({"type": "status", **recorder.status()})
              for socket in list(sockets)), return_exceptions=True,
        )
        shutting_down = True
        await asyncio.gather(
            *(socket.close(code=1001, message=b"Service stopping") for socket in list(sockets))
        )

    async def cleanup(app):
        await asyncio.to_thread(recorder.close)

    app.router.add_get("/api/status", status)
    app.router.add_post("/api/{action}", transport)
    app.router.add_get("/ws", websocket)
    frontend = Path(__file__).resolve().parents[2] / "web" / "recorder"
    if frontend.is_dir():

        async def index(request):
            return web.FileResponse(frontend / "index.html")

        app.router.add_get("/", index)
        app.router.add_static("/recorder/", frontend)
    app.on_shutdown.append(shutdown)
    app.on_cleanup.append(cleanup)
    return app
