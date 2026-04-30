import asyncio
import logging
import os
import sqlite3
import sys
import time

logger = logging.getLogger("voice-type")

if getattr(sys, "frozen", False):
    DB_PATH = os.path.join(os.path.dirname(sys.executable), "history.db")
else:
    DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "history.db")


def _init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS text_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL NOT NULL,
            text TEXT NOT NULL,
            action TEXT NOT NULL DEFAULT 'paste',
            source TEXT NOT NULL DEFAULT 'lan',
            msg_id TEXT
        )"""
    )
    conn.commit()
    conn.close()


def _add_entry(text: str, action: str = "paste", source: str = "lan", msg_id: str = ""):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO text_history (timestamp, text, action, source, msg_id) VALUES (?, ?, ?, ?, ?)",
        (time.time(), text, action, source, msg_id),
    )
    conn.commit()
    # Keep only last 200 entries to prevent unbounded growth
    conn.execute("DELETE FROM text_history WHERE id NOT IN (SELECT id FROM text_history ORDER BY id DESC LIMIT 200)")
    conn.commit()
    conn.close()


def _get_recent(limit: int = 20):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, timestamp, text, action, source FROM text_history ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return [
        {
            "id": r["id"],
            "time": time.strftime("%H:%M:%S", time.localtime(r["timestamp"])),
            "text": r["text"],
            "action": r["action"],
            "source": r["source"],
        }
        for r in rows
    ]


def _clear():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM text_history")
    conn.commit()
    conn.close()


# Init on import
try:
    _init_db()
except Exception as e:
    logger.warning("Failed to init history db: %s", e)


async def add_entry(text: str, action: str = "paste", source: str = "lan", msg_id: str = ""):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, _add_entry, text, action, source, msg_id)
    except Exception as e:
        logger.error("history add_entry error: %s", e)


async def get_recent(limit: int = 20):
    loop = asyncio.get_event_loop()
    try:
        return await loop.run_in_executor(None, _get_recent, limit)
    except Exception as e:
        logger.error("history get_recent error: %s", e)
        return []


async def clear():
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, _clear)
    except Exception as e:
        logger.error("history clear error: %s", e)
