import asyncio
import logging
import os
import sys

# Ensure project root is in sys.path
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from aiohttp import ClientSession, WSMsgType

from shared.protocol import MsgType, SendAction, make_msg, parse_msg

logger = logging.getLogger("voice-type")

RECONNECT_DELAY = 5
HEARTBEAT_INTERVAL = 30


class RelayClient:
    def __init__(self, server_url: str, on_text, app=None):
        self._server_url = server_url
        self._on_text = on_text
        self._app = app
        self._ws = None
        self._session = None
        self._running = False
        self._pair_code = ""
        self._is_paired = False
        self._heartbeat_task = None
        self._consecutive_failures = 0

    @property
    def pair_code(self) -> str:
        return self._pair_code

    @property
    def is_paired(self) -> bool:
        return self._is_paired

    async def start(self) -> str:
        self._running = True
        await self._connect()
        return self._pair_code

    async def stop(self):
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        if self._ws and not self._ws.closed:
            await self._ws.close()
        if self._session:
            await self._session.close()

    async def _connect(self):
        while self._running:
            try:
                if not self._session:
                    self._session = ClientSession()

                self._ws = await self._session.ws_connect(self._server_url)
                logger.info("Connected to relay server: %s", self._server_url)
                self._consecutive_failures = 0

                # Register
                await self._ws.send_str(make_msg(MsgType.REGISTER))
                self._is_paired = False

                # Start heartbeat
                if self._heartbeat_task:
                    self._heartbeat_task.cancel()
                self._heartbeat_task = asyncio.create_task(self._heartbeat())

                # Message loop
                await self._message_loop()

            except Exception as e:
                logger.error("Relay connection error: %s", e)
                self._consecutive_failures += 1

            if self._running:
                # Exponential backoff: 5s, 10s, 20s, 40s... max 120s
                delay = min(RECONNECT_DELAY * (2 ** (self._consecutive_failures - 1)), 120)
                if self._consecutive_failures >= 3:
                    logger.warning("Relay server unreachable after %d attempts, retrying in %ds", self._consecutive_failures, delay)
                logger.info("Reconnecting in %d seconds...", delay)
                await asyncio.sleep(delay)

    async def _message_loop(self):
        async for msg in self._ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    data = parse_msg(msg.data)
                except Exception:
                    continue

                msg_type = data.get("type", "")

                if msg_type == MsgType.REGISTERED:
                    self._pair_code = data.get("pair_code", "")
                    logger.info("Registered, pair code: %s", self._pair_code)
                    # Update app state for dashboard
                    if self._app:
                        self._app["relay_pair_code"] = self._pair_code
                        self._app["relay_connected"] = True
                        self._app["relay_paired"] = False
                        from client.server import notify_dashboard_state
                        await notify_dashboard_state(self._app)

                elif msg_type == MsgType.PAIRED:
                    self._is_paired = True
                    logger.info("Paired successfully")
                    if self._app:
                        self._app["relay_paired"] = True
                        from client.server import notify_dashboard_state
                        await notify_dashboard_state(self._app)

                elif msg_type == MsgType.RELAY:
                    content = data.get("content", "")
                    action = data.get("action", SendAction.PASTE)
                    msg_id = data.get("id", "")
                    try:
                        loop = asyncio.get_event_loop()
                        ok = await loop.run_in_executor(None, self._on_text, content, msg_id, action)
                        if ok:
                            await self._ws.send_str(make_msg(MsgType.ACK, content=f"已输入: {content}", id=msg_id))
                            # Notify dashboard and record history
                            if self._app:
                                from client.server import _on_text_success
                                await _on_text_success(self._app, content, action, "relay")
                        else:
                            await self._ws.send_str(make_msg(MsgType.ERROR, message="输入失败", id=msg_id))
                    except Exception as e:
                        logger.error("on_text error: %s", e)
                        await self._ws.send_str(make_msg(MsgType.ERROR, message=str(e), id=msg_id))

                elif msg_type == MsgType.ERROR:
                    error_msg = data.get("message", "")
                    logger.warning("Server error: %s", error_msg)
                    if "过期" in error_msg:
                        # Re-register
                        self._is_paired = False
                        if self._app:
                            self._app["relay_paired"] = False
                        await self._ws.send_str(make_msg(MsgType.REGISTER))

                elif msg_type == MsgType.PONG:
                    pass

            elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSED):
                break

        # Disconnected
        self._is_paired = False
        self._pair_code = ""
        if self._app:
            self._app["relay_connected"] = False
            self._app["relay_paired"] = False
            try:
                from client.server import notify_dashboard_state
                await notify_dashboard_state(self._app)
            except Exception:
                pass
        logger.info("Disconnected from relay server")

    async def _heartbeat(self):
        try:
            while self._running and self._ws and not self._ws.closed:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                if self._ws and not self._ws.closed:
                    await self._ws.send_str(make_msg(MsgType.PING))
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error("Heartbeat error: %s", e)
