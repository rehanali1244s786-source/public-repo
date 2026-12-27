"""Offline regression tests. Never connect to a Telegram account or YouTube."""

import asyncio
import io
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

import yt_dlp
from telegram.ext import Application
from telethon import TelegramClient, errors, events
from telethon.crypto import AuthKey
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession
from telethon.tl import types
from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP

import config
import pair_bot
import start
import userbot

ENV = {"API_ID": "123", "API_HASH": "a" * 32}


def example_session():
    session = StringSession()
    session.set_dc(2, "192.0.2.1", 443)
    session.auth_key = AuthKey(b"x" * 256)
    return session


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "userbot.session"
        for module in (config, pair_bot, start):
            self.enterContext(patch.object(module, "SESSION_FILE", self.path))
        self.enterContext(
            patch.object(userbot, "SETTINGS_FILE", self.directory / "settings.json")
        )
        self.enterContext(
            patch.object(userbot, "SETTINGS", userbot.DEFAULT_SETTINGS.copy())
        )
        self.message = AsyncMock()

    async def test_bad_config(self):
        for key, value in (
            ("API_ID", "-1"),
            ("API_HASH", "secret"),
            ("OWNER_ID", "0"),
            ("SESSION_STRING", "1short"),
            ("SESSION_STRING", "1" + "A" * 352),
        ):
            with (
                self.subTest(key=key),
                patch.dict(os.environ, {key: value}),
                self.assertRaisesRegex(config.ConfigError, key),
            ):
                await start.run()

    async def test_no_session_requires_pair_config(self):
        with self.assertRaisesRegex(config.ConfigError, "BOT_TOKEN"):
            await start.run()

    async def test_local_login_saves_and_exits(self):
        client = AsyncMock()
        client.session = example_session()
        client.get_me.return_value = Obj(id=12, bot=False)
        with (
            patch.object(start.sys.stdin, "isatty", return_value=True),
            patch.object(start, "TelegramClient", return_value=client),
        ):
            await start.run(local_login=True)
        client.start.assert_awaited_once()
        client.disconnect.assert_awaited_once()
        client.run_until_disconnected.assert_not_called()
        self.assertEqual(config.read_session().save(), client.session.save())

    async def test_qr_hands_off_to_worker(self):
        os.environ.update(BOT_TOKEN="12345:test", OWNER_ID="12")
        session = example_session()
        client = AsyncMock()
        client.get_me.return_value = Obj(id=12, bot=False)
        with (
            patch.object(pair_bot, "pair", return_value=session) as pair,
            patch.object(start, "TelegramClient", return_value=client) as factory,
            patch.object(userbot, "main") as main,
        ):
            await start.run()
        pair.assert_awaited_once_with("12345:test", 12, 123, ENV["API_HASH"])
        factory.assert_called_once_with(session, 123, ENV["API_HASH"])
        main.assert_awaited_once_with(client)
        client.disconnect.assert_awaited_once()

    async def test_session_without_bot_token(self):
        client = AsyncMock()
        client.get_me.return_value = Obj(id=12, bot=False)
        os.environ["SESSION_STRING"] = example_session().save()
        with (
            patch.object(start, "TelegramClient", return_value=client),
            patch.object(pair_bot, "pair") as pair,
            patch.object(userbot, "main") as main,
        ):
            await start.run()
            pair.assert_not_called()
            main.assert_awaited_once_with(client)
            client.start.assert_not_called()
            client.disconnect.assert_awaited_once()

    async def test_rejected_sessions_disconnect_without_prompt(self):
        os.environ["OWNER_ID"] = "12"
        config.write_private(self.path, example_session().save())
        for account in (None, Obj(id=12, bot=True), Obj(id=13, bot=False)):
            client = AsyncMock()
            client.get_me.return_value = account
            with (
                patch.object(start, "TelegramClient", return_value=client),
                self.assertRaises(config.ConfigError),
            ):
                await start.run()
            client.start.assert_not_called()
            client.disconnect.assert_awaited_once()

    async def test_repair_expired_file_at_startup_or_while_running(self):
        os.environ.update(BOT_TOKEN="12345:test", OWNER_ID="12")
        owner = Obj(id=12, bot=False)
        old = example_session().save()
        fresh = example_session()
        fresh.auth_key = AuthKey(b"y" * 256)
        for failure in (
            None,
            errors.AuthKeyUnregisteredError,
            errors.SessionRevokedError,
            errors.SessionExpiredError,
        ):
            config.write_private(self.path, old)
            first, second = AsyncMock(), AsyncMock()
            first.add_event_handler = Mock()
            second.add_event_handler = Mock()
            first.get_me.return_value = owner if failure else None
            second.get_me.return_value = owner
            if failure:
                first.run_until_disconnected.side_effect = failure(request=None)

            async def repair(*args):
                first.disconnect.assert_awaited_once()
                self.assertEqual(self.path.read_text(), old)
                config.write_private(self.path, fresh.save())
                return fresh

            with (
                self.subTest(failure=failure),
                patch.object(
                    start, "TelegramClient", side_effect=[first, second]
                ) as factory,
                patch.object(pair_bot, "pair", side_effect=repair) as pair,
                self.assertLogs(start.__name__, level="WARNING"),
            ):
                await start.run()
                pair.assert_awaited_once_with("12345:test", 12, 123, ENV["API_HASH"])
                factory.assert_called_with(fresh, 123, ENV["API_HASH"])
                if failure:
                    first.run_until_disconnected.assert_awaited_once()
                else:
                    first.run_until_disconnected.assert_not_called()
                second.run_until_disconnected.assert_awaited_once()
                second.disconnect.assert_awaited_once()
                self.assertEqual(config.read_session().save(), fresh.save())

    async def test_expired_environment_session_is_not_shadowed_by_qr(self):
        os.environ.update(
            BOT_TOKEN="12345:test", OWNER_ID="12", SESSION_STRING=example_session().save()
        )
        client = AsyncMock()
        client.get_me.return_value = None
        with (
            patch.object(start, "TelegramClient", return_value=client),
            patch.object(pair_bot, "pair") as pair,
            self.assertRaisesRegex(config.ConfigError, "SESSION_STRING"),
        ):
            await start.run()
        pair.assert_not_called()
        client.disconnect.assert_awaited_once()
        self.assertFalse(self.path.exists())

    async def test_pairing_does_not_mask_account_or_network_errors(self):
        os.environ.update(BOT_TOKEN="12345:test", OWNER_ID="12")
        old = example_session().save()
        config.write_private(self.path, old)
        for result, expected in (
            (Obj(id=13, bot=False), config.ConfigError),
            (Obj(id=12, bot=True), config.ConfigError),
            (OSError(), OSError),
            (asyncio.CancelledError(), asyncio.CancelledError),
        ):
            client = AsyncMock()
            client.get_me.side_effect = [result]
            with (
                self.subTest(result=result),
                patch.object(start, "TelegramClient", return_value=client),
                patch.object(pair_bot, "pair") as pair,
                self.assertRaises(expected),
            ):
                await start.run()
            pair.assert_not_called()
            client.disconnect.assert_awaited_once()
            self.assertEqual(self.path.read_text(), old)

    async def test_handlers_register_with_real_telethon(self):
        client = TelegramClient(example_session(), 123, ENV["API_HASH"])
        client.run_until_disconnected = AsyncMock()
        await userbot.main(client)
        handlers = client.list_event_handlers()
        self.assertEqual(len(handlers), 19)
        for fn, event in handlers:
            if not fn.__name__.endswith("_listener"):
                self.assertTrue(event.outgoing)

    async def scan(self, result):
        self.client = AsyncMock()
        self.client.session = example_session()
        wait = AsyncMock()
        if isinstance(result, Exception):
            wait.side_effect = result
        else:
            wait.return_value = result
        self.client.qr_login.return_value = Obj(url="test", wait=wait)
        with patch.object(pair_bot, "TelegramClient", return_value=self.client):
            return await pair_bot.scan(self.message, 12, 123, ENV["API_HASH"])

    async def test_pairing_writes_privately(self):
        session = await self.scan(Obj(id=12, bot=False))
        self.assertEqual(config.read_session().save(), session.save())
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertNotIn(session.save(), str(self.message.mock_calls))
        self.message.reply_photo.return_value.delete.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()

    async def test_wrong_account_is_logged_out(self):
        self.assertIsNone(await self.scan(Obj(id=13, bot=False)))
        self.client.log_out.assert_awaited_once()
        self.assertFalse(self.path.exists())

    async def test_expiry_and_2fa_cleanup(self):
        for error in (TimeoutError(), SessionPasswordNeededError(request=None)):
            self.assertIsNone(await self.scan(error))
            self.client.disconnect.assert_awaited_once()
            self.assertFalse(self.path.exists())
            self.assertNotIn("/password", str(self.message.mock_calls))

    async def test_owner_filter_and_shutdown(self):
        app = Application.builder().token("12345:test").build()
        handlers = []
        fake = AsyncMock()
        fake.add_handler = Mock(side_effect=handlers.append)
        fake.add_error_handler = Mock()
        fake.updater.running = True

        async def send_command(**kwargs):
            from telegram import Update

            handler = handlers[-1]
            for chat, uid, allowed in (
                ("private", 12, True),
                ("group", 12, False),
                ("private", 13, False),
            ):
                update = Update.de_json(
                    {
                        "update_id": 1,
                        "message": {
                            "message_id": 1,
                            "date": 1,
                            "chat": {"id": 12, "type": chat},
                            "from": {"id": uid, "first_name": "Test", "is_bot": False},
                        },
                    },
                    app.bot,
                )
                self.assertEqual(bool(handler.filters.check_update(update)), allowed)
            await handler.callback(Obj(message=self.message), None)
            await handler.callback(Obj(message=self.message), None)

        fake.updater.start_polling.side_effect = send_command
        with (
            patch.object(Application, "builder") as builder,
            patch.object(pair_bot, "scan", return_value=example_session()) as scan,
        ):
            builder.return_value.token.return_value.build.return_value = fake
            await asyncio.wait_for(pair_bot.pair("test", 12, 123, ENV["API_HASH"]), 2)
            scan.assert_awaited_once()
            fake.updater.stop.assert_awaited_once()
            fake.stop.assert_awaited_once()

    async def test_failed_save_does_not_claim_success(self):
        with (
            patch.object(userbot, "write_private", side_effect=PermissionError()),
            self.assertLogs("userbot", level="ERROR"),
        ):
            await userbot.update_settings(self.message, "success", name="new")
        self.assertEqual(userbot.SETTINGS, userbot.DEFAULT_SETTINGS)
        self.assertIn("not saved", self.message.reply.call_args.args[0])

    async def test_media_validation_and_reload(self):
        reply = Obj(
            file=Obj(mime_type="audio/mpeg", size=3, ext=".mp3"), media=object()
        )
        self.message.get_reply_message.return_value = reply
        self.message.client.download_media.return_value = b"abc"
        await userbot.botpic(self.message)
        self.message.client.download_media.assert_not_called()
        await userbot.botmusic(self.message)
        self.assertEqual(userbot.load_settings()["music_b64"], "YWJj")
        await userbot.botmusic_clear(self.message)
        self.assertEqual(userbot.load_settings()["music_b64"], "")

    async def test_status_failure_does_not_cancel_upload(self):
        event = self.message
        event.pattern_match = Mock()
        event.pattern_match.group.return_value = "test"
        event.reply.return_value.edit.side_effect = ValueError()
        with patch.object(
            userbot, "_yt_search_and_mp3", return_value=("song", "a.mp3")
        ):
            await userbot.play(event)
        event.client.send_file.assert_awaited_once()


class AudioTests(unittest.TestCase):
    def test_empty_search(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(
                yt_dlp.YoutubeDL, "extract_info", return_value={"entries": []}
            ),
            patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"),
            self.assertRaisesRegex(userbot.PlayError, "No matching"),
        ):
            userbot._yt_search_and_mp3("test", directory)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg"
    )
    def test_retry_and_real_mp3(self):
        def extract(ydl, url, download):
            if "cookiefile" not in ydl.params:
                raise yt_dlp.utils.DownloadError("test failure")
            cookie = Path(ydl.params["cookiefile"])
            self.assertEqual(cookie.parent.name, "signed")
            self.assertEqual(cookie.stat().st_mode & 0o077, 0)
            wav = ydl.params["outtmpl"]["default"].replace("%(ext)s", "wav")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=duration=0.2",
                    wav,
                ],
                check=True,
            )
            FFmpegExtractAudioPP(ydl, preferredcodec="mp3").run(
                {"filepath": wav, "ext": "wav"}
            )
            return {"entries": [{"title": "tone"}]}

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(yt_dlp.YoutubeDL, "extract_info", extract),
            patch.object(userbot, "YT_COOKIES", "# Netscape HTTP Cookie File"),
            self.assertLogs("userbot", level="WARNING"),
        ):
            title, audio = userbot._yt_search_and_mp3("tone", directory)
            self.assertEqual(title, "tone")
            self.assertGreater(Path(audio).stat().st_size, 0)


class ViewCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(userbot, "AUTOVIEW", {}))
        self.client = AsyncMock()
        self.client.get_me.return_value = Obj(user_id=1)
        self.message = Obj(
            client=self.client,
            chat_id=2,
            id=45,
            out=False,
            media=Obj(ttl_seconds=10),
            photo=object(),
            document=None,
            noforwards=False,
        )
        self.command = Obj(
            chat_id=2,
            client=self.client,
            reply=AsyncMock(),
            get_reply_message=AsyncMock(return_value=self.message),
        )

    async def command_text(self, text, chat_id=2):
        self.command.chat_id = chat_id
        for handler in (userbot.view_once, userbot.autoview):
            pattern = events.list(handler)[0].pattern
            match = pattern(text)
            if match:
                self.command.pattern_match = match
                await handler(self.command)
                return self.command.reply.call_args.args[0]
        self.fail(f"Unhandled command {text}")

    async def test_status_does_not_enable(self):
        self.assertIn("OFF", await self.command_text(".autoview"))
        self.assertIn("OFF", await self.command_text(".AUTOVIEW status  "))
        self.assertEqual(userbot.AUTOVIEW, {})

    async def test_local_off_overrides_global(self):
        await self.command_text(".autoview on", 1)
        await self.command_text(".autoview off", 2)
        self.assertIn("OFF", await self.command_text(".autoview", 2))
        self.assertIn("ON", await self.command_text(".autoview", 3))
        await userbot.autoview_listener(self.message)
        self.client.download_media.assert_not_awaited()

    async def test_global_off_stops_all_chats(self):
        await self.command_text(".autoview on", 2)
        await self.command_text(".autoview on", 1)
        await self.command_text(".autoview off", 1)
        self.assertIn("OFF", await self.command_text(".autoview", 2))
        self.assertFalse(userbot.AUTOVIEW)

    async def test_ignore_outgoing_and_protected_media(self):
        await self.command_text(".autoview on")
        self.message.out = True
        await userbot.autoview_listener(self.message)
        self.message.out = False
        self.message.noforwards = True
        await userbot.autoview_listener(self.message)
        self.assertIn("protected", await self.command_text(".vv"))
        self.client.download_media.assert_not_awaited()

    async def test_no_reply_and_missing_media(self):
        self.command.get_reply_message.return_value = None
        self.assertIn("Reply", await self.command_text(".vv"))
        self.command.get_reply_message.return_value = self.message
        self.message.photo = None
        self.assertIn("expired", await self.command_text(".VV "))
        self.client.download_media.assert_not_awaited()

    async def test_lookup_failure(self):
        self.command.get_reply_message.side_effect = OSError("offline")
        self.assertIn("Could not", await self.command_text(".vv"))
        self.client.get_me.side_effect = OSError("offline")
        self.assertIn("No settings changed", await self.command_text(".autoview on"))
        self.assertFalse(userbot.AUTOVIEW)

    async def test_no_empty_uploads(self):
        self.client.download_media.return_value = io.BytesIO()
        self.assertIn("unavailable", await self.command_text(".vv"))
        await self.command_text(".autoview on")
        await userbot.autoview_listener(self.message)
        self.client.send_file.assert_not_awaited()

    async def test_switch_off_during_download(self):
        await self.command_text(".autoview on")

        async def disable(*args, **kwargs):
            await self.command_text(".autoview off")
            return io.BytesIO(b"sample")

        self.client.download_media.side_effect = disable
        await userbot.autoview_listener(self.message)
        self.client.send_file.assert_not_awaited()

    async def test_manual_reply_stays_in_source_chat(self):
        self.client.download_media.return_value = io.BytesIO(b"sample")
        self.command.pattern_match = events.list(userbot.view_once)[0].pattern(".vv")
        await userbot.view_once(self.command)
        self.client.send_file.assert_awaited_once()
        sent = self.client.send_file.await_args
        self.assertEqual(sent.args[0], self.command.chat_id)
        self.assertEqual(sent.kwargs["reply_to"], self.message.id)

    async def test_auto_destination_tracks_mode(self):
        self.client.download_media.return_value = io.BytesIO(b"sample")
        for chat_id, target in [(2, 2), (1, "me")]:
            await self.command_text(".autoview on", chat_id)
            await userbot.autoview_listener(self.message)
            self.client.send_file.assert_awaited_once()
            self.assertEqual(self.client.send_file.await_args.args[0], target)
            self.client.send_file.reset_mock()


class ResponseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(userbot.MENU_REFS, clear=True))
        self.enterContext(patch.dict(userbot.SONG_REFS, clear=True))
        self.enterContext(
            patch.object(userbot, "SETTINGS", userbot.DEFAULT_SETTINGS.copy())
        )
        self.enterContext(patch.object(userbot, "SETTINGS_LOCK", asyncio.Lock()))
        self.event = Obj(
            chat_id=7,
            id=30,
            reply=AsyncMock(),
            client=AsyncMock(),
            pattern_match=Mock(),
            reply_to_msg_id=29,
            reply_to=None,
        )
        self.event.pattern_match.group.return_value = "song"
        self.photo = types.InputMediaPhoto(types.InputPhoto(7, 8, b"reference"))
        self.audio = types.InputMediaDocument(types.InputDocument(9, 10, b"audio"))
        self.send = self.event.client.send_file

    async def test_cold_menu_replies_while_picture_uploads(self):
        userbot.SETTINGS["pic_b64"] = "YWJj"
        text_ready = asyncio.Event()

        async def reply(text):
            self.assertIn(".ping", text)
            text_ready.set()

        async def upload(*args, **kwargs):
            await text_ready.wait()
            return Obj(media=self.photo)

        self.event.reply.side_effect = reply
        self.send.side_effect = upload
        await asyncio.wait_for(userbot.menu(self.event), 2)
        self.assertIs(userbot.MENU_REFS["pic_b64"], self.photo)

    async def test_menu_reuses_refs_until_branding_changes(self):
        userbot.SETTINGS.update(pic_b64="YWJj", music_b64="YWJj")
        self.send.side_effect = [
            Obj(media=self.photo),
            Obj(media=self.audio),
            None,
            None,
        ]
        await userbot.menu(self.event)
        await userbot.menu(self.event)
        self.assertIs(self.send.await_args_list[2].args[1], self.photo)
        self.assertIn(".ping", self.send.await_args_list[2].kwargs["caption"])
        self.assertIs(self.send.await_args_list[3].args[1], self.audio)
        with patch.object(userbot, "write_private"):
            await userbot.botpic_clear(self.event)
        self.assertNotIn("pic_b64", userbot.MENU_REFS)
        self.assertIn("music_b64", userbot.MENU_REFS)

    async def test_expired_photo_is_uploaded_again(self):
        userbot.SETTINGS["pic_b64"] = "YWJj"
        userbot.MENU_REFS["pic_b64"] = self.photo
        self.send.side_effect = [
            errors.FileReferenceExpiredError(request=None),
            Obj(media=self.photo),
        ]
        await userbot.menu(self.event)
        self.assertEqual(self.send.await_count, 2)
        self.assertEqual(self.send.await_args.args[1].getvalue(), b"abc")

    async def test_search_does_not_wait_for_status_reply(self):
        uploaded = asyncio.Event()

        async def reply(*args, **kwargs):
            await uploaded.wait()
            return AsyncMock()

        async def upload(*args, **kwargs):
            uploaded.set()
            return Obj(media=self.audio)

        self.send.side_effect = upload
        self.event.reply.side_effect = reply
        with patch.object(
            userbot, "_yt_search_and_mp3", return_value=("track", "fake.mp3")
        ):
            await asyncio.wait_for(userbot.play(self.event), 2)
        self.assertTrue(uploaded.is_set())

    async def test_song_cache_scoped_to_chat_and_query(self):
        self.send.return_value = Obj(media=self.audio)
        with patch.object(
            userbot, "_yt_search_and_mp3", return_value=("track", "fake.mp3")
        ) as search:
            await userbot.play(self.event)
            await userbot.play(self.event)
            self.assertIs(self.send.await_args.args[1], self.audio)
            self.assertEqual(search.call_count, 1)
            self.event.chat_id = 8
            await userbot.play(self.event)
            self.event.pattern_match.group.return_value = "different"
            await userbot.play(self.event)
            self.assertEqual(search.call_count, 3)

    async def test_expired_and_stale_song_refs(self):
        self.send.side_effect = [
            Obj(media=self.audio),
            errors.FileReferenceExpiredError(request=None),
            Obj(media=self.audio),
            Obj(media=self.audio),
        ]
        with patch.object(
            userbot, "_yt_search_and_mp3", return_value=("track", "fake.mp3")
        ) as search:
            await userbot.play(self.event)
            await userbot.play(self.event)
            self.assertEqual(search.call_count, 2)
            userbot.SONG_REFS[(7, "song")] = (0, self.audio, "old")
            await userbot.play(self.event)
            self.assertEqual(search.call_count, 3)

    async def test_pin_uses_local_id_and_rejects_cross_chat_reply(self):
        await userbot.pin(self.event)
        self.event.client.pin_message.assert_awaited_once_with(7, 29)
        self.event.reply_to = Obj(reply_to_peer_id=types.PeerUser(8))
        await userbot.pin(self.event)
        self.event.client.pin_message.assert_awaited_once()

    async def test_settings_writes_keep_order_and_do_not_block_replies(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()
        snapshots = []

        def slow_write(updated):
            snapshots.append(updated)
            loop.call_soon_threadsafe(started.set)
            if not release.wait(timeout=3):
                raise AssertionError("Worker loop was blocked")

        with patch.object(userbot, "_save_settings", slow_write):
            first = asyncio.create_task(
                userbot.update_settings(self.event, "saved", name="first")
            )
            try:
                await asyncio.wait_for(started.wait(), 2)
                second = asyncio.create_task(
                    userbot.update_settings(self.event, "saved", bio="second")
                )
                await userbot.ping(self.event)
                self.event.reply.assert_awaited_once_with("Pong!")
            finally:
                release.set()
            await asyncio.gather(first, second)
        self.assertEqual(snapshots[-1]["name"], "first")
        self.assertEqual(snapshots[-1]["bio"], "second")
