"""Start one worker and offer owner-only pairing for missing or expired sessions."""

import argparse
import asyncio
import logging
import os
import signal
import sys

from telegram.error import TelegramError
from telethon import TelegramClient
from telethon.errors import (
    AuthKeyUnregisteredError,
    RPCError,
    SessionExpiredError,
    SessionRevokedError,
)
from telethon.sessions import StringSession

from config import (
    SESSION_FILE,
    ConfigError,
    credentials,
    owner_id,
    read_session,
    write_private,
)


async def login_locally(api_id, api_hash, owner):
    if not sys.stdin.isatty():
        raise ConfigError("Run --login in a private interactive terminal.")
    client = TelegramClient(StringSession(), api_id, api_hash)
    try:
        await client.start()
        me = await client.get_me()
        if not me or me.bot or (owner and me.id != owner):
            await client.log_out()
            raise ConfigError("Sign in with the configured owner's user account.")
        try:
            write_private(SESSION_FILE, client.session.save())
        except OSError:
            await client.log_out()
            raise
        logging.getLogger(__name__).info(
            "Session saved privately. Run python start.py to start the worker."
        )
    finally:
        await client.disconnect()


async def run(local_login=False):
    api_id, api_hash = credentials()
    owner = owner_id()
    session = read_session()
    if local_login:
        if session:
            raise ConfigError(
                "A session already exists. Remove it before pairing again."
            )
        return await login_locally(api_id, api_hash, owner)

    token = os.getenv("BOT_TOKEN", "").strip()
    while True:
        if session is None:
            if not token or not owner:
                raise ConfigError(
                    "Supply SESSION_STRING, run python start.py --login locally, "
                    "or set BOT_TOKEN and OWNER_ID for private QR pairing."
                )
            import pair_bot

            session = await pair_bot.pair(token, owner, api_id, api_hash)

        if await run_session(session, api_id, api_hash, owner):
            return

        # A QR login writes a file. It cannot replace a deployment variable.
        if os.getenv("SESSION_STRING", "").strip():
            raise ConfigError(
                "SESSION_STRING is unauthorized. Replace it or unset it for QR pairing."
            )
        if not token or not owner:
            raise ConfigError(
                "Saved session is unauthorized. Replace it or set BOT_TOKEN and "
                "OWNER_ID for private QR pairing."
            )
        logging.getLogger(__name__).warning(
            "Telegram session is unauthorized. Returning to private owner pairing."
        )
        # Leave the file in place until pair() saves a verified replacement.
        session = None


async def run_session(session, api_id, api_hash, owner):
    """Return False only when Telegram no longer accepts this session."""
    import userbot

    client = TelegramClient(session, api_id, api_hash)
    try:
        await client.connect()
        me = await client.get_me()
        if me is None:
            return False
        if me.bot:
            raise ConfigError("Expected a user session, got a bot account.")
        if owner and me.id != owner:
            raise ConfigError("Session does not match OWNER_ID.")
        await userbot.main(client)
        return True
    except (AuthKeyUnregisteredError, SessionExpiredError, SessionRevokedError):
        return False
    finally:
        await client.disconnect()


async def serve(local_login):
    if sys.platform != "win32":
        asyncio.get_running_loop().add_signal_handler(
            signal.SIGTERM, asyncio.current_task().cancel
        )
    await run(local_login)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--login", action="store_true", help="Sign in locally and exit."
    )
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        asyncio.run(serve(parser.parse_args().login))
    except (KeyboardInterrupt, asyncio.CancelledError):
        return
    except ConfigError as exc:
        raise SystemExit(str(exc)) from None
    except OSError as exc:
        raise SystemExit(
            f"Check network and data directory access ({type(exc).__name__})."
        ) from None
    except (RPCError, TelegramError, ValueError, RuntimeError) as exc:
        # API exceptions can include bot tokens or request URLs.
        raise SystemExit(
            f"Worker failed ({type(exc).__name__}). Check Telegram credentials and connectivity."
        ) from None


if __name__ == "__main__":
    main()
