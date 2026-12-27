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

`SESSION_STRING` takes precedence over `DATA_DIR/userbot.session`. If Telegram rejects that variable, replace it or unset it and restart with private QR pairing configured.

With `SESSION_STRING` empty and both `BOT_TOKEN` and `OWNER_ID` set, the worker returns to private pairing if Telegram rejects the saved login at startup or reports a lost session while running. Wait for the log message “Waiting for a private /qr” and send `/qr` in the bot's private chat. The old file stays in place until the owner completes pairing. Chat toggles and media caches reset when the new worker starts. A mismatched account or malformed session still requires manual correction. Unattended startup never waits for terminal input.

## Audio and settings

- For local `.play`, install FFmpeg (including ffprobe) and Node.js 22 or Deno. The deployment configurations include these dependencies.
- If a download needs cookies, supply a private Netscape-format file via `YT_COOKIES_FILE` or its contents via `YT_COOKIES`. The worker tries public access first and uses an isolated temporary copy for retries.
- Menu pictures and audio are limited to 10 MiB each. Changes are stored in `DATA_DIR/settings.json`. The chat toggles reset on restart. Use care with `.delspam on` because it deletes other people's messages.

## Response time

- `.menu` sends the command list while a new picture uploads. Later requests can send the picture with the list in its caption. Changing the picture or music clears its saved Telegram file reference.
- `.play` starts searching while the status message is being sent. Repeating the same query in the same chat within five minutes can reuse the uploaded audio. The worker holds up to 32 recent query and file references in memory. A restart clears them.
- `.ping` replies with “Pong!” and then adds the measured time for that reply. This measures the worker’s round trip to Telegram. Client display time, uploads and YouTube searches can take longer.

## Offline checks

Run `python -m unittest -v` and `python -m pip check`. Tests use simulated Telegram and YouTube responses. The audio test converts a generated tone to MP3 when FFmpeg and ffprobe are on PATH.

## View commands

- Reply with `.vv` to request a copy in the same chat. Missing, expired or protected attachments are skipped.
- Send `.autoview` or `.autoview status` to check the current state and destination.
- In a regular chat, `.autoview on` enables automatic replies to incoming view-once media in that chat. Use only with the sender's permission. `.autoview off` excludes that chat even when global mode is on.
- In Saved Messages, `.autoview on` enables global mode with Saved Messages as the destination. `.autoview off` there clears every chat setting and stops automatic replies everywhere.

Autoview starts off after each restart. Both commands depend on media still being available to Telegram.
