"""ABDUL MD [dock] userbot — fast menu, autoview, delspam, yt-dlp play, premium .vv."""

import asyncio
import base64
import io
import json
import logging
import os
import shutil
import tempfile
import time
from collections import OrderedDict, deque
from pathlib import Path

from telethon import errors, events, utils
from telethon.errors import FloodWaitError, RPCError
from telethon.tl import types

from config import DATA_DIR, write_private

COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "cookies.txt")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()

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
AUTOVIEW_GLOBAL = False
AUTOVIEW_LAST = 0.0
AUTOVIEW_COOLDOWN = 15.0
AUTOVIEW_HOURLY = 0
AUTOVIEW_HOUR_START = 0.0
AUTOVIEW_MAX_HOURLY = 20

DELSPAM = {}
DELSPAM_LAST = {}
DELSPAM_COOLDOWN = 2.0
DELSPAM_WINDOW = 60.0
DELSPAM_MAX_PER_WINDOW = 5

PLAY_LAST = {}
PLAY_COOLDOWN = 10.0
PLAY_INFLIGHT = 0
PLAY_MAX_INFLIGHT = 2

ME_ID = None
ME_PREMIUM = None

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
        async with SETTINGS_LOCK:
            updated = {**SETTINGS, **changes}
            write = asyncio.create_task(asyncio.to_thread(_save_settings, updated))
            try:
                await asyncio.shield(write)
            finally:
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


async def _me_id(client):
    global ME_ID
    if ME_ID is not None:
        return ME_ID
    try:
        me = await client.get_me(input_peer=True)
    except MESSAGE_ERRORS:
        return None
    if me:
        ME_ID = me.user_id
    return ME_ID


async def _is_premium(client):
    global ME_PREMIUM
    if ME_PREMIUM is not None:
        return ME_PREMIUM
    try:
        me = await client.get_me()
    except MESSAGE_ERRORS:
        return False
    ME_PREMIUM = bool(me and getattr(me, "premium", False))
    return ME_PREMIUM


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
        "│ ◦ .vv — Grab view-once\n"
        "│ ◦ .vv once — Resend as view-once (Premium)\n"
        "│ ◦ .vv doc — Grab as document\n"
        "│ ◦ .autoview [on/off] — Status or toggle\n"
        "│ ◦ .play <song> — YT → MP3\n"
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


async def _send_attachment(event, payload, caption):
    for attempt in range(3):
        try:
            return await event.client.send_file(
                event.chat_id, payload, caption=caption
            )
        except FloodWaitError as e:
            if attempt == 2 or e.seconds > 30:
                raise
            await asyncio.sleep(e.seconds + 1)


async def send_menu_attachment(event, key, name, caption=None):
    encoded = SETTINGS.get(key)
    if not encoded:
        return
    ref = MENU_REFS.get(key)
    if ref is not None:
        try:
            await _send_attachment(event, ref, caption)
            return
        except STALE_MEDIA:
            MENU_REFS.pop(key, None)
        except MESSAGE_ERRORS:
            logger.warning("menu ref send failed")
            if key == "pic_b64" and caption:
                await safe_reply(event, caption)
            return
    buf = await asyncio.to_thread(_menu_file, encoded, name)
    if SETTINGS.get(key) is not encoded:
        if key == "pic_b64" and caption:
            await safe_reply(event, caption)
        return
    try:
        sent = await _send_attachment(event, buf, caption)
    except MESSAGE_ERRORS:
        logger.warning("menu attachment send failed")
        if key == "pic_b64" and caption:
            await safe_reply(event, caption)
        return
    ref = media_reference(sent)
    if ref is not None and SETTINGS.get(key) is encoded:
        MENU_REFS[key] = ref


@events.register(events.NewMessage(pattern=r"^\.menu$", outgoing=True))
async def menu(event):
    text = menu_text()
    captioned = "pic_b64" in MENU_REFS and len(text.encode("utf-16-le")) <= 2048
    if captioned:
        await send_menu_attachment(event, "pic_b64", "menu_pic.jpg", text)
    elif SETTINGS.get("pic_b64"):
        await asyncio.gather(
            safe_reply(event, text),
            send_menu_attachment(event, "pic_b64", "menu_pic.jpg"),
        )
    else:
        await safe_reply(event, text)
    if SETTINGS.get("music_b64"):
        await send_menu_attachment(
            event,
            "music_b64",
            SETTINGS["music_name"],
            f"🎵 {fancy(SETTINGS['name'])} — Menu Audio",
        )


# ================= OWNER =================
@events.register(events.NewMessage(pattern=r"^\.owner$", outgoing=True))
async def owner_cmd(event):
    await safe_reply(
        event,
        "👑 ABDUL MD [dock]\nOwner: @dockworldwide\nChannel: https://t.me/dockworldwide",
    )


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
def _has_media(message):
    if not message:
        return False
    if getattr(message, "photo", None) or getattr(message, "document", None):
        return True
    media = getattr(message, "media", None)
    if not media:
        return False
    return bool(
        getattr(media, "photo", None)
        or getattr(media, "document", None)
    )


def media_issue(message, require_ttl=True):
    if not message or not getattr(message, "media", None):
        return "Media missing or expired."
    if require_ttl and not getattr(message.media, "ttl_seconds", None):
        return "Reply to a view-once photo or video."
    if not _has_media(message):
        return "Media missing or expired."
    return None


def _media_kind(reply):
    doc = getattr(reply, "document", None)
    if doc:
        for attr in doc.attributes:
            if isinstance(attr, types.DocumentAttributeVideo):
                return "video"
            if isinstance(attr, types.DocumentAttributeAudio):
                return "voice" if attr.voice else "audio"
            if isinstance(attr, types.DocumentAttributeSticker):
                return "sticker"
            if isinstance(attr, types.DocumentAttributeAnimated):
                return "animation"
        return "document"
    if getattr(reply, "photo", None):
        return "photo"
    media = getattr(reply, "media", None)
    if getattr(media, "photo", None):
        return "photo"
    if getattr(media, "document", None):
        return "document"
    return None


def _extract_attrs(reply):
    doc = getattr(reply, "document", None) or getattr(
        getattr(reply, "media", None), "document", None
    )
    if not doc:
        return []
    keep = []
    for attr in doc.attributes:
        if isinstance(
            attr,
            (
                types.DocumentAttributeVideo,
                types.DocumentAttributeAudio,
                types.DocumentAttributeFilename,
                types.DocumentAttributeAnimated,
            ),
        ):
            keep.append(attr)
    return keep


def _nonempty(buf):
    return bool(buf and buf.getbuffer().nbytes)


async def _download_media(event, reply, allow_refresh=True):
    if hasattr(reply, "download_media"):
        buf = io.BytesIO()
        try:
            result = await reply.download_media(file=buf)
            if isinstance(result, io.BytesIO) and _nonempty(result):
                return result
            if isinstance(result, (bytes, bytearray)) and result:
                return io.BytesIO(result)
            if _nonempty(buf):
                return buf
        except MESSAGE_ERRORS:
            pass

    media = getattr(reply, "media", None)
    if media is not None:
        buf = io.BytesIO()
        try:
            result = await event.client.download_media(media, file=buf)
            if isinstance(result, io.BytesIO) and _nonempty(result):
                return result
            if isinstance(result, (bytes, bytearray)) and result:
                return io.BytesIO(result)
            if _nonempty(buf):
                return buf
        except MESSAGE_ERRORS:
            pass

    if allow_refresh and getattr(reply, "id", None) and event.chat_id is not None:
        try:
            fresh = await event.client.get_messages(event.chat_id, ids=reply.id)
        except MESSAGE_ERRORS:
            fresh = None
        if fresh is not None and fresh is not reply:
            return await _download_media(event, fresh, allow_refresh=False)
    return None


async def _vv_send(event, reply, data, ttl, as_doc):
    kind = _media_kind(reply)
    attrs = _extract_attrs(reply)
    kwargs = {"reply_to": reply.id, "parse_mode": None}
    if as_doc or kind in ("document", "audio", "voice", "sticker"):
        kwargs["force_document"] = True
    else:
        kwargs["force_document"] = False
    if attrs and kind in ("video", "audio", "voice", "animation"):
        kwargs["attributes"] = attrs
    if ttl:
        kwargs["ttl_seconds"] = ttl
    else:
        kwargs["caption"] = "Saved view-once"
    for attempt in range(3):
        try:
            return await event.client.send_file(event.chat_id, data, **kwargs)
        except FloodWaitError as e:
            if attempt == 2 or e.seconds > 60:
                raise
            await asyncio.sleep(e.seconds + 1)


@events.register(
    events.NewMessage(pattern=r"(?i)^\.vv(?:\s+(once|doc))?\s*$", outgoing=True)
)
async def view_once(event):
    mode = (event.pattern_match.group(1) or "").lower()
    try:
        reply = await event.get_reply_message()
        if not reply:
            return await safe_reply(event, "Reply to view-once media with .vv")
        want_once = mode == "once"
        as_doc = mode == "doc"
        issue = media_issue(reply, require_ttl=not want_once)
        if issue:
            return await safe_reply(event, issue)
        if want_once:
            kind = _media_kind(reply)
            if kind not in ("photo", "video"):
                return await safe_reply(
                    event, "View-once is for photos and videos only."
                )
            if not await _is_premium(event.client):
                return await safe_reply(
                    event, "Sending as view-once needs Telegram Premium."
                )
        data = await _download_media(event, reply)
        if not data or not data.getbuffer().nbytes:
            return await safe_reply(event, "Media unavailable or expired.")
        data.seek(0)
        data.name = _buf_name(reply)
        await _vv_send(event, reply, data, ttl=10 if want_once else None, as_doc=as_doc)
    except MESSAGE_ERRORS as exc:
        logger.warning("view_once failed (%s)", type(exc).__name__)
        await safe_reply(event, "Could not access or send this media.")


# ================= AUTOVIEW =================
def autoview_enabled(chat_id):
    return AUTOVIEW.get(chat_id, AUTOVIEW_GLOBAL)


@events.register(
    events.NewMessage(
        pattern=r"(?i)^\.autoview(?:\s+(on|off|status))?\s*$", outgoing=True
    )
)
async def autoview(event):
    global AUTOVIEW_GLOBAL
    action = (event.pattern_match.group(1) or "status").lower()
    me_id = await _me_id(event.client)
    if me_id is None or event.chat_id is None:
        return await safe_reply(event, "Cannot identify the chat. No settings changed.")

    if event.chat_id == me_id:
        if action == "on":
            AUTOVIEW_GLOBAL = True
        elif action == "off":
            AUTOVIEW.clear()
            AUTOVIEW_GLOBAL = False
            return await safe_reply(event, "Autoview OFF for all chats.")
        if AUTOVIEW_GLOBAL:
            excluded = sum(not enabled for enabled in AUTOVIEW.values())
            text = f"Global Autoview ON → Saved Messages. Excluded chats: {excluded}."
        else:
            text = f"Global Autoview OFF. Enabled chats: {len(AUTOVIEW)}."
    else:
        if action == "on":
            AUTOVIEW[event.chat_id] = True
        elif action == "off":
            if AUTOVIEW_GLOBAL:
                AUTOVIEW[event.chat_id] = False
            else:
                AUTOVIEW.pop(event.chat_id, None)
        if autoview_enabled(event.chat_id):
            destination = "Saved Messages" if AUTOVIEW_GLOBAL else "this chat"
            text = f"Autoview ON → {destination}."
        else:
            text = "Autoview OFF for this chat."
    await safe_reply(event, text)


@events.register(events.NewMessage(incoming=True))
async def autoview_listener(event):
    global AUTOVIEW_LAST, AUTOVIEW_HOURLY, AUTOVIEW_HOUR_START
    if event.out or not autoview_enabled(event.chat_id) or media_issue(event):
        return
    now = time.monotonic()
    if now - AUTOVIEW_LAST < AUTOVIEW_COOLDOWN:
        return
    if now - AUTOVIEW_HOUR_START > 3600:
        AUTOVIEW_HOUR_START = now
        AUTOVIEW_HOURLY = 0
    if AUTOVIEW_HOURLY >= AUTOVIEW_MAX_HOURLY:
        logger.warning("autoview hourly cap hit, skipping")
        return
    is_global = AUTOVIEW_GLOBAL
    if is_global:
        target = "me"
        caption = f"Auto-saved view-once from chat {event.chat_id}"
    else:
        target = event.chat_id
        caption = "Auto-saved view-once"

    try:
        data = await _download_media(event, event, allow_refresh=False)
        if not data or not data.getbuffer().nbytes:
            return
        if not autoview_enabled(event.chat_id) or is_global != AUTOVIEW_GLOBAL:
            return
        data.seek(0)
        data.name = _buf_name(event)
        await event.client.send_file(
            target,
            data,
            caption=caption,
            force_document=False,
        )
        AUTOVIEW_LAST = time.monotonic()
        AUTOVIEW_HOURLY += 1
    except FloodWaitError as e:
        AUTOVIEW_LAST = time.monotonic() + e.seconds
        logger.warning("autoview floodwait %ss", e.seconds)
    except MESSAGE_ERRORS as exc:
        logger.warning("Autoview failed (%s)", type(exc).__name__)


# ================= DELSPAM =================
@events.register(events.NewMessage(pattern=r"^\.delspam\s+on$", outgoing=True))
async def delspam_on(event):
    DELSPAM[event.chat_id] = True
    await safe_reply(
        event,
        "Delspam ON. Caps: 5 deletes/min, 2s cooldown, skips admins and groups. "
        "Auto-disables on floodwait.",
    )


@events.register(events.NewMessage(pattern=r"^\.delspam\s+off$", outgoing=True))
async def delspam_off(event):
    DELSPAM.pop(event.chat_id, None)
    DELSPAM_LAST.pop(event.chat_id, None)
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
    if getattr(event.chat, "megagroup", False) or getattr(event.chat, "broadcast", False):
        return
    if getattr(event, "is_group", False):
        try:
            perms = await event.client.get_permissions(event.chat_id, event.sender_id)
            if perms.is_admin or perms.is_creator:
                return
        except MESSAGE_ERRORS:
            return
    me_id = await _me_id(event.client)
    if me_id is None or event.sender_id == me_id:
        return
    now = time.monotonic()
    window = DELSPAM_LAST.setdefault(event.chat_id, deque())
    while window and window[0] <= now - DELSPAM_WINDOW:
        window.popleft()
    if len(window) >= DELSPAM_MAX_PER_WINDOW:
        DELSPAM.pop(event.chat_id, None)
        DELSPAM_LAST.pop(event.chat_id, None)
        await safe_reply(
            event,
            "Delspam auto-disabled: too many deletions. Re-enable manually.",
        )
        return
    if window and (now - window[-1]) < DELSPAM_COOLDOWN:
        return
    try:
        await event.client.delete_messages(event.chat_id, [event.id])
        window.append(time.monotonic())
    except FloodWaitError as e:
        if e.seconds > 60:
            DELSPAM.pop(event.chat_id, None)
            DELSPAM_LAST.pop(event.chat_id, None)
            await safe_reply(
                event,
                f"Delspam auto-disabled: floodwait {e.seconds}s. Re-enable later.",
            )
        logger.warning("delspam floodwait %ss", e.seconds)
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
    for attempt in range(3):
        try:
            return await event.client.send_file(
                event.chat_id,
                file,
                caption=caption,
                reply_to=event.id,
                parse_mode=None,
            )
        except FloodWaitError as e:
            if attempt == 2 or e.seconds > 30:
                raise
            await asyncio.sleep(e.seconds + 1)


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
    global PLAY_INFLIGHT
    query = (event.pattern_match.group(1) or "").strip()
    if not query:
        return await safe_reply(event, "Usage: .play <song name>")
    key = (event.chat_id, query)
    try:
        if await replay_song(event, key):
            return
    except MESSAGE_ERRORS:
        return await safe_reply(event, "Could not send the audio.")

    if PLAY_INFLIGHT >= PLAY_MAX_INFLIGHT:
        return await safe_reply(event, "Two downloads already running. Wait a moment.")
    now = time.monotonic()
    wait = PLAY_COOLDOWN - (now - PLAY_LAST.get(event.chat_id, 0.0))
    if wait > 0:
        return await safe_reply(event, f"Slow down — try again in {int(wait) + 1}s.")

    PLAY_LAST[event.chat_id] = now
    PLAY_INFLIGHT += 1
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
        PLAY_INFLIGHT -= 1
        msg = await status
    await play_status(event, msg, result)


async def main(client):
    client.parse_mode = None
    client.flood_sleep_threshold = 60
    for handler in globals().values():
        if events.is_handler(handler):
            client.add_event_handler(handler)
    logger.info("Userbot is running.")
    await client.run_until_disconnected()


if __name__ == "__main__":
    from start import main as start_worker

    start_worker()
