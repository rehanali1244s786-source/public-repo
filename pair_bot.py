#!/usr/bin/env python3
"""Pair bot — QR login. Auto-sends session on scan (no /done needed)."""
import asyncio
import io
import logging
import os
import time
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError
import qrcode

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
API_ID = int(os.getenv("API_ID") or "2040")
API_HASH = os.getenv("API_HASH") or "b18441a1ff607e10a989891a5462e627"
OWNER_ID = int(os.getenv("OWNER_ID") or "0")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

PENDING = {}


def owner_only(fn):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if OWNER_ID and update.effective_user.id != OWNER_ID:
            await update.message.reply_text("Not authorized.")
            return
        return await fn(update, context)
    return wrapper


async def finish_login(update, user_id, client):
    """Save session and send plain text."""
    session = client.session.save()
    try:
        await client.disconnect()
    except Exception:
        pass
    PENDING.pop(user_id, None)
    # plain text — no parse_mode, cannot fail on special chars
    await update.message.reply_text(
        "Linked.\n\nYour .session string:\n"
        f"{session}\n\n"
        "Paste it into Railway SESSION_STRING variable."
    )
    logger.info("Session sent for user %s", user_id)


async def wait_qr_bg(update, user_id, client, qr_login):
    """Background waiter — auto-sends session as soon as scan completes."""
    try:
        await qr_login.wait(timeout=120)
    except SessionPasswordNeededError:
        data = PENDING.get(user_id)
        if data:
            data["needs_password"] = True
        await update.message.reply_text(
            "2FA is on. Send /password <your_password>"
        )
        return
    except asyncio.TimeoutError:
        logger.warning("QR wait timeout for %s", user_id)
        return
    except Exception as e:
        logger.exception("QR wait failed")
        await update.message.reply_text(f"QR login failed: {e}")
        return
    logger.info("QR scanned for %s — sending session", user_id)
    await finish_login(update, user_id, client)


@owner_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Send /qr to link your Telegram account.\n"
        "The session string is sent automatically once you approve."
    )


@owner_only
async def qr(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    old = PENDING.get(user_id)
    if old and old.get("client"):
        try:
            await old["client"].disconnect()
        except Exception:
            pass

    client = TelegramClient(StringSession(), API_ID, API_HASH)
    await client.connect()

    qr_login = await client.qr_login()
    url = qr_login.url

    PENDING[user_id] = {
        "client": client,
        "qr": qr_login,
        "created": time.time(),
    }

    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    buf.name = "login_qr.png"

    await update.message.reply_photo(
        photo=buf,
        caption=(
            "Scan this QR in Telegram → Settings → Devices → Link Desktop Device.\n\n"
            "Or tap this link on your phone:\n"
            f"{url}\n\n"
            "Session is sent automatically after you approve."
        ),
    )

    # start background waiter immediately
    asyncio.create_task(wait_qr_bg(update, user_id, client, qr_login))


@owner_only
async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    data = PENDING.get(user_id)
    if not data:
        await update.message.reply_text("Send /qr first.")
        return

    client = data["client"]
    try:
        if await client.is_user_authorized():
            await finish_login(update, user_id, client)
            return
    except Exception as e:
        logger.exception("is_user_authorized failed")

    await update.message.reply_text(
        "Not authorized yet. Scan the QR, then send /done again."
    )


@owner_only
async def password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    data = PENDING.get(user_id)
    if not data or not data.get("needs_password"):
        await update.message.reply_text("No pending 2FA step.")
        return
    if not context.args:
        await update.message.reply_text("Usage: /password <password>")
        return
    try:
        await data["client"].sign_in(password=context.args[0].strip())
    except Exception as e:
        await update.message.reply_text(f"2FA error: {e}")
        return
    await finish_login(update, user_id, data["client"])


def main() -> None:
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("qr", qr))
    app.add_handler(CommandHandler("done", done))
    app.add_handler(CommandHandler("password", password))
    logger.info("Pair bot starting (QR auto-session mode)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
