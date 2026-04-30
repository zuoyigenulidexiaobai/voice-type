# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Voice Type — 手机语音/文字输入，电脑光标处出字。支持局域网直连和服务器中转两种模式，1对1配对。

## Commands

```bash
# Install dependencies (client)
pip install -r requirements.txt

# Install dependencies (relay server)
pip install -r server/requirements.txt

# Run client (both LAN + relay modes)
python client/main.py

# Run client with options
python client/main.py --server wss://example.com/relay  # specify relay server
python client/main.py --no-relay                        # LAN only
python client/main.py --no-local                        # relay only
python client/main.py --port 9000                       # custom LAN port

# Run relay server (on Linux server)
python server/relay_server.py

# Deploy relay server with Docker
scp -r server/ shared/ Dockerfile docker-compose.yml .dockerignore root@SERVER:/opt/voice-type/
ssh root@SERVER 'cd /opt/voice-type && docker compose up -d'

# Package as exe (must kill running voice-type.exe first!)
taskkill //F //IM voice-type.exe 2>/dev/null; pyinstaller voice-type.spec --clean --noconfirm
# Or use build.bat (Windows)

# Build output: dist/voice-type.exe
```

No test framework is set up. Verification is manual end-to-end testing.

## Architecture

Three runtime components sharing `shared/protocol.py`:

```
client/main.py  ─┬─> client/server.py      ──> shared/protocol.py
                 ├─> client/relay_client.py ──> shared/protocol.py
                 └─> client/typer.py

server/relay_server.py ──> shared/protocol.py

client/static/index.html  (served by client/server.py in LAN mode)
server/static/index.html  (served by relay_server.py in relay mode — phone pairing page)
server/downloads/         (exe + config template for download)
```

**Dual-mode design**: Both modes run simultaneously. `main.py` starts the LAN server and relay client as independent asyncio tasks, both sharing the same `on_text` callback (`type_text`). Message deduplication in `typer.py` (deque of last 10 msg IDs) prevents double-input if a message arrives through both channels.

### LAN Mode Flow
1. PC starts local HTTP+WS server on `0.0.0.0:8765`, generates pair code
2. Phone scans QR code (`http://{IP}:8765?code={CODE}`) or enters URL manually
3. Phone sends `PAIR` message with code → server validates → sends `PAIRED`
4. Only the paired phone can send `TEXT` messages → server calls `type_text()` → text appears at cursor

### Relay Mode Flow
1. PC connects to relay server (`wss://host:8766/relay`), sends `REGISTER`, gets pair code
2. Phone connects to relay server, sends `PAIR` with code → relay server links both WS connections
3. Phone sends `TEXT` → relay server forwards as `RELAY` to PC → PC calls `type_text()`

### Key Design Decisions
- **Clipboard paste method** (`typer.py`): Save clipboard → write text → Ctrl+V → restore clipboard. Chosen over `pyautogui.write()` and `keyboard.write()` for reliable Chinese input support.
- **Pair code**: 6 chars from `ABCDEFGHJKMNPQRSTUVWXYZ23456789` (no O/0/I/1/L), 5-minute TTL.
- **LAN pairing state** stored in aiohttp `app` dict (not module globals), following aiohttp patterns.
- **Relay pairing state** stored in module-level dicts (`connections`, `pair_codes`), suitable for single-process server.
- **1v1 enforcement**: Both modes allow only one paired phone. Second phone gets ERROR "已有设备配对".
- **Relay server serves phone page**: `server/static/index.html` is served at `/` for phone pairing in relay mode.
- **File download**: `server/downloads/` hosts `voice-type.exe` and `config.json` template, accessible via `/download/{filename}`.
- **PyInstaller packaging**: `voice-type.spec` configures onefile build. Path references (`CONFIG_FILE`, `STATIC_DIR`) use `sys.frozen`/`sys._MEIPASS` to work both in dev and after packaging.

## Protocol (shared/protocol.py)

All messages are JSON with an auto-generated `id` field. Message types:

| Type | Direction | Purpose |
|------|-----------|---------|
| `register` | Client→Server | Computer requests pair code (relay mode only) |
| `pair` | Client→Server | Phone submits pair code |
| `text` | Client→Server | Phone sends text content |
| `ping`/`pong` | Both | Heartbeat |
| `registered` | Server→Client | Registration confirmed with pair_code |
| `paired` | Server→Client | Pairing confirmed |
| `relay` | Server→Client | Relay server forwards text to computer |
| `ack` | Server→Client | Text typed successfully |
| `error` | Server→Client | Error notification |

## Configuration

`config.json` (gitignored, at project root):
```json
{
    "relay_server": "wss://example.com/relay",
    "local_port": 8765
}
```

CLI args override config file values. If neither provides a relay URL, relay mode is disabled silently.

When running from a packaged exe, `config.json` is looked up next to the executable (not in the project root).

## Deployment

Relay server deployed on `49.232.193.126:8766` (bushu user, no sudo/docker access).

### Server Management
```bash
# View logs
cat /home/bushu/voice-type/relay.log

# Restart service
pkill -f relay_server.py
cd /home/bushu/voice-type && nohup python3 -u server/relay_server.py > relay.log 2>&1 &

# Update files (from local)
scp server/relay_server.py bushu@49.232.193.126:/home/bushu/voice-type/server/
scp shared/protocol.py bushu@49.232.193.126:/home/bushu/voice-type/shared/
scp server/static/index.html bushu@49.232.193.126:/home/bushu/voice-type/server/static/
```

### Download Links
| File | URL |
|------|-----|
| PC client exe | `http://49.232.193.126:8766/download/voice-type.exe` |
| Config template | `http://49.232.193.126:8766/download/config.json` |
| Phone pairing | `http://49.232.193.126:8766/` |

### Usage
1. Download `voice-type.exe` and `config.json`, put them in the same directory
2. Double-click `voice-type.exe` to start
3. Open `http://49.232.193.126:8766/` on phone, enter the pair code shown on PC
4. Done — type on phone, text appears at PC cursor