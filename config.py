"""Shared startup validation and private file storage."""

import os
import re
import struct
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from telethon.sessions import StringSession

load_dotenv()
DATA_DIR = Path(os.getenv("DATA_DIR") or ".")
SESSION_FILE = DATA_DIR / "userbot.session"


class ConfigError(ValueError):
    pass


def positive_id(key, maximum):
    value = os.getenv(key, "").strip()
    if not re.fullmatch(r"[0-9]{1,19}", value) or not 0 < int(value) <= maximum:
        raise ConfigError(f"Set {key} to a positive numeric ID.")
    return int(value)


def credentials():
    api_id = positive_id("API_ID", 2**31 - 1)
    api_hash = os.getenv("API_HASH", "").strip()
    if not re.fullmatch("[a-fA-F0-9]{32}", api_hash):
        raise ConfigError("Set API_HASH to your 32-character Telegram API hash.")
    return api_id, api_hash


def owner_id():
    if os.getenv("OWNER_ID", "").strip():
        return positive_id("OWNER_ID", 2**63 - 1)
    return None


def read_session():
    value = os.getenv("SESSION_STRING", "").strip()
    source = "SESSION_STRING"
    if not value:
        if not SESSION_FILE.exists():
            return None
        source = str(SESSION_FILE)
        value = SESSION_FILE.read_text(encoding="utf-8").strip()
    try:
        session = StringSession(value)
        if session.auth_key and session.save() == value:
            return session
    except (ValueError, struct.error):
        pass
    raise ConfigError(f"Invalid {source}. Replace it or remove it to pair again.")


def write_private(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as tmp:
        try:
            tmp.write(text)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
