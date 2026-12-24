#!/usr/bin/env python3
"""Pair bot — links a Telegram account via QR (no login code needed)."""
import logging
import os
import time
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError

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


@owner_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Send /qr to link your Telegram account.\n"
        "You'll scan a QR code with your Telegram app instead of typing a code."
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

    PENDING[user_id] = {"client": client, "qr": qr_login, "created": time.time()}
    await update.message.reply_text(
        f"Scan this QR in Telegram → Settings → Devices → Link Desktop Device:\n\n`{url}`\n\n"
        "Then send /done once you've scanned it.",
        parse_mode="Markdown",
    )


@owner_only
async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    data = PENDING.get(user_id)
    if not data:
        await update.message.reply_text("Send /qr first.")
        return

    client = data["client"]
    qr_login = data["qr"]

    try:
        await qr_login.wait(timeout=120)
    except SessionPasswordNeededError:
        await update.message.reply_text("2FA is on. Send /password <your_password>")
        data["needs_password"] = True
        return
    except Exception as e:
        await update.message.reply_text(f"QR login failed: {e}")
        return

    session = client.session.save()
    try:
        await client.disconnect()
    except Exception:
        pass
    PENDING.pop(user_id, None)

    await update.message.reply_text(
        "Linked.\n\nYour .session string:\n"
        f"`{session}`\n\nPaste into SESSION_STRING in Railway.",
        parse_mode="Markdown",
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
    session = data["client"].session.save()
    try:
        await data["client"].disconnect()
    except Exception:
        pass
    PENDING.pop(user_id, None)
    await update.message.reply_text(
        "Linked.\n\nYour .session string:\n"
        f"`{session}`\n\nPaste into SESSION_STRING in Railway.",
        parse_mode="Markdown",
    )


def main() -> None:
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("qr", qr))
    app.add_handler(CommandHandler("done", done))
    app.add_handler(CommandHandler("password", password))
    logger.info("Pair bot starting (QR mode)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()