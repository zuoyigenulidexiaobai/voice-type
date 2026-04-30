# Voice Type

手机语音/文字输入，电脑光标处出字。

在手机上打字或语音输入，文字实时出现在电脑光标所在位置。支持中文、英文等任意语言输入。

## 工作原理

手机通过 WebSocket 连接到电脑端，发送文字内容，电脑端通过剪贴板粘贴的方式将文字输入到光标所在位置。

支持两种连接模式，可同时运行：

- **局域网直连** — 手机和电脑在同一网络，延迟最低
- **服务器中转** — 通过公网中转服务器连接，不受网络限制

## 快速开始

### 方式一：下载 exe（推荐）

1. 下载 `voice-type.exe` 和 `config.json`，放在同一目录
2. 双击 `voice-type.exe` 启动
3. 手机浏览器打开配对页面，输入电脑上显示的配对码
4. 配对成功后，在手机上输入文字，电脑光标处即出字

### 方式二：源码运行

```bash
# 安装依赖
pip install -r requirements.txt

# 启动客户端（同时启用局域网 + 中转模式）
python client/main.py

# 仅局域网模式
python client/main.py --no-relay

# 仅中转模式
python client/main.py --no-local

# 指定中转服务器
python client/main.py --server wss://your-server.com/relay

# 自定义局域网端口
python client/main.py --port 9000
```

## 项目结构

```
client/
  main.py           # 客户端入口，启动局域网和中转两种模式
  server.py         # 局域网 HTTP + WebSocket 服务
  relay_client.py   # 中转模式 WebSocket 客户端
  typer.py          # 文字输入（剪贴板粘贴方式）
  tray.py           # 系统托盘图标
  history.py        # 输入历史记录
  static/
    index.html      # 手机端配对 + 输入页面（局域网模式）
    dashboard.html   # 电脑端仪表盘页面

server/
  relay_server.py   # 中转服务器
  static/
    index.html      # 手机端配对页面（中转模式）

shared/
  protocol.py       # 通信协议定义（客户端和服务器共用）
```

## 通信协议

所有消息为 JSON 格式，包含自动生成的 `id` 字段。

| 消息类型 | 方向 | 用途 |
|---------|------|------|
| `register` | 客户端→服务器 | 电脑请求配对码（中转模式） |
| `pair` | 客户端→服务器 | 手机提交配对码 |
| `text` | 客户端→服务器 | 手机发送文字 |
| `registered` | 服务器→客户端 | 注册确认，返回配对码 |
| `paired` | 服务器→客户端 | 配对成功 |
| `relay` | 服务器→客户端 | 中转服务器转发文字到电脑 |
| `ack` | 服务器→客户端 | 文字输入成功确认 |
| `error` | 服务器→客户端 | 错误通知 |
| `ping`/`pong` | 双向 | 心跳保活 |

## 配置文件

`config.json`（放在 exe 同目录或项目根目录）：

```json
{
    "relay_server": "ws://your-server:8766/relay",
    "local_port": 8765
}
```

命令行参数优先级高于配置文件。

## 部署中转服务器

```bash
# 安装依赖
pip install -r server/requirements.txt

# 直接运行
python server/relay_server.py

# Docker 部署
docker compose up -d
```

中转服务器监听 `0.0.0.0:8766`。

## 打包 exe

```bash
# Windows
pyinstaller voice-type.spec --clean --noconfirm

# 输出: dist/voice-type.exe
```

## 技术栈

- Python 3.7+
- aiohttp（HTTP + WebSocket 服务）
- pyautogui / pyperclip（剪贴板粘贴输入）
- pystray（系统托盘）
- qrcode（二维码生成）

## License

MIT
