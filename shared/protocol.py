import json
import random
import uuid


class MsgType:
    # Client -> Server
    REGISTER = "register"
    PAIR = "pair"
    TEXT = "text"
    PING = "ping"

    # Server -> Client
    REGISTERED = "registered"
    PAIRED = "paired"
    RELAY = "relay"
    ACK = "ack"
    ERROR = "error"
    PONG = "pong"


# Action types for text messages
class SendAction:
    PASTE = "paste"       # Just paste text at cursor
    ENTER = "enter"       # Paste text then press Enter


# Remove confusing chars: O/0, I/1/L
PAIR_CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
PAIR_CODE_LENGTH = 6
PAIR_CODE_TTL = 300  # 5 minutes


def make_msg(msg_type: str, **kwargs) -> str:
    msg = {"type": msg_type, "id": uuid.uuid4().hex[:8], **kwargs}
    return json.dumps(msg, ensure_ascii=False)


def parse_msg(data: str) -> dict:
    return json.loads(data)


def generate_pair_code() -> str:
    return "".join(random.choices(PAIR_CODE_CHARS, k=PAIR_CODE_LENGTH))
