import threading
import time
import logging
from collections import deque

import pyautogui
import pyperclip

pyautogui.FAILSAFE = True

logger = logging.getLogger("voice-type")

_lock = threading.Lock()
_recent_ids = deque(maxlen=10)
_CLIPBOARD_RETRY = 3
_CLIPBOARD_RETRY_INTERVAL = 0.05


def _safe_paste() -> str:
    try:
        return pyperclip.paste() or ""
    except Exception:
        return ""


def _safe_copy(text: str) -> bool:
    for i in range(_CLIPBOARD_RETRY):
        try:
            pyperclip.copy(text)
            # Verify clipboard content matches
            if pyperclip.paste() == text:
                return True
        except Exception:
            pass
        time.sleep(_CLIPBOARD_RETRY_INTERVAL)
    return False


def _is_duplicate(msg_id: str) -> bool:
    if not msg_id:
        return False
    return msg_id in _recent_ids


def type_text(text: str, msg_id: str = "", action: str = "paste") -> bool:
    if not text:
        return False

    if _is_duplicate(msg_id):
        return True

    if not _lock.acquire(timeout=5):
        logger.error("type_text lock timeout, previous operation stuck")
        return False

    try:
        old = _safe_paste()

        if not _safe_copy(text):
            logger.error("Failed to write text to clipboard after %d retries", _CLIPBOARD_RETRY)
            _safe_copy(old)
            return False

        time.sleep(0.03)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.05)

        if action == "enter":
            pyautogui.press("enter")
            time.sleep(0.03)

        if not _safe_copy(old):
            logger.warning("Failed to restore clipboard content")

        if msg_id:
            _recent_ids.append(msg_id)

        return True
    except Exception as e:
        logger.error("type_text exception: %s", e)
        return False
    finally:
        _lock.release()
