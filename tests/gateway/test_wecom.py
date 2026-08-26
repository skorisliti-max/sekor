"""Tests for the WeCom platform adapter."""

import asyncio
import base64
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gateway.config import PlatformConfig
from gateway.platforms.base import SendResult


class TestWeComRequirements:
    def test_returns_false_without_aiohttp(self, monkeypatch):
        monkeypatch.setattr("plugins.platforms.wecom.adapter.AIOHTTP_AVAILABLE", False)
        monkeypatch.setattr("plugins.platforms.wecom.adapter.HTTPX_AVAILABLE", True)
        from plugins.platforms.wecom.adapter import check_wecom_requirements

        assert check_wecom_requirements() is False


class TestWeComAdapterInit:
    def test_declares_non_editable_message_capability(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        assert WeComAdapter.SUPPORTS_MESSAGE_EDITING is False


class TestWeComAdapterAuthzScope:
    """dm_policy/allowlist reads must honor the profile secret scope under
    multiplexing (#93522): a secondary profile's own scope is authoritative
    and must not inherit the default profile's process-env authorization."""

    @pytest.fixture()
    def multiplex_on(self):
        from agent import secret_scope

        previous = secret_scope.is_multiplex_active()
        secret_scope.set_multiplex_active(True)
        try:
            yield
        finally:
            secret_scope.set_multiplex_active(previous)

    def test_scoped_construction_reads_authz_from_scope_not_environ(self, multiplex_on, monkeypatch):
        from agent import secret_scope
        from plugins.platforms.wecom.adapter import WeComAdapter

        monkeypatch.setenv("WECOM_DM_POLICY", "pairing")
        monkeypatch.setenv("WECOM_ALLOWED_USERS", "default-user")
        token = secret_scope.set_secret_scope(
            {"WECOM_DM_POLICY": "allowlist", "WECOM_ALLOWED_USERS": "scoped-user"}
        )
        try:
            adapter = WeComAdapter(PlatformConfig(enabled=True))
        finally:
            secret_scope.reset_secret_scope(token)
        assert adapter._dm_policy == "allowlist"
        assert adapter._allow_from == ["scoped-user"]

    def test_scoped_miss_does_not_admit_default_profiles_allowlist(self, multiplex_on, monkeypatch):
        from agent import secret_scope
        from plugins.platforms.wecom.adapter import WeComAdapter

        monkeypatch.setenv("WECOM_DM_POLICY", "allowlist")
        monkeypatch.setenv("WECOM_ALLOWED_USERS", "default-user")
        token = secret_scope.set_secret_scope({"SOMETHING_ELSE": "x"})
        try:
            adapter = WeComAdapter(PlatformConfig(enabled=True))
        finally:
            secret_scope.reset_secret_scope(token)
        assert adapter._dm_policy == "pairing"
        assert adapter._allow_from == []


class TestWeComConnect:

    @pytest.mark.asyncio
    async def test_connect_records_handshake_failure_details(self, monkeypatch):
        import plugins.platforms.wecom.adapter as wecom_module
        from plugins.platforms.wecom.adapter import WeComAdapter

        class DummyClient:
            async def aclose(self):
                return None

        monkeypatch.setattr(wecom_module, "AIOHTTP_AVAILABLE", True)
        monkeypatch.setattr(wecom_module, "HTTPX_AVAILABLE", True)
        monkeypatch.setattr(
            wecom_module,
            "httpx",
            SimpleNamespace(AsyncClient=lambda **kwargs: DummyClient()),
        )

        adapter = WeComAdapter(
            PlatformConfig(enabled=True, extra={"bot_id": "bot-1", "secret": "secret-1"})
        )
        adapter._open_connection = AsyncMock(side_effect=RuntimeError("invalid secret (errcode=40013)"))

        success = await adapter.connect()

        assert success is False
        assert adapter.has_fatal_error is True
        assert adapter.fatal_error_code == "wecom_connect_error"
        assert "invalid secret" in (adapter.fatal_error_message or "")


class TestWeComQrScan:
    @patch("plugins.platforms.wecom.adapter.time")
    @patch("plugins.platforms.wecom.adapter.json.loads")
    @patch("plugins.platforms.wecom.adapter.logger")
    @patch("urllib.request.urlopen")
    @patch("urllib.request.Request")
    def test_qr_scan_timeout_uses_monotonic_clock(
        self,
        mock_request,
        mock_urlopen,
        _mock_logger,
        mock_json_loads,
        mock_time,
    ):
        from plugins.platforms.wecom.adapter import qr_scan_for_bot_info

        generate_resp = MagicMock()
        generate_resp.read.return_value = b'{"data":{"scode":"abc","auth_url":"https://example.com/qr"}}'
        generate_resp.__enter__.return_value = generate_resp
        generate_resp.__exit__.return_value = False

        poll_resp = MagicMock()
        poll_resp.read.return_value = b'{"data":{"status":"pending"}}'
        poll_resp.__enter__.return_value = poll_resp
        poll_resp.__exit__.return_value = False

        mock_urlopen.side_effect = [generate_resp, poll_resp]
        mock_json_loads.side_effect = [
            {"data": {"scode": "abc", "auth_url": "https://example.com/qr"}},
            {"data": {"status": "pending"}},
        ]
        mock_time.monotonic.side_effect = [1000, 1000.2, 1001.1]
        mock_time.time.side_effect = [1000, 900, 901, 902]
        mock_time.sleep = MagicMock()

        with patch("builtins.print"), patch.dict("sys.modules", {"qrcode": None}):
            result = qr_scan_for_bot_info(timeout_seconds=1)

        assert result is None
        assert mock_urlopen.call_count == 2


class TestWeComReplyMode:

    @pytest.mark.asyncio
    async def test_send_image_file_uses_passive_reply_media_when_reply_context_exists(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._reply_req_ids["msg-1"] = "req-1"
        adapter._prepare_outbound_media = AsyncMock(
            return_value={
                "data": b"image-bytes",
                "content_type": "image/png",
                "file_name": "demo.png",
                "detected_type": "image",
                "final_type": "image",
                "rejected": False,
                "reject_reason": None,
                "downgraded": False,
                "downgrade_note": None,
            }
        )
        adapter._upload_media_bytes = AsyncMock(return_value={"media_id": "media-1", "type": "image"})
        adapter._send_reply_request = AsyncMock(
            return_value={"headers": {"req_id": "req-1"}, "errcode": 0}
        )

        result = await adapter.send_image_file("chat-123", "/tmp/demo.png", reply_to="msg-1")

        assert result.success is True
        adapter._send_reply_request.assert_awaited_once()
        args = adapter._send_reply_request.await_args.args
        assert args[0] == "req-1"
        assert args[1] == {"msgtype": "image", "image": {"media_id": "media-1"}}


class TestExtractText:

    def test_extracts_mixed_text(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        body = {
            "msgtype": "mixed",
            "mixed": {
                "msg_item": [
                    {"msgtype": "text", "text": {"content": "part1"}},
                    {"msgtype": "image", "image": {"url": "https://example.com/x.png"}},
                    {"msgtype": "text", "text": {"content": "part2"}},
                ]
            },
        }
        text, _reply_text = WeComAdapter._extract_text(body)
        assert text == "part1\npart2"


class TestCallbackDispatch:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("cmd", ["aibot_msg_callback", "aibot_callback"])
    async def test_dispatch_accepts_new_and_legacy_callback_cmds(self, cmd):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._on_message = AsyncMock()

        await adapter._dispatch_payload({"cmd": cmd, "headers": {"req_id": "req-1"}, "body": {}})

        adapter._on_message.assert_awaited_once()


class TestPolicyHelpers:

    def test_dm_allowlist_honors_env_only_allowed_users(self, monkeypatch):
        """Env-only setup (WECOM_DM_POLICY + WECOM_ALLOWED_USERS, no config
        ``extra``) must populate the DM allowlist. Otherwise ``dm_policy:
        allowlist`` runs with an empty allowlist and drops every listed user
        at intake — the documented env vars become no-ops."""
        from plugins.platforms.wecom.adapter import WeComAdapter

        monkeypatch.setenv("WECOM_DM_POLICY", "allowlist")
        monkeypatch.setenv("WECOM_ALLOWED_USERS", "user-1, user-2")

        adapter = WeComAdapter(PlatformConfig(enabled=True))

        assert adapter._dm_policy == "allowlist"
        assert adapter._allow_from == ["user-1", "user-2"]
        assert adapter._is_dm_allowed("user-1") is True
        assert adapter._is_dm_allowed("user-2") is True
        assert adapter._is_dm_allowed("stranger") is False


    def test_pairing_group_policy_blocks_without_explicit_group_allow_from(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(
            PlatformConfig(enabled=True, extra={"group_policy": "pairing"})
        )

        assert adapter._is_group_allowed("group-1", "user-1") is False


class TestMediaHelpers:
    def test_detect_wecom_media_type(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        assert WeComAdapter._detect_wecom_media_type("image/png") == "image"
        assert WeComAdapter._detect_wecom_media_type("video/mp4") == "video"
        assert WeComAdapter._detect_wecom_media_type("audio/amr") == "voice"
        assert WeComAdapter._detect_wecom_media_type("application/pdf") == "file"

    def test_voice_non_amr_downgrades_to_file(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        result = WeComAdapter._apply_file_size_limits(128, "voice", "audio/mpeg")

        assert result["final_type"] == "file"
        assert result["downgraded"] is True
        assert "AMR" in (result["downgrade_note"] or "")


class TestMediaUpload:


    @pytest.mark.asyncio
    async def test_download_remote_bytes_blocks_connect_time_rebind(self, monkeypatch):
        import httpcore
        from httpcore._backends.auto import AutoBackend
        from plugins.platforms.wecom.adapter import WeComAdapter
        from tools.url_safety import SSRFConnectionBlocked

        for proxy_var in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        ):
            monkeypatch.delenv(proxy_var, raising=False)

        answers = iter(("93.184.216.34", "169.254.169.254"))

        def fake_getaddrinfo(_host, port, *_args, **_kwargs):
            ip = next(answers)
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))
            ]

        connect_attempts = []

        async def fake_connect_tcp(
            _self,
            host,
            port,
            timeout=None,
            local_address=None,
            socket_options=None,
        ):
            connect_attempts.append((host, port))
            raise httpcore.ConnectError("stop before network")

        monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        monkeypatch.setattr(AutoBackend, "connect_tcp", fake_connect_tcp)

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        with pytest.raises(SSRFConnectionBlocked):
            await adapter._download_remote_bytes(
                "http://rebind.example/file.bin", max_bytes=1024
            )

        assert connect_attempts == []


class TestSend:


    @pytest.mark.asyncio
    async def test_send_voice_sends_caption_and_downgrade_note(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._prepare_outbound_media = AsyncMock(
            return_value={
                "data": b"voice-bytes",
                "content_type": "audio/mpeg",
                "file_name": "voice.mp3",
                "detected_type": "voice",
                "final_type": "file",
                "rejected": False,
                "reject_reason": None,
                "downgraded": True,
                "downgrade_note": "语音格式 audio/mpeg 不支持，企微仅支持 AMR 格式，已转为文件格式发送",
            }
        )
        adapter._upload_media_bytes = AsyncMock(return_value={"media_id": "media-1", "type": "file"})
        adapter._send_media_message = AsyncMock(return_value={"headers": {"req_id": "req-media"}, "errcode": 0})
        adapter.send = AsyncMock(return_value=SendResult(success=True, message_id="msg-1"))

        result = await adapter.send_voice("chat-123", "/tmp/voice.mp3", caption="listen")

        assert result.success is True
        adapter._send_media_message.assert_awaited_once_with("chat-123", "file", "media-1")
        assert adapter.send.await_count == 2
        adapter.send.assert_any_await(chat_id="chat-123", content="listen", reply_to=None)
        adapter.send.assert_any_await(
            chat_id="chat-123",
            content="ℹ️ 语音格式 audio/mpeg 不支持，企微仅支持 AMR 格式，已转为文件格式发送",
            reply_to=None,
        )


class TestInboundMessages:
    @pytest.mark.asyncio
    async def test_on_message_builds_event(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(
            PlatformConfig(
                enabled=True,
                extra={"group_policy": "allowlist", "group_allow_from": ["group-1"]},
            )
        )
        adapter._text_batch_delay_seconds = 0  # disable batching for tests
        adapter.handle_message = AsyncMock()
        adapter._extract_media = AsyncMock(return_value=(["/tmp/test.png"], ["image/png"]))

        payload = {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-1"},
            "body": {
                "msgid": "msg-1",
                "chatid": "group-1",
                "chattype": "group",
                "from": {"userid": "user-1"},
                "msgtype": "text",
                "text": {"content": "hello"},
            },
        }

        await adapter._on_message(payload)

        adapter.handle_message.assert_awaited_once()
        event = adapter.handle_message.await_args.args[0]
        assert event.text == "hello"
        assert event.source.chat_id == "group-1"
        assert event.source.user_id == "user-1"
        assert event.media_urls == ["/tmp/test.png"]
        assert event.media_types == ["image/png"]


class TestWeComZombieSessionFix:
    """Tests for PR #11572 — device_id, markdown reply, group req_id fallback."""


    @pytest.mark.asyncio
    async def test_on_message_does_not_cache_blocked_sender_req_id(self):
        """Blocked chats shouldn't populate the proactive-send fallback cache."""
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(
            PlatformConfig(
                enabled=True,
                extra={"group_policy": "allowlist", "group_allow_from": ["group-ok"]},
            )
        )
        adapter.handle_message = AsyncMock()
        adapter._extract_media = AsyncMock(return_value=([], []))

        payload = {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-abc"},
            "body": {
                "msgid": "msg-1",
                "chatid": "group-blocked",
                "chattype": "group",
                "from": {"userid": "user-1"},
                "msgtype": "text",
                "text": {"content": "hi"},
            },
        }

        await adapter._on_message(payload)
        adapter.handle_message.assert_not_awaited()
        assert "group-blocked" not in adapter._last_chat_req_ids

    def test_remember_chat_req_id_is_bounded(self):
        from plugins.platforms.wecom.adapter import DEDUP_MAX_SIZE, WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        for i in range(DEDUP_MAX_SIZE + 50):
            adapter._remember_chat_req_id(f"chat-{i}", f"req-{i}")
        assert len(adapter._last_chat_req_ids) <= DEDUP_MAX_SIZE
        # The most recently remembered chat must still be present.
        latest = f"chat-{DEDUP_MAX_SIZE + 49}"
        assert adapter._last_chat_req_ids[latest] == f"req-{DEDUP_MAX_SIZE + 49}"


    @pytest.mark.asyncio
    async def test_proactive_group_send_falls_back_to_cached_req_id(self):
        """Sending into a group without reply_to should use the last cached
        req_id via APP_CMD_RESPONSE — WeCom AI Bots cannot initiate APP_CMD_SEND
        in group chats (errcode 600039)."""
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._last_chat_req_ids["group-1"] = "inbound-req-42"
        adapter._send_reply_request = AsyncMock(
            return_value={"headers": {"req_id": "inbound-req-42"}, "errcode": 0}
        )
        adapter._send_request = AsyncMock(
            return_value={"headers": {"req_id": "new"}, "errcode": 0}
        )

        result = await adapter.send("group-1", "ping", reply_to=None)

        assert result.success is True
        # Must route through reply (APP_CMD_RESPONSE), not proactive send.
        adapter._send_reply_request.assert_awaited_once()
        adapter._send_request.assert_not_awaited()
        args = adapter._send_reply_request.await_args.args
        assert args[0] == "inbound-req-42"
        assert args[1]["msgtype"] == "markdown"
        assert args[1]["markdown"]["content"] == "ping"


class TestTextBatchFlushRace:
    """Regression tests for the cancel-delivery race in _flush_text_batch.

    When asyncio.sleep() fires and Task.cancel() is called before the task
    runs, CPython sets _must_cancel but cannot cancel the already-done sleep
    future.  CancelledError is then delivered at the *next* await
    (handle_message), after the task has already popped the event — the
    superseding task sees an empty batch and silently drops the message.
    The fix adds a synchronous task-registry check between the sleep and
    the pop so a superseded task returns before touching the event.
    """

    @pytest.mark.asyncio
    async def test_superseded_task_does_not_pop_or_process_event(self):
        """A flush task that has been superseded must leave the event in the
        batch dict for the new task to handle."""
        from gateway.platforms.base import MessageEvent, MessageType
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._text_batch_delay_seconds = 0

        key = "test-session"
        event = MessageEvent(text="hello", message_type=MessageType.TEXT)
        adapter._pending_text_batches[key] = event

        handle_calls = []

        async def fake_handle(evt):
            handle_calls.append(evt)

        adapter.handle_message = fake_handle

        # Create T1 and register it.
        t1 = asyncio.create_task(adapter._flush_text_batch(key))
        adapter._pending_text_batch_tasks[key] = t1

        # Simulate T2 superseding T1 before T1 wakes from sleep.
        t2 = asyncio.create_task(asyncio.sleep(0.2))
        adapter._pending_text_batch_tasks[key] = t2

        # Yield long enough for T1's sleep(0) to complete and T1 to run.
        await asyncio.sleep(0.05)

        t2.cancel()
        try:
            await t2
        except asyncio.CancelledError:
            pass

        # T1 must have returned without processing or removing the event.
        assert handle_calls == [], "superseded task must not call handle_message"
        assert adapter._pending_text_batches.get(key) is event, (
            "superseded task must not pop the event"
        )


class TestSendChunking:
    """Regression: WeCom replies over 4000 chars were silently truncated
    (content[:MAX_MESSAGE_LENGTH]) — a 6828-char report lost its entire tail
    section. send() must chunk via truncate_message() like the Telegram /
    Teams / Weixin adapters do, delivering every character."""

    @pytest.mark.asyncio
    async def test_send_declares_native_chunking(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        assert WeComAdapter.splits_long_messages is True

    @pytest.mark.asyncio
    async def test_long_content_is_chunked_not_truncated(self):
        from plugins.platforms.wecom.adapter import MAX_MESSAGE_LENGTH, WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        # 6828 chars ≈ the real incident report size; the AWS section lived
        # past char 3848 and used to vanish in the silent truncation.
        content = "\n".join(f"line {i}: {'x' * 60}" for i in range(100))
        assert len(content) > MAX_MESSAGE_LENGTH

        sent_contents = []

        async def fake_send_request(cmd, body, timeout=None):
            sent_contents.append(body["markdown"]["content"])
            return {"headers": {"req_id": f"req-{len(sent_contents)}"}, "errcode": 0}

        adapter._send_request = fake_send_request

        result = await adapter.send("chat-1", content)

        assert result.success is True
        assert len(sent_contents) >= 2
        # Every chunk must respect the platform limit.
        assert all(len(c) <= MAX_MESSAGE_LENGTH for c in sent_contents)
        # No content loss: concatenating chunk bodies (minus indicators and
        # split newlines) must cover the original text.
        rejoined = "".join(sent_contents)
        for line in content.splitlines():
            assert line in rejoined, f"lost content: {line[:40]}..."

    @pytest.mark.asyncio
    async def test_short_content_still_single_message(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        sent = []

        async def fake_send_request(cmd, body, timeout=None):
            sent.append(body["markdown"]["content"])
            return {"headers": {"req_id": "req-1"}, "errcode": 0}

        adapter._send_request = fake_send_request

        result = await adapter.send("chat-1", "small report")

        assert result.success is True
        assert sent == ["small report"]

    @pytest.mark.asyncio
    async def test_long_content_chunked_on_reply_path(self):
        """Group chats route through aibot_respond_msg (errcode 600039 on
        proactive send) — the reply path must chunk too."""
        from plugins.platforms.wecom.adapter import MAX_MESSAGE_LENGTH, WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._reply_req_ids["msg-1"] = "req-inbound"
        content = "段" * 5000  # > 4000 chars
        assert len(content) > MAX_MESSAGE_LENGTH

        sent_contents = []

        async def fake_send_reply_request(reply_req_id, body, cmd=None, timeout=None):
            sent_contents.append(body["markdown"]["content"])
            return {"headers": {"req_id": reply_req_id}, "errcode": 0}

        adapter._send_reply_request = fake_send_reply_request

        result = await adapter.send("group-1", content, reply_to="msg-1")

        assert result.success is True
        assert len(sent_contents) >= 2
        assert all(len(c) <= MAX_MESSAGE_LENGTH for c in sent_contents)
        assert "".join(sent_contents).count("段") == 5000

    @pytest.mark.asyncio
    async def test_chunk_failure_stops_send(self):
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        content = "\n".join(f"line {i}: {'y' * 60}" for i in range(100))
        calls = {"n": 0}

        async def fake_send_request(cmd, body, timeout=None):
            calls["n"] += 1
            if calls["n"] == 2:
                return {"errcode": 600039, "errmsg": "no permission"}
            return {"headers": {"req_id": f"req-{calls['n']}"}, "errcode": 0}

        adapter._send_request = fake_send_request

        result = await adapter.send("chat-1", content)

        assert result.success is False
        assert "600039" in (result.error or "")
        assert calls["n"] == 2  # no further chunks after failure

    @pytest.mark.asyncio
    async def test_chunk_failure_error_names_chunk_index(self):
        """A failed chunk must surface WHICH chunk failed, not just the
        raw WeCom error — a 5-chunk report dying on chunk 2 needs an
        operator-visible index."""
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        content = "\n".join(f"line {i}: {'y' * 60}" for i in range(100))
        calls = {"n": 0}

        async def fake_send_request(cmd, body, timeout=None):
            calls["n"] += 1
            if calls["n"] == 2:
                return {"errcode": 600039, "errmsg": "no permission"}
            return {"headers": {"req_id": f"req-{calls['n']}"}, "errcode": 0}

        adapter._send_request = fake_send_request

        result = await adapter.send("chat-1", content)

        assert result.success is False
        assert "chunk 2/" in (result.error or "")
        assert "600039" in (result.error or "")
        assert calls["n"] == 2  # no further chunks after failure

    @pytest.mark.asyncio
    async def test_chunk_failure_error_names_chunk_index_on_reply_path(self):
        """Same chunk-index context on the aibot_respond_msg reply path
        (group chats cannot use the proactive aibot_send_msg)."""
        from plugins.platforms.wecom.adapter import WeComAdapter

        adapter = WeComAdapter(PlatformConfig(enabled=True))
        adapter._reply_req_ids["msg-1"] = "req-inbound"
        content = "\n".join(f"line {i}: {'z' * 60}" for i in range(100))
        calls = {"n": 0}

        async def fake_send_reply_request(reply_req_id, body, cmd=None, timeout=None):
            calls["n"] += 1
            if calls["n"] == 2:
                return {"errcode": 600039, "errmsg": "no permission"}
            return {"headers": {"req_id": reply_req_id}, "errcode": 0}

        adapter._send_reply_request = fake_send_reply_request

        result = await adapter.send("group-1", content, reply_to="msg-1")

        assert result.success is False
        assert "chunk 2/" in (result.error or "")
        assert "600039" in (result.error or "")
        assert calls["n"] == 2  # no further chunks after failure


class TestSplitMessageForWecom:
    """Regression: a mid-table split left the second message starting with
    bare ``|...|`` data rows and no header row, so WeCom rendered the whole
    table continuation as literal pipe text (the AWS section of the DB
    storage report). Every chunk must be a self-rendering table or contain
    no orphaned table rows."""

    TABLE_HEADER = "| 状态 | 实例 | 使用率 | 剩余(GB) |"
    TABLE_SEP = "|------|------|--------|----------|"

    @staticmethod
    def _table_rows(n, pad=60):
        return [f"| 🟢 | instance-{i} | {i}% | {'x' * pad} |" for i in range(n)]

    def _assert_no_orphan_rows(self, chunk):
        """A chunk containing table rows must start its table with a header."""
        lines = chunk.split("\n")
        for i, line in enumerate(lines):
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            # Find the first table line of this block and walk back to its start
            block_start = i
            while block_start > 0:
                prev = lines[block_start - 1].strip()
                if prev.startswith("|") and prev.endswith("|"):
                    block_start -= 1
                else:
                    break
            first = lines[block_start].strip()
            second = lines[block_start + 1].strip() if block_start + 1 < len(lines) else ""
            assert first.startswith("| 状态"), (
                f"table block starts without header: {first[:50]!r}"
            )
            assert set(second.replace("|", "").replace("-", "").strip()) == set(), (
                f"second table line is not a separator row: {second[:50]!r}"
            )

    def test_short_content_single_chunk(self):
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        assert split_message_for_wecom("short", 4000) == ["short"]

    def test_table_split_repeats_header(self):
        """An oversized single table must be split into tables that each
        repeat the header + separator so every part renders standalone."""
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        rows = self._table_rows(60, pad=80)
        content = "## 存储巡检\n\n" + "\n".join(
            [self.TABLE_HEADER, self.TABLE_SEP] + rows
        )
        assert len(content) > 4000

        chunks = split_message_for_wecom(content, 4000)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert len(chunk) <= 4000
            self._assert_no_orphan_rows(chunk)
        # All 60 body rows survive across chunks.
        joined = "\n".join(chunks)
        for row in rows:
            assert row in joined

    def test_table_not_split_when_section_boundary_fits(self):
        """Two tables with a heading between them: the split must land on
        the section boundary, never inside either table."""
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        t1 = "\n".join([self.TABLE_HEADER, self.TABLE_SEP] + self._table_rows(30, pad=70))
        t2 = "\n".join([self.TABLE_HEADER, self.TABLE_SEP] + self._table_rows(30, pad=70))
        content = "### 腾讯云\n\n" + t1 + "\n\n### AWS\n\n" + t2
        assert len(content) > 4000

        chunks = split_message_for_wecom(content, 4000)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert len(chunk) <= 4000
            self._assert_no_orphan_rows(chunk)

    def test_orphaned_heading_moves_to_next_chunk(self):
        """When the split lands right after a section heading, the heading
        must not be left dangling at the end of the head chunk — it belongs
        with its section content in the next chunk."""
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        t1 = "\n".join([self.TABLE_HEADER, self.TABLE_SEP] + self._table_rows(32, pad=70))
        t2 = "\n".join([self.TABLE_HEADER, self.TABLE_SEP] + self._table_rows(32, pad=70))
        content = "### 腾讯云\n\n" + t1 + "\n\n### AWS RDS\n\n" + t2
        assert len(content) > 4000

        chunks = split_message_for_wecom(content, 4000)
        assert len(chunks) >= 2
        # The head chunk must not end with a bare heading.
        for chunk in chunks[:-1]:
            body = chunk.rstrip()
            # Strip the trailing indicator line/paragraph for the check.
            last_content = [l for l in body.split("\n") if l.strip()][-1]
            assert not last_content.startswith("#"), (
                f"orphaned heading at chunk end: {last_content!r}"
            )
        # The AWS heading travels with its table.
        aws_idx = next(i for i, c in enumerate(chunks) if "### AWS RDS" in c)
        aws_chunk = chunks[aws_idx]
        assert self.TABLE_HEADER in aws_chunk

    def test_all_content_preserved_with_indicators(self):
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        rows = self._table_rows(50, pad=80)
        content = "# 报告\n\n" + "\n".join(
            [self.TABLE_HEADER, self.TABLE_SEP] + rows
        ) + "\n\n尾部说明文字"
        chunks = split_message_for_wecom(content, 4000)
        assert len(chunks) >= 2
        # Indicators appended in order — never fused into a table row.
        for i, chunk in enumerate(chunks):
            last_line = chunk.rstrip().splitlines()[-1]
            assert last_line.strip().endswith(f"({i + 1}/{len(chunks)})")
            assert not (last_line.strip().startswith("|") and last_line.strip().endswith("|"))
        joined = "\n".join(chunks)
        for row in rows:
            assert row in joined
        assert "尾部说明文字" in joined

    def test_two_line_table_does_not_vanish(self):
        """An oversized table with only header + separator (no body rows)
        must survive: previously _split_table_atom returned [] for it (body
        empty → nothing packed) and the whole table silently vanished."""
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        header = "| " + "x" * 4100 + " |"
        sep = "|---|"
        table = "\n".join([header, sep])
        assert len(table) > 4000

        chunks = split_message_for_wecom(table, 4000)

        assert len(chunks) >= 1
        joined = "\n".join(chunks)
        assert header in joined
        assert sep in joined

    @pytest.mark.parametrize("marker", ["#123", "#ffffff"])
    def test_hash_marker_at_chunk_boundary_not_relocated(self, marker):
        """Orphaned-heading relocation must only move real markdown
        headings (^#{1,6} + whitespace). Lines like ticket ids (#123) or
        color codes (#ffffff) that end a chunk must stay where they are."""
        from plugins.platforms.wecom.adapter import split_message_for_wecom

        first_para = "intro " + "x" * 3000 + "\n" + marker
        tail = "y" * 2000
        content = first_para + "\n\n" + tail
        assert len(content) > 4000

        chunks = split_message_for_wecom(content, 4000)

        assert len(chunks) >= 2
        assert marker in chunks[0], "marker must stay in its original chunk"
        assert marker not in chunks[1]

