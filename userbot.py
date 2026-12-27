"""ABDUL MD [dock] userbot — fancy menu, autoview, delspam, fixed yt-dlp play."""

import asyncio
import base64
import io
import json
import logging
import os
import shutil
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from telethon import errors, events, utils
from telethon.errors import FloodWaitError, RPCError

from config import DATA_DIR, write_private

COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "cookies.txt")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()
SIM_API_URL = os.getenv("SIM_API_URL", "").strip()

SETTINGS_FILE = DATA_DIR / "settings.json"
logger = logging.getLogger(__name__)

MESSAGE_ERRORS = (RPCError, OSError, ValueError, TypeError, RuntimeError)

STALE_MEDIA = (
    errors.FileReferenceEmptyError,
    errors.FileReferenceExpiredError,
    errors.FileReferenceInvalidError,
    errors.FilerefUpgradeNeededError,
    errors.MediaEmptyError,
)
MENU_REFS = {}
SONG_REFS = OrderedDict()
SONG_CACHE_SECONDS = 300
SONG_CACHE_LIMIT = 32
SETTINGS_LOCK = asyncio.Lock()

AUTOVIEW = {}
DELSPAM = {}
# Chat IDs hold individual overrides. In global mode "global" holds the
# Saved Messages peer ID, which must never be treated as an incoming source.
AUTODEL = {}
DELETION_CACHE = OrderedDict()
AUTODEL_LIMIT = 1000
AUTODEL_SECONDS = 24 * 60 * 60

DEFAULT_SETTINGS = {
    "name": "ABDUL MD [dock]",
    "bio": "Owner: @dockworldwide",
    "pic_b64": "",
    "music_b64": "",
    "music_name": "menu_music.mp3",
}


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("Expected an object")
        return {
            k: data[k] if isinstance(data.get(k), str) else default
            for k, default in DEFAULT_SETTINGS.items()
        }
    except FileNotFoundError:
        return DEFAULT_SETTINGS.copy()
    except (OSError, TypeError, ValueError):
        logger.warning("Cannot read settings. Using defaults.")
        return DEFAULT_SETTINGS.copy()


SETTINGS = load_settings()


def _save_settings(updated):
    write_private(SETTINGS_FILE, json.dumps(updated))


async def update_settings(event, success, **changes):
    try:
        # Keep writes ordered even when a large branding file takes time to save.
        async with SETTINGS_LOCK:
            updated = {**SETTINGS, **changes}
            write = asyncio.create_task(asyncio.to_thread(_save_settings, updated))
            try:
                await asyncio.shield(write)
            finally:
                # A cancelled handler must not leave a thread overwriting newer settings.
                await write
                SETTINGS.update(changes)
                for key in changes:
                    MENU_REFS.pop(key, None)
    except OSError:
        logger.error("Could not write settings in DATA_DIR")
        return await safe_reply(
            event, "Settings not saved. Check DATA_DIR permissions."
        )
    await safe_reply(event, success)


_BOLD_MAP = {
    **{chr(65 + i): chr(0x1D400 + i) for i in range(26)},
    **{chr(97 + i): chr(0x1D41A + i) for i in range(26)},
    **{str(i): chr(0x1D7CE + i) for i in range(10)},
}


def fancy(text: str) -> str:
    return "".join(_BOLD_MAP.get(c, c) for c in text)


def _buf_name(reply):
    mime = ""
    if getattr(reply, "document", None):
        mime = reply.document.mime_type or ""
    if getattr(reply, "photo", None) or mime.startswith("image"):
        return "photo.jpg"
    if mime.startswith("video"):
        return "video.mp4"
    if mime.startswith("audio"):
        return "audio.mp3"
    return "file.bin"


async def safe_reply(event, text, **kwargs):
    for attempt in range(3):
        try:
            return await event.reply(text, **kwargs)
        except FloodWaitError as e:
            if attempt == 2 or e.seconds > 30:
                return None
            await asyncio.sleep(e.seconds + 1)
        except MESSAGE_ERRORS:
            logger.exception("reply failed")
            return None
    return None


# ================= BRANDED MENU =================
def menu_text():
    name = fancy(SETTINGS.get("name", "ABDUL MD [dock]"))
    bio = SETTINGS.get("bio", "Owner: @dockworldwide")
    return (
        f"✨ {name} ✨\n"
        f"⚡ {bio}\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "╭─『 🏠 MAIN 』\n"
        "│ ◦ .menu — Show menu\n"
        "│ ◦ .ping — Speed check\n"
        "│ ◦ .pin — Pin replied msg\n"
        "│ ◦ .owner — Owner info\n"
        "╰────────────\n\n"
        "╭─『 🛠 TOOLS 』\n"
        "│ ◦ .vv — View-once grabber\n"
        "│ ◦ .autoview [on/off] — Status or toggle\n"
        "│ ◦ .autodel on/off — Use in Saved Messages for all chats\n"
        "│ ◦ .play <song> — YT → MP3\n"
        "│ ◦ .sim <number> — SIM lookup\n"
        "│ ◦ .delspam on/off — Auto delete\n"
        "│ ◦ .delspam (reply) — Delete msg\n"
        "╰────────────\n\n"
        "╭─『 🎨 BRANDING 』\n"
        "│ ◦ .botname <text>\n"
        "│ ◦ .botbio <text>\n"
        "│ ◦ .botpic (reply photo)\n"
        "│ ◦ .botmusic (reply audio)\n"
        "╰────────────\n\n"
        "💎 Prefix : .\n"
        "👑 @dockworldwide"
    )


def media_reference(message):
    """Keep only the Telegram file reference, never the entire sent message."""
    media = getattr(message, "media", None)
    if media is not None:
        try:
            return utils.get_input_media(media)
        except (TypeError, ValueError):
            return None
    return None


def _menu_file(encoded, name):
    buf = io.BytesIO(base64.b64decode(encoded))
    buf.name = name
    return buf


async def send_menu_attachment(event, key, name, caption=None):
    encoded = SETTINGS.get(key)
    if not encoded:
        return
    ref = MENU_REFS.get(key)
    if ref is not None:
        try:
            await event.client.send_file(event.chat_id, ref, caption=caption)
            return
        except STALE_MEDIA:
            MENU_REFS.pop(key, None)
    buf = await asyncio.to_thread(_menu_file, encoded, name)
    if SETTINGS.get(key) is not encoded:
        if key == "pic_b64" and caption:
            await safe_reply(event, caption)
        return
    sent = await event.client.send_file(event.chat_id, buf, caption=caption)
    ref = media_reference(sent)
    if ref is not None and SETTINGS.get(key) is encoded:
        MENU_REFS[key] = ref


@events.register(events.NewMessage(pattern=r"^\.menu$", outgoing=True))
async def menu(event):
    text = menu_text()
    # A cached photo can carry the menu in a single request. On cold starts
    # show commands before waiting for the first image upload.
    captioned = "pic_b64" in MENU_REFS and len(text.encode("utf-16-le")) <= 2048
    try:
        if captioned:
            await send_menu_attachment(event, "pic_b64", "menu_pic.jpg", text)
        elif SETTINGS.get("pic_b64"):
            await asyncio.gather(
                safe_reply(event, text),
                send_menu_attachment(event, "pic_b64", "menu_pic.jpg"),
            )
        else:
            await safe_reply(event, text)
    except MESSAGE_ERRORS:
        logger.exception("menu pic send failed")
        if captioned:
            await safe_reply(event, text)
    if SETTINGS.get("music_b64"):
        try:
            await send_menu_attachment(
                event,
                "music_b64",
                SETTINGS["music_name"],
                f"🎵 {fancy(SETTINGS['name'])} — Menu Audio",
            )
        except MESSAGE_ERRORS:
            logger.exception("menu music send failed")


# ================= OWNER =================
@events.register(events.NewMessage(pattern=r"^\.owner$", outgoing=True))
async def owner_cmd(event):
    await safe_reply(
        event,
        "👑 ABDUL MD [dock]\nOwner: @dockworldwide\nChannel: https://t.me/dockworldwide",
    )


# ================= SIM LOOKUP =================
def _sim_fetch(number):
    import requests

    return requests.get(f"{SIM_API_URL}?number={number}", timeout=10)


@events.register(events.NewMessage(pattern=r"^\.sim(?:\s+(.+))?$", outgoing=True))
async def sim(event):
    raw = (event.pattern_match.group(1) or "").strip()
    if not raw:
        return await safe_reply(event, "Usage: .sim 923114257759")
    number = "".join(ch for ch in raw if ch.isdigit())
    if len(number) < 10:
        return await safe_reply(event, f"Invalid number: {number}")

    if not SIM_API_URL:
        return await safe_reply(event, "SIM_API_URL not set in .env")

    msg = await safe_reply(event, f"🔍 Searching: {number}...")

    try:
        response = await asyncio.to_thread(_sim_fetch, number)
    except Exception as exc:
        logger.warning("SIM fetch failed (%s)", type(exc).__name__)
        return await play_status(event, msg, "Timeout or network error.")

    if response.status_code != 200:
        return await play_status(event, msg, f"API error: {response.status_code}")

    try:
        data = response.json()
    except ValueError:
        return await play_status(event, msg, "Bad API response.")

    records = []
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        for key in ("detail", "records", "data"):
            if isinstance(data.get(key), list):
                records = data[key]
                break

    if not records:
        return await play_status(event, msg, f"No records for {number}")

    lines = [f"✅ RESULTS — {number}", f"Records: {len(records)}", "━" * 24, ""]
    for i, r in enumerate(records, 1):
        lines.append(f"#{i} {r.get('name', r.get('owner', 'N/A'))}")
        lines.append(f"   Number: {r.get('mobile', r.get('number', 'N/A'))}")
        lines.append(
            f"   CNIC: {r.get('cNIC', r.get('cnic', r.get('idcard', 'N/A')))}"
        )
        lines.append(f"   Address: {r.get('address', r.get('location', 'N/A'))}")
        if i < len(records):
            lines.append("")
    await play_status(event, msg, "\n".join(lines))


# ================= BRANDING =================
@events.register(events.NewMessage(pattern=r"^\.botname\s+(.+)$", outgoing=True))
async def botname(event):
    new_name = event.pattern_match.group(1).strip()
    if not 1 <= len(new_name) <= 64:
        return await safe_reply(event, "Use 1–64 characters for the name.")
    await update_settings(event, f"Bot name set to: {new_name}", name=new_name)


@events.register(events.NewMessage(pattern=r"^\.botbio\s+(.+)$", outgoing=True))
async def botbio(event):
    bio = event.pattern_match.group(1).strip()
    if not 1 <= len(bio) <= 256:
        return await safe_reply(event, "Use 1–256 characters for the bio.")
    await update_settings(event, f"Bot bio set to: {bio}", bio=bio)


@events.register(events.NewMessage(pattern=r"^\.botpic$", outgoing=True))
async def botpic(event):
    await save_brand_media(event, "image")


@events.register(events.NewMessage(pattern=r"^\.botpic\s+clear$", outgoing=True))
async def botpic_clear(event):
    await update_settings(event, "Menu picture cleared.", pic_b64="")


@events.register(events.NewMessage(pattern=r"^\.botmusic$", outgoing=True))
async def botmusic(event):
    await save_brand_media(event, "audio")


@events.register(events.NewMessage(pattern=r"^\.botmusic\s+clear$", outgoing=True))
async def botmusic_clear(event):
    await update_settings(
        event, "Menu MP3 cleared.", music_b64="", music_name="menu_music.mp3"
    )


async def save_brand_media(event, kind):
    reply = await event.get_reply_message()
    media = reply.file if reply else None
    if not media or not (media.mime_type or "").startswith(kind + "/"):
        return await safe_reply(event, f"Reply to an {kind} file.")
    limit = 10 * 1024 * 1024
    if (media.size or 0) > limit:
        return await safe_reply(event, "Use a file up to 10 MiB.")
    try:
        data = await event.client.download_media(reply.media, file=bytes)
    except MESSAGE_ERRORS:
        logger.warning("Brand media download failed")
        return await safe_reply(event, "Download failed.")
    if not data or len(data) > limit:
        return await safe_reply(event, "Use a nonempty file up to 10 MiB.")
    encoded = (await asyncio.to_thread(base64.b64encode, data)).decode("ascii")
    if kind == "image":
        await update_settings(event, "Menu picture saved.", pic_b64=encoded)
    else:
        name = "menu_music" + (media.ext or ".mp3")
        await update_settings(
            event, "Menu audio saved.", music_b64=encoded, music_name=name
        )


# ================= PING / PIN =================
@events.register(events.NewMessage(pattern=r"^\.ping$", outgoing=True))
async def ping(event):
    start = time.monotonic()
    msg = await safe_reply(event, "Pong!")
    if not msg:
        return
    ms = int((time.monotonic() - start) * 1000)
    try:
        await msg.edit(f"Pong! {ms}ms")
    except MESSAGE_ERRORS:
        await safe_reply(event, f"Pong! {ms}ms")


@events.register(events.NewMessage(pattern=r"^\.pin$", outgoing=True))
async def pin(event):
    reply_id = event.reply_to_msg_id
    peer = getattr(event.reply_to, "reply_to_peer_id", None)
    if not reply_id or (peer is not None and utils.get_peer_id(peer) != event.chat_id):
        return await safe_reply(event, "Reply to a message in this chat with .pin")
    try:
        await event.client.pin_message(event.chat_id, reply_id)
        await safe_reply(event, "Pinned.")
    except MESSAGE_ERRORS:
        await safe_reply(event, "Cannot pin this message. Check pin permissions.")


# ================= .VV =================
def media_issue(message):
    if not message or not message.media:
        return "Media missing or expired."
    if getattr(message, "noforwards", False):
        return "This media is protected."
    if not getattr(message.media, "ttl_seconds", None):
        return "Reply to a view-once photo or video."
    if not (message.photo or message.document):
        return "Media missing or expired."
    return None


@events.register(events.NewMessage(pattern=r"(?i)^\.vv\s*$", outgoing=True))
async def view_once(event):
    try:
        reply = await event.get_reply_message()
        if not reply:
            return await safe_reply(event, "Reply to view-once media with .vv")
        issue = media_issue(reply)
        if issue:
            return await safe_reply(event, issue)
        data = await event.client.download_media(reply.media, file=io.BytesIO())
        if not data or not data.getbuffer().nbytes:
            return await safe_reply(event, "Media unavailable or expired.")
        data.seek(0)
        data.name = _buf_name(reply)
        await event.client.send_file(
            event.chat_id,
            data,
            caption="Saved view-once",
            force_document=False,
            reply_to=reply.id,
        )
    except MESSAGE_ERRORS:
        await safe_reply(event, "Could not access or send this media.")


# ================= AUTOVIEW =================
def autoview_enabled(chat_id):
    return AUTOVIEW.get(chat_id, AUTOVIEW.get("global", False))


@events.register(
    events.NewMessage(
        pattern=r"(?i)^\.autoview(?:\s+(on|off|status))?\s*$", outgoing=True
    )
)
async def autoview(event):
    action = (event.pattern_match.group(1) or "status").lower()
    try:
        me = await event.client.get_me(input_peer=True)
    except MESSAGE_ERRORS:
        me = None
    if not me or event.chat_id is None:
        return await safe_reply(event, "Cannot identify the chat. No settings changed.")

    if event.chat_id == me.user_id:
        if action == "on":
            AUTOVIEW["global"] = True
        elif action == "off":
            AUTOVIEW.clear()
            return await safe_reply(event, "Autoview OFF for all chats.")
        if AUTOVIEW.get("global"):
            excluded = sum(not enabled for enabled in AUTOVIEW.values())
            text = f"Global Autoview ON → Saved Messages. Excluded chats: {excluded}."
        else:
            text = f"Global Autoview OFF. Enabled chats: {len(AUTOVIEW)}."
    else:
        if action == "on":
            AUTOVIEW[event.chat_id] = True
        elif action == "off":
            if AUTOVIEW.get("global"):
                AUTOVIEW[event.chat_id] = False
            else:
                AUTOVIEW.pop(event.chat_id, None)
        if autoview_enabled(event.chat_id):
            destination = "Saved Messages" if AUTOVIEW.get("global") else "this chat"
            text = f"Autoview ON → {destination}."
        else:
            text = "Autoview OFF for this chat."
    await safe_reply(event, text)


@events.register(events.NewMessage(incoming=True))
async def autoview_listener(event):
    if event.out or not autoview_enabled(event.chat_id) or media_issue(event):
        return
    is_global = AUTOVIEW.get("global", False)
    if is_global:
        target = "me"
        caption = f"Auto-saved view-once from chat {event.chat_id}"
    else:
        target = event.chat_id
        caption = "Auto-saved view-once"

    try:
        data = await event.client.download_media(event.media, file=io.BytesIO())
        if not data or not data.getbuffer().nbytes:
            return
        # A command may have disabled the chat or changed the destination mid-download.
        if not autoview_enabled(event.chat_id) or is_global != AUTOVIEW.get(
            "global", False
        ):
            return
        data.seek(0)
        data.name = _buf_name(event)
        await event.client.send_file(
            target,
            data,
            caption=caption,
            force_document=False,
        )
    except MESSAGE_ERRORS as exc:
        logger.warning("Autoview failed (%s)", type(exc).__name__)


# ================= AUTODEL =================
@dataclass
class CachedMessage:
    chat_id: int
    sender: str
    text: str
    attachment: object | None
    expiry: asyncio.TimerHandle


def forget_message(key):
    item = DELETION_CACHE.pop(key, None)
    if item:
        item.expiry.cancel()
    return item


def autodel_enabled(chat_id):
    saved = AUTODEL.get("global")
    if chat_id is None or chat_id == saved:
        return False
    return AUTODEL.get(chat_id, saved is not None)


def clear_autodel(chat_id=None):
    if chat_id is None:
        AUTODEL.clear()
    elif "global" in AUTODEL:
        AUTODEL[chat_id] = False
    else:
        AUTODEL.pop(chat_id, None)
    for key, item in list(DELETION_CACHE.items()):
        if chat_id is None or item.chat_id == chat_id:
            forget_message(key)


@events.register(
    events.NewMessage(
        pattern=r"(?i)^\.autodel(?:\s+(on|off|status))?\s*$",
        outgoing=True, forwards=False,
    )
)
async def autodel(event):
    action = (event.pattern_match.group(1) or "status").lower()
    chat_id = event.chat_id
    if chat_id is None:
        return await safe_reply(event, "Cannot identify this chat.")
    try:
        me = await event.client.get_me(input_peer=True)
    except MESSAGE_ERRORS:
        me = None
    if not me:
        return await safe_reply(event, "Cannot verify your account. No settings changed.")
    if chat_id == me.user_id:
        if action == "on":
            AUTODEL["global"] = chat_id
        elif action == "off":
            clear_autodel()
            return await safe_reply(event, "Autodel OFF for all chats. Cache cleared.")
        if "global" in AUTODEL:
            excluded = sum(value is False for value in AUTODEL.values())
            return await safe_reply(
                event,
                "Global Autodel ON for private chats and groups → Saved Messages. "
                f"Excluded chats: {excluded}. Send .autodel off here to stop everywhere.",
            )
        return await safe_reply(
            event,
            f"Global Autodel OFF. Chats with Autodel enabled: {len(AUTODEL)}. "
            "Send .autodel on here to enable all private chats and groups.",
        )
    if not (event.is_private or event.is_group):
        return await safe_reply(event, "Autodel supports private chats and groups.")
    if action == "on":
        if getattr(event.chat, "noforwards", False):
            return await safe_reply(event, "Autodel unavailable in protected chats.")
        AUTODEL[chat_id] = True
    elif action == "off":
        clear_autodel(chat_id)
    if autodel_enabled(chat_id):
        text = (
            "Autodel ON. Deleted incoming messages from this chat may be copied "
            "to my Saved Messages. Use .autodel off to stop."
        )
    else:
        text = "Autodel OFF for this chat. Use .autodel on to enable."
    await safe_reply(event, text)


@events.register(events.MessageEdited(incoming=True))
@events.register(events.NewMessage(incoming=True))
async def autodel_cache_listener(event):
    if event.out or not autodel_enabled(event.chat_id):
        return
    if not (event.is_private or event.is_group):
        return
    # Private and basic-group deletion updates contain only account-wide
    # message IDs. Channels and supergroups have their own ID namespaces.
    key = (event.chat_id if event.is_channel else None, event.id)
    previous = DELETION_CACHE.get(key)
    if isinstance(event, events.MessageEdited.Event) and previous is None:
        return
    if (
        event.noforwards
        or getattr(event.chat, "noforwards", False)
        or event.ttl_period
        or getattr(event.media, "ttl_seconds", None)
    ):
        forget_message(key)
        return
    text = event.raw_text or ""
    attachment = media_reference(event) if event.photo or event.document else None
    if not text and attachment is None:
        forget_message(key)
        return
    if previous:
        # Keep the original expiry when content changes.
        previous.text = text
        previous.attachment = attachment
        return
    expiry = asyncio.get_running_loop().call_later(AUTODEL_SECONDS, forget_message, key)
    name = " ".join(utils.get_display_name(event.sender).split())[:40]
    sender = str(event.sender_id or "unknown")
    if name:
        sender = f"{name} ({sender})"
    DELETION_CACHE[key] = CachedMessage(
        event.chat_id, sender, text, attachment, expiry
    )
    if len(DELETION_CACHE) > AUTODEL_LIMIT:
        forget_message(next(iter(DELETION_CACHE)))


@events.register(events.MessageDeleted())
async def autodel_deleted_listener(event):
    for message_id in event.deleted_ids:
        item = forget_message((event.chat_id, message_id))
        if not item or not autodel_enabled(item.chat_id):
            continue
        header = (
            f"🗑 Deleted message · Chat {item.chat_id} · "
            f"Sender {item.sender} · #{message_id}"
        )
        try:
            # Leave room for the header and two UTF-16 units per character.
            # Prefix every part so copied text cannot run an outgoing command.
            width = 3900 if item.text.isascii() else 1900
            for offset in range(0, max(1, len(item.text)), width):
                if not autodel_enabled(item.chat_id):
                    break
                part = item.text[offset : offset + width]
                saved = await event.client.send_message(
                    "me", f"{header}\n{part}".rstrip(),
                    parse_mode=None, link_preview=False,
                )
            if item.attachment is not None and autodel_enabled(item.chat_id):
                await event.client.send_file("me", item.attachment, reply_to=saved.id)
        except MESSAGE_ERRORS as exc:
            logger.warning("Autodel copy failed (%s)", type(exc).__name__)


# ================= DELSPAM =================
@events.register(events.NewMessage(pattern=r"^\.delspam\s+on$", outgoing=True))
async def delspam_on(event):
    DELSPAM[event.chat_id] = True
    await safe_reply(
        event, "Delspam ON — others' messages will be deleted until .delspam off."
    )


@events.register(events.NewMessage(pattern=r"^\.delspam\s+off$", outgoing=True))
async def delspam_off(event):
    DELSPAM.pop(event.chat_id, None)
    await safe_reply(event, "Delspam OFF.")


@events.register(events.NewMessage(pattern=r"^\.delspam$", outgoing=True))
async def delspam_reply(event):
    reply = await event.get_reply_message()
    if not reply:
        return await safe_reply(event, "Reply to a message with .delspam")
    try:
        await event.client.delete_messages(event.chat_id, [reply.id])
        await safe_reply(event, "Deleted for everyone.")
    except MESSAGE_ERRORS:
        await safe_reply(event, "Cannot delete this message. Check delete permissions.")


@events.register(events.NewMessage())
async def delspam_listener(event):
    if not DELSPAM.get(event.chat_id):
        return
    if event.out:
        return
    if event.text and event.text.startswith("."):
        return
    if not event.sender_id:
        return
    try:
        me = await event.client.get_me(input_peer=True)
        if not me or event.sender_id == me.user_id:
            return
        await event.client.delete_messages(event.chat_id, [event.id])
    except MESSAGE_ERRORS:
        logger.exception("delspam failed")


# ================= PLAY =================
class PlayError(Exception):
    """A playback failure with a message safe to display in a chat."""


def cookie_copy(directory):
    source = Path(COOKIES_FILE)
    if YT_COOKIES:
        content = YT_COOKIES.replace("\\n", "\n")
    elif source.is_file():
        content = source.read_text(encoding="utf-8")
    else:
        return None
    path = directory / "cookies.txt"
    write_private(path, content.rstrip() + "\n")
    return str(path)


def _yt_search_and_mp3(query, work_dir):
    import yt_dlp
    from yt_dlp.utils import YoutubeDLError

    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        raise PlayError("Install FFmpeg and ffprobe on the worker.")
    for use_cookies in (False, True):
        directory = Path(work_dir) / ("signed" if use_cookies else "public")
        directory.mkdir(mode=0o700)
        opts = {
            "outtmpl": str(directory / "audio.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bestaudio/best",
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 20,
            "js_runtimes": {"deno": {}, "node": {}},
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
        if use_cookies:
            opts["cookiefile"] = cookie_copy(directory)
            if not opts["cookiefile"]:
                break
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch1:{query}", download=True)
                entries = (info or {}).get("entries", [info]) or []
                entry = next((item for item in entries if item), None)
                if not entry:
                    raise PlayError("No matching song found.")
                title = entry.get("title") or query
            mp3 = directory / "audio.mp3"
            if not mp3.is_file() or not mp3.stat().st_size:
                raise PlayError("FFmpeg did not produce an MP3.")
            return title, str(mp3)
        except PlayError:
            raise
        except (YoutubeDLError, OSError, ValueError) as exc:
            logger.warning(
                "Download failed (cookies=%s, %s)", use_cookies, type(exc).__name__
            )
    raise PlayError("YouTube download failed. Check connectivity and cookies.")


async def play_status(event, msg, text):
    if msg:
        try:
            await msg.edit(text, parse_mode=None)
            return
        except MESSAGE_ERRORS:
            logger.debug("Could not edit playback status")
    await safe_reply(event, text, parse_mode=None)


async def send_song(event, file, caption):
    return await event.client.send_file(
        event.chat_id, file, caption=caption, reply_to=event.id, parse_mode=None
    )


async def replay_song(event, key):
    now = time.monotonic()
    while SONG_REFS and next(iter(SONG_REFS.values()))[0] <= now:
        SONG_REFS.popitem(last=False)
    cached = SONG_REFS.get(key)
    if not cached:
        return False
    _, ref, caption = cached
    try:
        await send_song(event, ref, caption)
    except STALE_MEDIA:
        SONG_REFS.pop(key, None)
        return False
    return True


@events.register(events.NewMessage(pattern=r"^\.play(?:\s+(.+))?$", outgoing=True))
async def play(event):
    query = (event.pattern_match.group(1) or "").strip()
    if not query:
        return await safe_reply(event, "Usage: .play <song name>")
    key = (event.chat_id, query)
    try:
        if await replay_song(event, key):
            return
    except MESSAGE_ERRORS:
        return await safe_reply(event, "Could not send the audio.")

    # Start the search and the Telegram acknowledgement together. Neither
    # the initial reply nor a progress edit has to finish before upload.
    status = asyncio.create_task(safe_reply(event, "Searching YouTube…"))
    try:
        with tempfile.TemporaryDirectory(prefix="play_") as work_dir:
            title, mp3_path = await asyncio.to_thread(
                _yt_search_and_mp3, query, work_dir
            )
            caption = f"🎵 {title[:450]}"
            sent = await send_song(event, mp3_path, caption)
            ref = media_reference(sent)
            if ref is not None:
                SONG_REFS[key] = (time.monotonic() + SONG_CACHE_SECONDS, ref, caption)
                SONG_REFS.move_to_end(key)
                if len(SONG_REFS) > SONG_CACHE_LIMIT:
                    SONG_REFS.popitem(last=False)
        result = "Audio sent."
    except PlayError as exc:
        result = str(exc)
    except MESSAGE_ERRORS as exc:
        logger.warning("Playback failed (%s)", type(exc).__name__)
        result = "Could not download or send the audio."
    except asyncio.CancelledError:
        status.cancel()
        raise
    finally:
        msg = await status
    await play_status(event, msg, result)


async def main(client):
    # Re-pairing can start a new session in the same process.
    AUTOVIEW.clear()
    clear_autodel()
    DELSPAM.clear()
    MENU_REFS.clear()
    SONG_REFS.clear()
    client.parse_mode = None
    for handler in globals().values():
        if events.is_handler(handler):
            client.add_event_handler(handler)
    logger.info("Userbot is running.")
    try:
        await client.run_until_disconnected()
    finally:
        clear_autodel()


if __name__ == "__main__":
    from start import main as start_worker

    start_worker()
