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
from pathlib import Path

from telethon import events
from telethon.errors import FloodWaitError, RPCError
from yt_dlp.utils import YoutubeDLError

from config import DATA_DIR, write_private

COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "cookies.txt")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()

SETTINGS_FILE = DATA_DIR / "settings.json"
logger = logging.getLogger(__name__)

MESSAGE_ERRORS = (RPCError, OSError, ValueError, TypeError, RuntimeError)

AUTOVIEW = {}
DELSPAM = {}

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


async def update_settings(event, success, **changes):
    updated = {**SETTINGS, **changes}
    try:
        write_private(SETTINGS_FILE, json.dumps(updated))
    except OSError:
        logger.error("Could not write settings in DATA_DIR")
        return await safe_reply(
            event, "Settings not saved. Check DATA_DIR permissions."
        )
    SETTINGS.update(changes)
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


@events.register(events.NewMessage(pattern=r"^\.menu$", outgoing=True))
async def menu(event):
    text = menu_text()

    if SETTINGS.get("pic_b64"):
        try:
            raw = base64.b64decode(SETTINGS["pic_b64"])
            buf = io.BytesIO(raw)
            buf.seek(0)
            buf.name = "menu_pic.jpg"
            await event.client.send_file(
                event.chat_id,
                buf,
                caption=text if len(text.encode("utf-16-le")) <= 2048 else None,
                force_document=False,
            )
            if len(text.encode("utf-16-le")) > 2048:
                await safe_reply(event, text)
        except MESSAGE_ERRORS:
            logger.exception("menu pic send failed")
            await safe_reply(event, text)
    else:
        await safe_reply(event, text)

    if SETTINGS.get("music_b64"):
        try:
            raw = base64.b64decode(SETTINGS["music_b64"])
            buf = io.BytesIO(raw)
            buf.seek(0)
            buf.name = SETTINGS.get("music_name", "menu_music.mp3")
            await event.client.send_file(
                event.chat_id,
                buf,
                caption=f"🎵 {fancy(SETTINGS.get('name', 'ABDUL MD [dock]'))} — Menu Audio",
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
    encoded = base64.b64encode(data).decode("ascii")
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
    msg = await safe_reply(event, "Pinging...")
    if not msg:
        return
    ms = int((time.monotonic() - start) * 1000)
    try:
        await msg.edit(f"Pong! {ms}ms")
    except MESSAGE_ERRORS:
        await safe_reply(event, f"Pong! {ms}ms")


@events.register(events.NewMessage(pattern=r"^\.pin$", outgoing=True))
async def pin(event):
    reply = await event.get_reply_message()
    if not reply:
        return await safe_reply(event, "Reply to a message with .pin")
    try:
        await event.client.pin_message(event.chat_id, reply.id)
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


@events.register(events.NewMessage(pattern=r"^\.play(?:\s+(.+))?$", outgoing=True))
async def play(event):
    query = (event.pattern_match.group(1) or "").strip()
    if not query:
        return await safe_reply(event, "Usage: .play <song name>")
    msg = await safe_reply(event, "Searching YouTube…")
    try:
        with tempfile.TemporaryDirectory(prefix="play_") as work_dir:
            title, mp3_path = await asyncio.to_thread(
                _yt_search_and_mp3, query, work_dir
            )
            await play_status(event, msg, f"Uploading: {title[:450]}")
            await event.client.send_file(
                event.chat_id,
                mp3_path,
                caption=f"🎵 {title[:450]}",
                reply_to=event.id,
                parse_mode=None,
            )
        await play_status(event, msg, "Audio sent.")
    except PlayError as exc:
        await play_status(event, msg, str(exc))
    except (YoutubeDLError, *MESSAGE_ERRORS) as exc:
        logger.warning("Playback failed (%s)", type(exc).__name__)
        await play_status(event, msg, "Could not download or send the audio.")


async def main(client):
    client.parse_mode = None
    for handler in globals().values():
        if events.is_handler(handler):
            client.add_event_handler(handler)
    logger.info("Userbot is running.")
    await client.run_until_disconnected()


if __name__ == "__main__":
    from start import main as start_worker

    start_worker()
