import ctypes
import logging
import subprocess
import sys
import threading
import webbrowser

from PIL import Image, ImageDraw, ImageFont

import pystray

logger = logging.getLogger("voice-type")


def _create_icon_image() -> Image.Image:
    size = 64
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    dc = ImageDraw.Draw(img)
    dc.ellipse((4, 4, size - 4, size - 4), fill=(76, 175, 80))
    try:
        font = ImageFont.truetype("arial.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    dc.text((size // 2, size // 2), "VT", fill=(255, 255, 255), font=font, anchor="mm")
    return img


def _show_notification(title: str, message: str):
    """Show a Windows notification, Win10/Win11 compatible, no extra deps."""
    if sys.platform != "win32":
        logger.info("%s: %s", title, message)
        return

    # Method 1: PowerShell with BurntToast (best looking, needs module install)
    # Method 2: PowerShell with Windows.Forms (always available, old-style balloon)
    # Method 3: ctypes MessageBox fallback (ugly but guaranteed)

    try:
        # Try Windows.Forms balloon notification — works on Win10 & Win11
        # Escape quotes for PowerShell
        t = title.replace('"', '`"')
        m = message.replace('"', '`"').replace("\n", "`n")
        ps_script = (
            'Add-Type -AssemblyName System.Windows.Forms;'
            '$n = New-Object System.Windows.Forms.NotifyIcon;'
            '$n.Icon = [System.Drawing.SystemIcons]::Information;'
            '$n.BalloonTipTitle = "' + t + '";'
            '$n.BalloonTipText = "' + m + '";'
            '$n.Visible = True;'
            '$n.ShowBalloonTip(10000);'
            'Start-Sleep -Seconds 10;'
            '$n.Dispose()'
        )
        subprocess.run(
            ["powershell", "-Command", ps_script],
            capture_output=True, timeout=15,
        )
        return
    except Exception:
        pass

    # Fallback: Win32 MessageBox (blocking, but guaranteed to show)
    try:
        user32 = ctypes.windll.user32
        MB_OK = 0x00000000
        MB_ICONINFORMATION = 0x00000040
        MB_SYSTEMMODAL = 0x00001000
        # Run in thread so it doesn't block the main loop
        def _msgbox():
            user32.MessageBoxW(
                0, message, title,
                MB_OK | MB_ICONINFORMATION | MB_SYSTEMMODAL,
            )
        threading.Thread(target=_msgbox, daemon=True).start()
    except Exception as e:
        logger.warning("Notification failed: %s", e)


class TrayIcon:
    def __init__(self, on_quit, pair_code_info=""):
        self._on_quit = on_quit
        self._pair_code = ""
        self._pair_code_info = pair_code_info
        self._dashboard_url = ""
        self._icon = None
        self._thread = None

    def set_dashboard_url(self, url: str):
        self._dashboard_url = url

    def update_pair_code(self, code: str, info: str = ""):
        self._pair_code = code
        self._pair_code_info = info or self._pair_code_info
        if self._icon:
            self._icon.title = f"Voice Type - 配对码: {code}"
        _show_notification("Voice Type 配对码", f"配对码: {code}\n{self._pair_code_info}")

    def update_status(self, text: str):
        if self._icon:
            self._icon.title = f"Voice Type - {text}"

    def start(self):
        menu = pystray.Menu(
            pystray.MenuItem("显示配对码", self._show_code),
            pystray.MenuItem("退出", self._quit),
        )
        self._icon = pystray.Icon(
            "voice-type",
            icon=_create_icon_image(),
            title="Voice Type - 启动中...",
            menu=menu,
        )
        self._thread = threading.Thread(target=self._icon.run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._icon:
            self._icon.stop()

    def _show_code(self, icon, item):
        if self._pair_code:
            _show_notification("Voice Type 配对码", f"配对码: {self._pair_code}\n{self._pair_code_info}")
        else:
            _show_notification("Voice Type", "尚未获取配对码")

    def _quit(self, icon, item):
        icon.stop()
        if self._on_quit:
            self._on_quit()