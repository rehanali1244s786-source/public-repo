#!/usr/bin/env python3
"""Railway entrypoint. Runs pair bot until session is valid, then userbot."""
import logging
import os
import threading
from dotenv import load_dotenv
from telethon.sessions import StringSession

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("start")

SESSION_STRING = os.getenv("SESSION_STRING", "").strip()


def session_is_valid(s: str) -> bool:
    if not s or len(s) < 50:
        return False
    try:
        StringSession(s)
        return True
    except Exception:
        return False


def main():
    if not session_is_valid(SESSION_STRING):
        logger.warning(
            "SESSION_STRING missing or invalid — pair bot only. "
            "Pair first, then set SESSION_STRING in Railway Variables."
        )
        import pair_bot
        pair_bot.main()
        return

    logger.info("Valid session found. Starting pair bot + userbot.")
    import pair_bot
    import userbot

    def run_pair():
        try:
            pair_bot.main()
        except Exception:
            logger.exception("pair bot crashed")

    t = threading.Thread(target=run_pair, daemon=True)
    t.start()

    userbot.client.loop.run_until_complete(userbot.main())


if __name__ == "__main__":
    main()