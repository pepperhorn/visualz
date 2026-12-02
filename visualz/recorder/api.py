"""Transport and full status snapshots for the recorder frontend."""

import asyncio
from pathlib import Path
from aiohttp import web


def create_app(recorder):
    app = web.Application(client_max_size=4096)

    async def status(request):
        return web.json_response(recorder.status())

    async def transport(request):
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
                result = await asyncio.to_thread(getattr(recorder, action))
            else:
                raise web.HTTPNotFound()
            return web.json_response(result)
        except (ValueError, TypeError) as error:
            return web.json_response({"error": str(error)}, status=400)

    async def websocket(request):
        socket = web.WebSocketResponse(heartbeat=20)
        await socket.prepare(request)
        try:
            while not socket.closed:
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
            await socket.close()
        return socket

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
    app.on_cleanup.append(cleanup)
    return app
