import asyncio
import io
import logging
import os
import socket
import sys
import time

# Ensure project root is in sys.path
if getattr(sys, 'frozen', False):
    _PROJECT_ROOT = sys._MEIPASS
else:
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import qrcode
from aiohttp import web

from shared.protocol import (
    PAIR_CODE_TTL,
    MsgType,
    SendAction,
    generate_pair_code,
    make_msg,
    parse_msg,
)

logger = logging.getLogger("voice-type")

if getattr(sys, 'frozen', False):
    STATIC_DIR = os.path.join(sys._MEIPASS, "client", "static")
else:
    STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
DEFAULT_PORT = 8765

# Thread pool for blocking type_text calls
_executor = None


def _get_executor():
    global _executor
    if _executor is None:
        from concurrent.futures import ThreadPoolExecutor
        _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="typer")
    return _executor


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def print_qr_code(url: str):
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    try:
        qr.print_ascii(invert=True)
    except UnicodeEncodeError:
        # Windows GBK terminal fallback: print as text matrix
        matrix = qr.get_matrix()
        for row in matrix:
            print("".join("##" if cell else "  " for cell in row))


async def handle_index(request: web.Request) -> web.Response:
    html_path = os.path.join(STATIC_DIR, "index.html")
    return web.FileResponse(html_path)


def _regenerate_pair_code(app):
    """Generate a new pair code and update app state."""
    code = generate_pair_code()
    app["lan_pair_code"] = code
    app["lan_pair_code_ts"] = time.time()
    logger.info("LAN pair code generated: %s", code)
    callback = app.get("on_pair_code")
    if callback:
        callback(code)


async def _handle_lan_pair(ws, request, code, msg_id):
    """Handle PAIR message from phone in LAN mode."""
    app = request.app
    current_code = app.get("lan_pair_code", "")
    code_ts = app.get("lan_pair_code_ts", 0)
    paired_ws = app.get("lan_paired_ws")

    # Already paired with another phone
    if paired_ws is not None and not paired_ws.closed:
        await ws.send_str(make_msg(MsgType.ERROR, message="已有设备配对", id=msg_id))
        return

    # Code expired
    if time.time() - code_ts > PAIR_CODE_TTL:
        _regenerate_pair_code(app)
        await ws.send_str(make_msg(MsgType.ERROR, message="配对码已过期，请重新输入", id=msg_id))
        return

    # Code mismatch
    if code != current_code:
        await ws.send_str(make_msg(MsgType.ERROR, message="配对码错误", id=msg_id))
        return

    # Pair success
    app["lan_paired_ws"] = ws
    await ws.send_str(make_msg(MsgType.PAIRED, id=msg_id))
    logger.info("LAN pair success: code=%s", code)

    paired_callback = app.get("on_paired")
    if paired_callback:
        paired_callback()


async def _handle_lan_disconnect(ws, request):
    """Handle WebSocket disconnect in LAN mode."""
    app = request.app
    paired_ws = app.get("lan_paired_ws")
    if ws is paired_ws:
        app["lan_paired_ws"] = None
        _regenerate_pair_code(app)
        logger.info("Paired phone disconnected, new pair code generated")


async def _cleanup_lan_pair_code(app):
    """Background task: regenerate expired pair codes."""
    while True:
        await asyncio.sleep(60)
        code_ts = app.get("lan_pair_code_ts", 0)
        paired_ws = app.get("lan_paired_ws")
        # Only regenerate if code expired AND no phone is currently paired
        if paired_ws is None and time.time() - code_ts > PAIR_CODE_TTL:
            _regenerate_pair_code(app)
            logger.info("LAN pair code expired, regenerated")


async def handle_websocket(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    logger.info("LAN client connected: %s", request.remote)

    on_text = request.app["on_text"]

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = parse_msg(msg.data)
                except Exception:
                    continue

                msg_type = data.get("type", "")
                msg_id = data.get("id", "")

                if msg_type == MsgType.PAIR:
                    code = data.get("pair_code", "").upper()
                    await _handle_lan_pair(ws, request, code, msg_id)

                elif msg_type == MsgType.TEXT:
                    paired_ws = request.app.get("lan_paired_ws")
                    if ws is not paired_ws:
                        await ws.send_str(make_msg(MsgType.ERROR, message="未配对", id=msg_id))
                        continue
                    content = data.get("content", "")
                    action = data.get("action", SendAction.PASTE)
                    try:
                        loop = asyncio.get_event_loop()
                        ok = await loop.run_in_executor(_get_executor(), on_text, content, msg_id, action)
                        if ok:
                            await ws.send_str(make_msg(MsgType.ACK, content=f"已输入: {content}", id=msg_id))
                            # Notify dashboard and record history
                            await _on_text_success(request.app, content, action, "lan")
                        else:
                            await ws.send_str(make_msg(MsgType.ERROR, message="输入失败", id=msg_id))
                    except Exception as e:
                        logger.error("on_text error: %s", e)
                        await ws.send_str(make_msg(MsgType.ERROR, message=str(e), id=msg_id))

                elif msg_type == MsgType.PING:
                    await ws.send_str(make_msg(MsgType.PONG, id=msg_id))

            elif msg.type in (web.WSMsgType.ERROR, web.WSMsgType.CLOSE):
                break
    except Exception as e:
        logger.error("WebSocket error: %s", e)
    finally:
        await _handle_lan_disconnect(ws, request)
        logger.info("LAN client disconnected: %s", request.remote)

    return ws


async def start_local_server(on_text, port: int = DEFAULT_PORT, on_pair_code=None, on_paired=None, extra_app_state=None):
    """Start local HTTP+WebSocket server with pair code mechanism.

    Args:
        extra_app_state: dict of additional app state to set before runner starts

    Returns:
        (runner, pair_code) tuple
    """
    app = web.Application()
    app["on_text"] = on_text
    app["on_pair_code"] = on_pair_code
    app["on_paired"] = on_paired
    app.router.add_get("/", handle_index)
    app.router.add_get("/ws", handle_websocket)
    app.router.add_get("/dashboard", handle_dashboard)
    app.router.add_get("/dashboard-ws", handle_dashboard_ws)
    app.router.add_get("/qr", handle_qr)

    # Generate initial pair code
    code = generate_pair_code()
    app["lan_pair_code"] = code
    app["lan_pair_code_ts"] = time.time()
    app["lan_paired_ws"] = None

    # Dashboard state defaults
    app["lan_url"] = ""
    app["lan_disabled"] = False
    app["relay_disabled"] = False
    app["relay_pair_code"] = ""
    app["relay_url"] = ""
    app["relay_connected"] = False
    app["relay_paired"] = False
    app["dashboard_ws_set"] = set()
    app["history"] = None

    # Apply extra state before runner starts (avoids DeprecationWarning)
    if extra_app_state:
        for key, value in extra_app_state.items():
            app[key] = value

    logger.info("LAN pair code generated: %s", code)

    # Start cleanup task
    app["cleanup_task"] = asyncio.create_task(_cleanup_lan_pair_code(app))

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("Local server started on port %d", port)

    return runner, code


async def handle_dashboard(request: web.Request) -> web.Response:
    html_path = os.path.join(STATIC_DIR, "dashboard.html")
    return web.FileResponse(html_path)


async def handle_qr(request: web.Request) -> web.Response:
    data = request.query.get("data", "")
    if not data:
        return web.Response(status=400, text="missing data param")
    qr = qrcode.QRCode(border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return web.Response(body=buf.read(), content_type="image/png")


async def handle_dashboard_ws(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    app = request.app
    logger.info("Dashboard client connected")

    # Send initial state
    await _send_dashboard_state(ws, app)

    # Send history
    history = app.get("history")
    if history:
        entries = await history.get_recent(20)
        await ws.send_json({"type": "history", "entries": entries})

    # Register dashboard ws for state updates
    dash_ws_set = app.setdefault("dashboard_ws_set", set())
    dash_ws_set.add(ws)

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = parse_msg(msg.data)
                except Exception:
                    continue
                msg_type = data.get("type", "")

                if msg_type == "regenerate_code":
                    mode = data.get("mode", "lan")
                    if mode == "lan" and not app.get("lan_paired_ws"):
                        _regenerate_pair_code(app)

                elif msg_type == "retype":
                    text = data.get("text", "")
                    action = data.get("action", SendAction.PASTE)
                    on_text = app.get("on_text")
                    if on_text and text:
                        loop = asyncio.get_event_loop()
                        await loop.run_in_executor(_get_executor(), on_text, text, "", action)

                elif msg_type == "clear_history":
                    history = app.get("history")
                    if history:
                        await history.clear()
                    await _broadcast_dashboard(app, {"type": "history", "entries": []})

            elif msg.type in (web.WSMsgType.ERROR, web.WSMsgType.CLOSE):
                break
    finally:
        dash_ws_set.discard(ws)
        logger.info("Dashboard client disconnected")

    return ws


async def _send_dashboard_state(ws, app):
    state = {"type": "state", "lan": {}, "relay": {}}

    # LAN state
    lan_disabled = app.get("lan_disabled", False)
    state["lan"]["disabled"] = lan_disabled
    if not lan_disabled:
        state["lan"]["code"] = app.get("lan_pair_code", "")
        state["lan"]["url"] = app.get("lan_url", "")
        state["lan"]["paired"] = app.get("lan_paired_ws") is not None
    else:
        state["lan"]["code"] = ""
        state["lan"]["paired"] = False

    # Relay state
    relay_disabled = app.get("relay_disabled", False)
    state["relay"]["disabled"] = relay_disabled
    if not relay_disabled:
        state["relay"]["code"] = app.get("relay_pair_code", "")
        state["relay"]["url"] = app.get("relay_url", "")
        state["relay"]["connected"] = app.get("relay_connected", False)
        state["relay"]["paired"] = app.get("relay_paired", False)
    else:
        state["relay"]["code"] = ""
        state["relay"]["connected"] = False
        state["relay"]["paired"] = False

    await ws.send_json(state)


async def _broadcast_dashboard(app, data: dict):
    dash_ws_set = app.get("dashboard_ws_set", set())
    for ws in list(dash_ws_set):
        try:
            if not ws.closed:
                await ws.send_json(data)
        except Exception:
            dash_ws_set.discard(ws)


async def notify_dashboard_state(app):
    dash_ws_set = app.get("dashboard_ws_set", set())
    for ws in list(dash_ws_set):
        try:
            if not ws.closed:
                await _send_dashboard_state(ws, app)
        except Exception:
            dash_ws_set.discard(ws)


async def notify_dashboard_text(app, text: str, action: str, source: str):
    import time as _time
    await _broadcast_dashboard(app, {
        "type": "text_typed",
        "time": _time.strftime("%H:%M:%S"),
        "text": text,
        "action": action,
        "source": source,
    })


async def _on_text_success(app, text: str, action: str, source: str):
    """Record history and notify dashboard after successful text input."""
    history = app.get("history")
    if history and hasattr(history, "add"):
        await history.add(text, action, source)
    await notify_dashboard_text(app, text, action, source)


if __name__ == "__main__":
    from client.typer import type_text

    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s - %(message)s", datefmt="%H:%M:%S")

    async def main():
        ip = get_local_ip()
        port = DEFAULT_PORT
        url = f"http://{ip}:{port}"
        runner, pair_code = await start_local_server(type_text, port)
        print(f"\n=== Voice Type LAN Mode ===")
        print(f"手机请访问: {url}")
        print(f"配对码: {pair_code}")
        print_qr_code(f"{url}?code={pair_code}")
        print(f"\n请将光标放在要输入文字的位置，按 Ctrl+C 退出\n")
        await asyncio.Event().wait()

    asyncio.run(main())