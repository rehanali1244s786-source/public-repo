#!/usr/bin/env python3
"""Telegram MD userbot — 6 clean commands, YouTube cookie play, chat autoview."""
import asyncio
import io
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

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

AUTOVIEW = {}  # chat_id -> True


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


# ================= MENU =================
@client.on(events.NewMessage(pattern=r"^\.menu$"))
async def menu(event):
    text = (
        "╭─「 *MD USERBOT* 」\n"
        "├─ .menu — show this menu\n"
        "├─ .ping — latency check\n"
        "├─ .pin — pin replied message\n"
        "├─ .vv — grab view-once media\n"
        "├─ .autoview on — auto-grab view-once in chat\n"
        "├─ .autoview off — disable auto-grab\n"
        "├─ .play <song> — YouTube search → MP3 (cookies)\n"
        "╰─ prefix: . | total: 6 commands"
    )
    await safe_reply(event, text, parse_mode="md")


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
        )
    except Exception as e:
        await safe_reply(event, f"Couldn't save: {e}")


# ================= .AUTOVIEW ON/OFF =================
@client.on(events.NewMessage(pattern=r"^\.autoview\s+on$"))
async def autoview_on(event):
    AUTOVIEW[event.chat_id] = True
    await safe_reply(event, "Autoview ON for this chat.")


@client.on(events.NewMessage(pattern=r"^\.autoview\s+off$"))
async def autoview_off(event):
    AUTOVIEW.pop(event.chat_id, None)
    await safe_reply(event, "Autoview OFF for this chat.")


@client.on(events.NewMessage())
async def autoview_listener(event):
    if not AUTOVIEW.get(event.chat_id):
        return
    ttl = getattr(event.media, "ttl_seconds", None) if event.media else None
    if not ttl:
        return
    try:
        data = await client.download_media(event.media, file=io.BytesIO())
        if not data:
            return
        data.seek(0)
        data.name = _buf_name(event)
        # reply in the SAME chat where view-once arrived
        await client.send_file(
            event.chat_id,
            data,
            caption="Auto-saved view-once",
            force_document=False,
        )
    except Exception as e:
        logger.exception("autoview failed: %s", e)


# ================= .PLAY (YouTube + cookies) =================
def _write_cookie_file():
    """If YT_COOKIES env is set, write to temp file; else use cookies.txt."""
    if YT_COOKIES:
        path = "/tmp/yt_cookies.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write(YT_COOKIES)
        return path
    if os.path.exists(COOKIES_FILE):
        return COOKIES_FILE
    return None


def _yt_search_and_mp3(query: str, out_path: str):
    """Search YouTube and download best audio to mp3 using yt-dlp."""
    import yt_dlp

    cookie_path = _write_cookie_file()
    opts = {
        "format": "bestaudio/best",
        "outtmpl": out_path.replace(".mp3", ".%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "default_search": "ytsearch1",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    if cookie_path:
        opts["cookiefile"] = cookie_path

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch1:{query}", download=True)
        if not info:
            raise RuntimeError("No result")
        entry = info.get("entries", [info])[0]
        title = entry.get("title", query)
    return title


@client.on(events.NewMessage(pattern=r"^\.play\s+(.+)$"))
async def play(event):
    query = event.pattern_match.group(1).strip()
    if not query:
        return await safe_reply(event, "Usage: .play <song name>")
    msg = await safe_reply(event, f"Searching YouTube: {query}...")
    out_path = "/tmp/play_out.mp3"
    try:
        # remove stale file
        if os.path.exists(out_path):
            os.remove(out_path)
        # run blocking yt-dlp in thread so bot stays responsive
        title = await asyncio.to_thread(_yt_search_and_mp3, query, out_path)
        if not os.path.exists(out_path):
            # yt-dlp may output without extension if postprocessor failed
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
    print(f"Userbot running as {me.first_name} (@{me.username}).")
    await client.run_until_disconnected()


if __name__ == "__main__":
    client.loop.run_until_complete(main())
