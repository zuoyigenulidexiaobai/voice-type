import asyncio
import logging
import os
import sys
import time

# Ensure project root is in sys.path
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from aiohttp import web

from shared.protocol import (
    PAIR_CODE_TTL,
    MsgType,
    generate_pair_code,
    make_msg,
    parse_msg,
)

logger = logging.getLogger("voice-type")

HOST = "0.0.0.0"
PORT = 8766


class ClientInfo:
    def __init__(self):
        self.role = ""
        self.pair_code = ""
        self.paired_ws = None


# Global state
connections: dict = {}
pair_codes: dict = {}


async def handle_relay(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    info = ClientInfo()
    connections[ws] = info
    logger.info("Client connected, total: %d", len(connections))

    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = parse_msg(msg.data)
                except Exception:
                    continue

                msg_type = data.get("type", "")
                msg_id = data.get("id", "")

                if msg_type == MsgType.REGISTER:
                    await _handle_register(ws, info, msg_id)

                elif msg_type == MsgType.PAIR:
                    code = data.get("pair_code", "").upper()
                    await _handle_pair(ws, info, code, msg_id)

                elif msg_type == MsgType.TEXT:
                    await _handle_text(ws, info, data, msg_id)

                elif msg_type == MsgType.ACK:
                    await _handle_ack(ws, info, data)

                elif msg_type == MsgType.PING:
                    await ws.send_str(make_msg(MsgType.PONG, id=msg_id))

            elif msg.type in (web.WSMsgType.ERROR, web.WSMsgType.CLOSE):
                break
    except Exception as e:
        logger.error("Relay WebSocket error: %s", e)
    finally:
        await _handle_disconnect(ws, info)

    return ws


async def _handle_register(ws, info, msg_id):
    code = generate_pair_code()
    while code in pair_codes:
        code = generate_pair_code()

    info.role = "computer"
    info.pair_code = code
    pair_codes[code] = (ws, time.time())
    logger.info("Computer registered, pair code: %s", code)
    await ws.send_str(make_msg(MsgType.REGISTERED, pair_code=code, id=msg_id))


async def _handle_pair(ws, info, code, msg_id):
    if code not in pair_codes:
        await ws.send_str(make_msg(MsgType.ERROR, message="配对码无效", id=msg_id))
        return

    computer_ws, ts = pair_codes[code]

    if time.time() - ts > PAIR_CODE_TTL:
        del pair_codes[code]
        if computer_ws in connections:
            await computer_ws.send_str(make_msg(MsgType.ERROR, message="配对码已过期，请重新注册"))
        await ws.send_str(make_msg(MsgType.ERROR, message="配对码已过期", id=msg_id))
        return

    if computer_ws not in connections:
        del pair_codes[code]
        await ws.send_str(make_msg(MsgType.ERROR, message="配对码无效", id=msg_id))
        return

    info.role = "phone"
    info.paired_ws = computer_ws
    connections[computer_ws].paired_ws = ws

    del pair_codes[code]

    await ws.send_str(make_msg(MsgType.PAIRED, id=msg_id))
    await computer_ws.send_str(make_msg(MsgType.PAIRED))
    logger.info("Pair success: code=%s", code)


async def _handle_text(ws, info, data, msg_id):
    if not info.paired_ws or info.paired_ws not in connections:
        await ws.send_str(make_msg(MsgType.ERROR, message="未配对", id=msg_id))
        return

    content = data.get("content", "")
    action = data.get("action", "paste")
    try:
        await info.paired_ws.send_str(make_msg(MsgType.RELAY, content=content, action=action, id=msg_id))
    except Exception as e:
        logger.error("Relay forward error: %s", e)
        await ws.send_str(make_msg(MsgType.ERROR, message="转发失败", id=msg_id))


async def _handle_ack(ws, info, data):
    if info.paired_ws and info.paired_ws in connections:
        try:
            await info.paired_ws.send_str(make_msg(MsgType.ACK, content=data.get("content", ""), id=data.get("id", "")))
        except Exception:
            pass


async def _handle_disconnect(ws, info):
    if ws in connections:
        del connections[ws]

    if info.paired_ws and info.paired_ws in connections:
        try:
            await info.paired_ws.send_str(make_msg(MsgType.ERROR, message="对方已断开"))
        except Exception:
            pass
        connections[info.paired_ws].paired_ws = None

    if info.pair_code and info.pair_code in pair_codes:
        del pair_codes[info.pair_code]

    logger.info("Client disconnected, total: %d", len(connections))


async def cleanup_expired_codes():
    while True:
        await asyncio.sleep(60)
        now = time.time()
        expired = [code for code, (_, ts) in pair_codes.items() if now - ts > PAIR_CODE_TTL]
        for code in expired:
            ws, _ = pair_codes.pop(code, (None, None))
            if ws and ws in connections:
                try:
                    await ws.send_str(make_msg(MsgType.ERROR, message="配对码已过期，请重新注册"))
                    # Re-register automatically
                    await _handle_register(ws, connections[ws], "")
                except Exception:
                    pass
            logger.info("Expired pair code cleaned: %s", code)


DOWNLOAD_DIR = os.path.join(_PROJECT_ROOT, "server", "downloads")


async def handle_index(request: web.Request) -> web.Response:
    html_path = os.path.join(_PROJECT_ROOT, "server", "static", "index.html")
    return web.FileResponse(html_path)


async def handle_download(request: web.Request) -> web.Response:
    filename = request.match_info.get("filename", "")
    filepath = os.path.join(DOWNLOAD_DIR, filename)
    if not os.path.isfile(filepath):
        raise web.HTTPNotFound(text="文件不存在")
    return web.FileResponse(filepath)


async def main():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/relay", handle_relay)
    app.router.add_get("/download/{filename}", handle_download)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    await site.start()
    logger.info("Relay server started on %s:%d", HOST, PORT)

    await cleanup_expired_codes()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s - %(message)s", datefmt="%H:%M:%S")
    asyncio.run(main())
