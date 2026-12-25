#!/usr/bin/env python3
"""ABDUL MD [dock] userbot — fancy menu, autoview, delspam, yt-dlp with cookies."""
import asyncio
import base64
import io
import json
import logging
import os
import time
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError

load_dotenv()

API_ID = int(os.getenv("API_ID") or "2040")
API_HASH = os.getenv("API_HASH") or "b18441a1ff607e10a989891a5462e627"
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "cookies.txt")
YT_COOKIES = os.getenv("YT_COOKIES", "").strip()

SETTINGS_FILE = "settings.json"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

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
    if not os.path.exists(SETTINGS_FILE):
        return dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = dict(DEFAULT_SETTINGS)
        out.update(data)
        return out
    except Exception:
        return dict(DEFAULT_SETTINGS)


def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f)
    except Exception as e:
        logger.exception("save_settings failed: %s", e)


SETTINGS = load_settings()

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
    for _ in range(3):
        try:
            return await event.reply(text, **kwargs)
        except FloodWaitError as e:
            await asyncio.sleep(min(e.seconds + 1, 30))
        except Exception as e:
            logger.exception("reply failed: %s", e)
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
        "│ ◦ .autoview on/off — Auto save\n"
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


@client.on(events.NewMessage(pattern=r"^\.menu$"))
async def menu(event):
    text = menu_text()

    if SETTINGS.get("pic_b64"):
        try:
            raw = base64.b64decode(SETTINGS["pic_b64"])
            buf = io.BytesIO(raw)
            buf.seek(0)
            buf.name = "menu_pic.jpg"
            await client.send_file(
                event.chat_id,
                buf,
                caption=text,
                force_document=False,
            )
        except Exception as e:
            logger.exception("menu pic send failed: %s", e)
            await safe_reply(event, text)
    else:
        await safe_reply(event, text)

    if SETTINGS.get("music_b64"):
        try:
            raw = base64.b64decode(SETTINGS["music_b64"])
            buf = io.BytesIO(raw)
            buf.seek(0)
            buf.name = SETTINGS.get("music_name", "menu_music.mp3")
            await client.send_file(
                event.chat_id,
                buf,
                caption=f"🎵 {fancy(SETTINGS.get('name', 'ABDUL MD [dock]'))} — Menu Audio",
            )
        except Exception as e:
            logger.exception("menu music send failed: %s", e)


# ================= OWNER =================
@client.on(events.NewMessage(pattern=r"^\.owner$"))
async def owner_cmd(event):
    await safe_reply(
        event,
        "👑 ABDUL MD [dock]\nOwner: @dockworldwide\nChannel: https://t.me/dockworldwide",
    )


# ================= BRANDING =================
@client.on(events.NewMessage(pattern=r"^\.botname\s+(.+)$"))
async def botname(event):
    new_name = event.pattern_match.group(1).strip()
    SETTINGS["name"] = new_name
    save_settings(SETTINGS)
    await safe_reply(event, f"Bot name set to: {new_name}")


@client.on(events.NewMessage(pattern=r"^\.botbio\s+(.+)$"))
async def botbio(event):
    bio = event.pattern_match.group(1).strip()
    SETTINGS["bio"] = bio
    save_settings(SETTINGS)
    await safe_reply(event, f"Bot bio set to: {bio}")


@client.on(events.NewMessage(pattern=r"^\.botpic$"))
async def botpic(event):
    reply = await event.get_reply_message()
    if not reply or not reply.media:
        return await safe_reply(event, "Reply to a photo with .botpic.")
    try:
        data = await client.download_media(reply.media, file=io.BytesIO())
        if not data:
            return await safe_reply(event, "Download failed.")
        data.seek(0)
        SETTINGS["pic_b64"] = base64.b64encode(data.read()).decode()
        save_settings(SETTINGS)
        await safe_reply(event, "Menu picture saved.")
    except Exception as e:
        await safe_reply(event, f"Botpic failed: {e}")


@client.on(events.NewMessage(pattern=r"^\.botpic\s+clear$"))
async def botpic_clear(event):
    SETTINGS["pic_b64"] = ""
    save_settings(SETTINGS)
    await safe_reply(event, "Menu picture cleared.")


@client.on(events.NewMessage(pattern=r"^\.botmusic$"))
async def botmusic(event):
    reply = await event.get_reply_message()
    if not reply or not reply.media:
        return await safe_reply(event, "Reply to an audio/mp3 with .botmusic.")
    try:
        data = await client.download_media(reply.media, file=io.BytesIO())
        if not data:
            return await safe_reply(event, "Download failed.")
        data.seek(0)
        SETTINGS["music_b64"] = base64.b64encode(data.read()).decode()
        name = "menu_music.mp3"
        if getattr(reply, "document", None) and getattr(reply.document, "attributes", None):
            for attr in reply.document.attributes:
                fn = getattr(attr, "file_name", None)
                if fn:
                    name = fn
                    break
        SETTINGS["music_name"] = name
        save_settings(SETTINGS)
        await safe_reply(event, "Menu MP3 saved.")
    except Exception as e:
        await safe_reply(event, f"Botmusic failed: {e}")


@client.on(events.NewMessage(pattern=r"^\.botmusic\s+clear$"))
async def botmusic_clear(event):
    SETTINGS["music_b64"] = ""
    save_settings(SETTINGS)
    await safe_reply(event, "Menu MP3 cleared.")


# ================= PING / PIN =================
@client.on(events.NewMessage(pattern=r"^\.ping$"))
async def ping(event):
    start = time.time()
    msg = await safe_reply(event, "Pinging...")
    if not msg:
        return
    ms = int((time.time() - start) * 1000)
    try:
        await msg.edit(f"Pong! {ms}ms")
    except Exception:
        pass


@client.on(events.NewMessage(pattern=r"^\.pin$"))
async def pin(event):
    reply = await event.get_reply_message()
    if not reply:
        return await safe_reply(event, "Reply to a message with .pin")
    try:
        await client.pin_message(event.chat_id, reply.id)
        await safe_reply(event, "Pinned.")
    except Exception as e:
        await safe_reply(event, f"Pin failed: {e}")


# ================= .VV =================
@client.on(events.NewMessage(pattern=r"^\.vv$"))
async def view_once(event):
    reply = await event.get_reply_message()
    if not reply:
        return await safe_reply(event, "Reply to a view-once media with .vv")
    ttl = getattr(reply.media, "ttl_seconds", None) if reply.media else None
    if not ttl:
        return await safe_reply(event, "That's not view-once media.")
    try:
        data = await client.download_media(reply.media, file=io.BytesIO())
        if not data:
            return await safe_reply(event, "Download returned nothing.")
        data.seek(0)
        data.name = _buf_name(reply)
        await client.send_file(
            event.chat_id,
            data,
            caption="Saved view-once",
            force_document=False,
            reply_to=reply.id,
        )
    except Exception as e:
        await safe_reply(event, f"Couldn't save: {e}")


# ================= AUTOVIEW =================
@client.on(events.NewMessage(pattern=r"^\.autoview\s+on$"))
async def autoview_on(event):
    me = await client.get_me()
    if event.chat_id == me.id:
        AUTOVIEW["global"] = True
        await safe_reply(event, "Global Autoview ON — every view-once goes to Saved Messages.")
    else:
        AUTOVIEW[event.chat_id] = True
        await safe_reply(event, f"Autoview ON (local). chat_id: {event.chat_id}")


@client.on(events.NewMessage(pattern=r"^\.autoview\s+off$"))
async def autoview_off(event):
    me = await client.get_me()
    if event.chat_id == me.id:
        AUTOVIEW.pop("global", None)
        await safe_reply(event, "Global Autoview OFF.")
    else:
        AUTOVIEW.pop(event.chat_id, None)
        await safe_reply(event, "Autoview OFF.")


@client.on(events.NewMessage())
async def autoview_listener(event):
    if not event.media:
        return
    ttl = getattr(event.media, "ttl_seconds", None)
    if not ttl:
        return

    me = await client.get_me()
    is_global = bool(AUTOVIEW.get("global"))
    is_local = bool(AUTOVIEW.get(event.chat_id))
    if not is_global and not is_local:
        return

    if is_global:
        target = me.id
        caption = f"Auto-saved view-once from chat {event.chat_id}"
    else:
        target = event.chat_id
        caption = "Auto-saved view-once"

    try:
        data = await client.download_media(event.media, file=io.BytesIO())
        if not data:
            return
        data.seek(0)
        data.name = _buf_name(event)
        await client.send_file(
            target,
            data,
            caption=caption,
            force_document=False,
        )
    except Exception as e:
        logger.exception("autoview failed: %s", e)


# ================= DELSPAM =================
@client.on(events.NewMessage(pattern=r"^\.delspam\s+on$"))
async def delspam_on(event):
    DELSPAM[event.chat_id] = True
    await safe_reply(event, "Delspam ON — others' messages will be deleted until .delspam off.")


@client.on(events.NewMessage(pattern=r"^\.delspam\s+off$"))
async def delspam_off(event):
    DELSPAM.pop(event.chat_id, None)
    await safe_reply(event, "Delspam OFF.")


@client.on(events.NewMessage(pattern=r"^\.delspam$"))
async def delspam_reply(event):
    reply = await event.get_reply_message()
    if not reply:
        return await safe_reply(event, "Reply to a message with .delspam")
    try:
        await client.delete_messages(event.chat_id, [reply.id])
        await safe_reply(event, "Deleted for everyone.")
    except Exception as e:
        await safe_reply(event, f"Delete failed (need admin): {e}")


@client.on(events.NewMessage())
async def delspam_listener(event):
    if not DELSPAM.get(event.chat_id):
        return
    if event.out:
        return
    if event.text and event.text.startswith("."):
        return
    try:
        me = await client.get_me()
        if event.sender_id == me.id:
            return
    except Exception:
        pass
    try:
        await client.delete_messages(event.chat_id, [event.id])
    except Exception as e:
        logger.exception("delspam failed: %s", e)


# ================= PLAY =================
def _write_cookie_file():
    if YT_COOKIES:
        path = "/tmp/yt_cookies.txt"
        content = YT_COOKIES.replace("\\n", "\n")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        logger.info("cookies env written: %d bytes", len(content))
        return path
    if os.path.exists(COOKIES_FILE):
        logger.info("cookies file exists: %s", COOKIES_FILE)
        return COOKIES_FILE
    logger.warning("no cookies found")
    return None


def _yt_search_and_mp3(query: str, out_path: str):
    import yt_dlp

    cookie_path = _write_cookie_file()

    if cookie_path and os.path.exists(cookie_path):
        try:
            with open(cookie_path, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(300)
            logger.info("cookie head: %s", head.replace("\n", " | ")[:200])
        except Exception:
            pass

    user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def build_opts(fmt: str, client_name: str, use_cookies: bool):
        opts = {
            "outtmpl": out_path.replace(".mp3", ".%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "default_search": "ytsearch1",
            "format": fmt,
            "retries": 3,
            "fragment_retries": 3,
            "geo_bypass": True,
            "nocheckcertificate": True,
            "http_headers": {"User-Agent": user_agent},
            "extractor_args": {
                "youtube": {
                    "player_client": [client_name],
                }
            },
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
        if use_cookies and cookie_path:
            opts["cookiefile"] = cookie_path
        return opts

    attempts = [
        ("bestaudio[ext=m4a]/bestaudio/best", "mweb", True),
        ("bestaudio[ext=m4a]/bestaudio/best", "web", True),
        ("bestaudio[ext=m4a]/bestaudio/best", "android", True),
        ("bestaudio/best", "ios", True),
        ("bestaudio/best", "android_vr", True),
        ("bestaudio/best", "tv_embedded", False),
    ]

    last_err = None
    for fmt, client_name, use_cookies in attempts:
        try:
            opts = build_opts(fmt, client_name, use_cookies)
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch1:{query}", download=True)
                if not info:
                    raise RuntimeError("No result")
                entry = info.get("entries", [info])[0]
                return entry.get("title", query)
        except Exception as e:
            last_err = e
            logger.warning("play attempt failed [%s | cookies=%s]: %s", client_name, use_cookies, e)

    raise RuntimeError(f"All attempts failed: {last_err}")


@client.on(events.NewMessage(pattern=r"^\.play\s+(.+)$"))
async def play(event):
    query = event.pattern_match.group(1).strip()
    if not query:
        return await safe_reply(event, "Usage: .play <song name>")

    msg = await safe_reply(event, f"Searching YouTube: {query}...")
    out_path = "/tmp/play_out.mp3"

    try:
        if os.path.exists(out_path):
            os.remove(out_path)

        title = await asyncio.to_thread(_yt_search_and_mp3, query, out_path)

        if not os.path.exists(out_path):
            for f in os.listdir("/tmp"):
                if f.startswith("play_out") and f.endswith(".mp3"):
                    out_path = f"/tmp/{f}"
                    break

        if not os.path.exists(out_path):
            if msg:
                await msg.edit("MP3 not produced.")
            return

        if msg:
            await msg.edit(f"Sending: {title}")

        with open(out_path, "rb") as f:
            buf = io.BytesIO(f.read())
        buf.seek(0)
        buf.name = f"{title[:50]}.mp3"

        await event.reply(file=buf, caption=f"🎵 {title}")

        try:
            os.remove(out_path)
        except Exception:
            pass

    except Exception as e:
        logger.exception("play failed")
        if msg:
            await msg.edit(f"Play failed: {e}")


async def main():
    await client.start()
    me = await client.get_me()
    print(f"ABDUL MD [dock] running as {me.first_name} (@{me.username}).")
    await client.run_until_disconnected()


if __name__ == "__main__":
    client.loop.run_until_complete(main())
