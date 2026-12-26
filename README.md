# ABDUL MD userbot

Run a single Python 3.12 worker. The worker loads the Telegram session, checks the account, and then registers the userbot commands. Use `.menu` and `.ping` in Saved Messages for a quick check.

## Setup

Create a Telegram application at [my.telegram.org](https://my.telegram.org). Copy `.env.example` to `.env` locally or use the deployment service's private variables. Set your own `API_ID` and `API_HASH`. The previous embedded defaults have been removed.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python start.py
```

Choose a login method before starting the worker.

- **Existing session** — Set `SESSION_STRING` to your Telethon StringSession. No bot token is required. If you set `OWNER_ID`, the account must match it.
- **Private QR pairing** — Leave `SESSION_STRING` empty. Set `BOT_TOKEN` and your numeric Telegram user ID in `OWNER_ID`. Start the worker, then send `/qr` to your bot in a private chat. Approve the code from your own Telegram device. After the account matches, the pairing bot stops and the userbot starts. Request another code if the first expires.
- **Local login or two-step verification** — Run `python start.py --login` in your own interactive terminal and follow Telethon's prompts. Then run `python start.py`. For a remote worker, you can transfer the contents of the resulting `userbot.session` file to the private `SESSION_STRING` variable. Stop the local worker first.

The session file contains a login credential. Keep it private. Never send passwords, verification codes or session strings in chat. The old `/password` command is removed. If you previously shared a session, terminate that session in Telegram's Devices settings before pairing again.

## Deployment

The Railway and Nixpacks start command uses `/opt/venv/bin/python start.py`. The Dockerfile installs into the same environment. Run one replica. For QR pairing or persistent menu settings, mount a writable volume and set `DATA_DIR` to its path, for example `/data`. Otherwise the default is the working directory.

`SESSION_STRING` takes precedence over `DATA_DIR/userbot.session`. If the active session has expired, stop the worker, clear the invalid value or remove the expired file, and pair again. Unattended startup never waits for terminal input.

## Audio and settings

- For local `.play`, install FFmpeg (including ffprobe) and Node.js 22 or Deno. The deployment configurations include these dependencies.
- If a download needs cookies, supply a private Netscape-format file via `YT_COOKIES_FILE` or its contents via `YT_COOKIES`. The worker tries public access first and uses an isolated temporary copy for retries.
- Menu pictures and audio are limited to 10 MiB each. Changes are stored in `DATA_DIR/settings.json`. The chat toggles reset on restart. Use care with `.delspam on` because it deletes other people's messages.

## Offline checks

Run `python -m unittest -v` and `python -m pip check`. Tests use simulated Telegram and YouTube responses. The audio test converts a generated tone to MP3 when FFmpeg and ffprobe are on PATH.
