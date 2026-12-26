"""Private, owner-only pairing for an unconfigured worker."""

import asyncio
import io
import logging
from contextlib import suppress

import qrcode
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, filters
from telethon import TelegramClient
from telethon.errors import RPCError, SessionPasswordNeededError
from telethon.sessions import StringSession

from config import SESSION_FILE, write_private

logger = logging.getLogger(__name__)


async def scan(message, owner, api_id, api_hash):
    client = TelegramClient(StringSession(), api_id, api_hash)
    photo = waiter = None
    try:
        await client.connect()
        login = await client.qr_login()
        image = io.BytesIO()
        qrcode.make(login.url).save(image, format="PNG")
        image.seek(0)
        # Start listening before the QR is visible. Telethon uses its actual expiry.
        waiter = asyncio.create_task(login.wait())
        await asyncio.sleep(0)
        photo = await message.reply_photo(
            photo=image,
            protect_content=True,
            caption="Use Telegram Settings → Devices → Link Desktop Device on your own account.",
        )
        user = await waiter
        if user.id != owner or user.bot:
            await client.log_out()
            await message.reply_text(
                "Account does not match OWNER_ID. Pairing rejected."
            )
            return None
        try:
            write_private(SESSION_FILE, client.session.save())
        except OSError:
            await client.log_out()
            await message.reply_text("Cannot save session. Check DATA_DIR permissions.")
            return None
        return client.session
    except SessionPasswordNeededError:
        await message.reply_text(
            "Two-step verification is enabled. Run python start.py --login in a private terminal. "
            "Never send your password here."
        )
    except TimeoutError:
        await message.reply_text("QR expired. Send /qr for a new code.")
    finally:
        if waiter is not None:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
        await client.disconnect()
        if photo is not None:
            with suppress(TelegramError, OSError):
                await photo.delete()


async def pair(token, owner, api_id, api_hash):
    app = Application.builder().token(token).build()
    private_owner = filters.ChatType.PRIVATE & filters.User(user_id=owner)
    ready = asyncio.get_running_loop().create_future()
    pending = None

    async def help_message(update, context):
        await update.message.reply_text(
            "Send /qr to link your own account. The worker starts automatically. "
            "Never send login codes or passwords here."
        )

    async def request_qr(update, context):
        nonlocal pending
        if ready.done():
            return
        if pending and not pending.done():
            await update.message.reply_text(
                "A QR code is already active. Wait for it to expire."
            )
            return
        pending = asyncio.create_task(complete(update.message))

    async def complete(message):
        try:
            session = await scan(message, owner, api_id, api_hash)
            if session:
                ready.set_result(session)
                await message.reply_text("Linked. Starting the userbot.")
        except (
            TelegramError,
            RPCError,
            OSError,
            TypeError,
            ValueError,
            RuntimeError,
        ) as exc:
            logger.error("Pairing error (%s)", type(exc).__name__)
            if not ready.done():
                with suppress(TelegramError, OSError):
                    await message.reply_text(
                        "Pairing failed. Check configuration and retry /qr."
                    )
        except Exception as exc:
            if not ready.done():
                ready.set_exception(exc)
            raise

    async def on_error(update, context):
        logger.error("Bot API error (%s)", type(context.error).__name__)

    app.add_error_handler(on_error)
    app.add_handler(
        CommandHandler(["start", "done"], help_message, filters=private_owner)
    )
    app.add_handler(CommandHandler("qr", request_qr, filters=private_owner))
    async with app:
        await app.start()
        try:
            await app.updater.start_polling(
                allowed_updates=["message"],
                drop_pending_updates=True,
                bootstrap_retries=0,
            )
            logger.info("Waiting for a private /qr from the configured owner.")
            return await ready
        finally:
            if app.updater.running:
                await app.updater.stop()
            await app.stop()
            if pending:
                if ready.cancelled() or not ready.done():
                    pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)


if __name__ == "__main__":
    from start import main

    main()
