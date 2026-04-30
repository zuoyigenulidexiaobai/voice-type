import argparse
import asyncio
import io
import json
import logging
import os
import sys
import traceback
import webbrowser

# Fix Windows terminal encoding for Chinese output
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "buffer") and sys.stdout.buffer:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "buffer") and sys.stderr.buffer:
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    except Exception:
        pass

# When packaged as exe with console=False, stdout/stderr may be None
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

# Ensure project root is in sys.path for package imports
if getattr(sys, 'frozen', False):
    _PROJECT_ROOT = sys._MEIPASS
else:
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from client.history import add_entry as history_add, get_recent as history_get, clear as history_clear
from client.relay_client import RelayClient
from client.server import (
    get_local_ip,
    notify_dashboard_state,
    print_qr_code,
    start_local_server,
)
from client.tray import TrayIcon
from client.typer import type_text
from shared.protocol import MsgType, make_msg

logger = logging.getLogger("voice-type")

# Packaged exe: hardcoded relay server, no LAN mode
RELAY_SERVER_URL = "ws://49.232.193.126:8766/relay"

if getattr(sys, 'frozen', False):
    CONFIG_FILE = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")


def load_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def parse_args():
    parser = argparse.ArgumentParser(description="Voice Type - 手机语音输入，电脑出字")
    parser.add_argument("--server", help="中转服务器地址")
    parser.add_argument("--no-relay", action="store_true", help="禁用中转模式")
    parser.add_argument("--no-local", action="store_true", help="禁用局域网模式")
    parser.add_argument("--port", type=int, default=0, help="本地服务端口")
    parser.add_argument("--no-tray", action="store_true", help="禁用系统托盘（显示CMD窗口）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器仪表盘")
    return parser.parse_args()


async def main():
    args = parse_args()
    config = load_config()

    local_port = args.port or config.get("local_port", 8765)

    # Packaged exe: relay mode by default, LAN disabled unless config enables it
    if getattr(sys, 'frozen', False):
        relay_url = RELAY_SERVER_URL
        enable_local = config.get("enable_local", False)
        enable_relay = True
    else:
        relay_url = args.server or config.get("relay_server", "")
        enable_local = not args.no_local
        enable_relay = not args.no_relay and bool(relay_url)
    enable_tray = not args.no_tray
    enable_browser = not args.no_browser

    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s - %(message)s",
        datefmt="%H:%M:%S",
    )

    # Add file logging when running as packaged exe (no console visible)
    if getattr(sys, 'frozen', False):
        log_dir = os.path.dirname(sys.executable)
        log_file = os.path.join(log_dir, "voice-type.log")
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s - %(message)s"))
        logging.getLogger().addHandler(file_handler)

    print("\n" + "=" * 40)
    print("       Voice Type")
    print("=" * 40)

    # Setup tray icon
    tray = None
    exit_event = asyncio.Event()
    app = None  # aiohttp app reference for dashboard updates

    def on_quit():
        exit_event.set()

    if enable_tray:
        try:
            tray = TrayIcon(on_quit=on_quit)
            tray.start()
        except Exception as e:
            logger.warning("Tray icon failed to start: %s, running in console mode", e)
            tray = None

    # History adapter for dashboard
    class HistoryAdapter:
        async def add(self, text, action, source):
            await history_add(text, action, source)
        async def get_recent(self, limit=20):
            return await history_get(limit)
        async def clear(self):
            await history_clear()

    history_adapter = HistoryAdapter()

    # Start LAN mode (also starts dashboard server)
    if enable_local:
        ip = get_local_ip()
        url = f"http://{ip}:{local_port}"

        def on_lan_pair_code(code):
            print(f"\n  [局域网] 新配对码: {code}")
            print(f"  手机请访问: {url}?code={code}\n")
            if tray:
                tray.update_pair_code(code, info=f"手机访问: {url}")
            if app:
                app["lan_pair_code"] = code
                asyncio.get_event_loop().create_task(notify_dashboard_state(app))

        def on_lan_paired():
            print("  [局域网] 手机已配对")
            if tray:
                tray.update_status("已配对 - 局域网")
            if app:
                asyncio.get_event_loop().create_task(notify_dashboard_state(app))

        runner, pair_code = await start_local_server(
            type_text, local_port,
            on_pair_code=on_lan_pair_code,
            on_paired=on_lan_paired,
            extra_app_state={
                "lan_url": url,
                "lan_disabled": False,
                "relay_disabled": not enable_relay,
                "history": history_adapter,
            },
        )

        # Get the app from runner for dashboard updates
        app = runner.app

        print(f"\n[局域网模式]")
        print(f"  手机请访问: {url}")
        print(f"  配对码: {pair_code}")
        print()
        print_qr_code(f"{url}?code={pair_code}")

        if tray:
            tray.update_pair_code(pair_code, info=f"手机访问: {url}")

        # Open browser dashboard
        if enable_browser:
            dashboard_url = f"http://127.0.0.1:{local_port}/dashboard"
            webbrowser.open(dashboard_url)
            if tray:
                tray.set_dashboard_url(dashboard_url)

    else:
        # No LAN mode - still start a minimal server for dashboard
        from aiohttp import web as aio_web
        from client.server import (
            handle_dashboard,
            handle_dashboard_ws,
            handle_qr,
        )

        app = aio_web.Application()
        app["on_text"] = type_text
        app["lan_disabled"] = True
        app["relay_disabled"] = not enable_relay
        app["lan_pair_code"] = ""
        app["lan_pair_code_ts"] = 0
        app["lan_paired_ws"] = None
        app["lan_url"] = ""
        app["relay_pair_code"] = ""
        app["relay_url"] = ""
        app["relay_connected"] = False
        app["relay_paired"] = False
        app["dashboard_ws_set"] = set()
        app["history"] = history_adapter
        app.router.add_get("/dashboard", handle_dashboard)
        app.router.add_get("/dashboard-ws", handle_dashboard_ws)
        app.router.add_get("/qr", handle_qr)

        runner = aio_web.AppRunner(app)
        await runner.setup()
        site = aio_web.TCPSite(runner, "127.0.0.1", local_port)
        await site.start()
        logger.info("Dashboard server started on 127.0.0.1:%d", local_port)

        if enable_browser:
            dashboard_url = f"http://127.0.0.1:{local_port}/dashboard"
            webbrowser.open(dashboard_url)
            if tray:
                tray.set_dashboard_url(dashboard_url)

    # Start relay mode
    relay_client = None
    if enable_relay:
        print(f"\n[中转模式]")
        print(f"  服务器: {relay_url}")
        relay_client = RelayClient(relay_url, type_text, app=app)

        if app:
            app["relay_url"] = relay_url.replace("/relay", "").replace("wss://", "https://").replace("ws://", "http://")
            app["relay_connected"] = False
            app["relay_paired"] = False

        async def start_relay():
            code = await relay_client.start()
            if code:
                display_url = relay_url.replace("/relay", "").replace("wss://", "https://").replace("ws://", "http://")
                print(f"  配对码: {code}")
                print(f"  手机请访问: {display_url}?code={code}")
                if tray:
                    tray.update_pair_code(code, info=f"手机访问: {display_url}")

        asyncio.create_task(start_relay())

    print("\n请将光标放在要输入文字的位置")
    if not tray:
        print("按 Ctrl+C 退出\n")
    else:
        print("右键托盘图标退出\n")

    try:
        await exit_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass

    print("\n正在退出...")
    if relay_client:
        await relay_client.stop()
    if tray:
        tray.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"\n程序出错: {e}", file=sys.stderr)
        traceback.print_exc()
        if not getattr(sys, 'frozen', False):
            print("\n按回车键退出...", file=sys.stderr)
            try:
                input()
            except Exception:
                pass
