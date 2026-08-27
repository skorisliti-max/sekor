"""Tests for feishu doc/drive tool env-credential fallback.

Covers the get_client() fallback added so feishu_doc_* / feishu_drive_* tools
keep working outside a Feishu comment-event context (DM conversations, CLI,
agent-initiated sessions) by building a lark client from FEISHU_APP_ID /
FEISHU_APP_SECRET.
"""

import importlib
import os
import sys
import threading
import unittest
from unittest import mock


class _EnvFallbackCase(unittest.TestCase):
    """Shared harness: fresh thread-local state per module per test."""

    TOOL_MODULES = ("tools.feishu_doc_tool", "tools.feishu_drive_tool")

    def _fresh(self, module_name):
        mod = importlib.import_module(module_name)
        # Reset the module-level thread-local so cached clients from other
        # tests (or the registry import side effects) cannot leak in.
        mod._local = threading.local()
        return mod

    def _make_fake_lark(self):
        fake_client = object()
        builder = mock.MagicMock()
        # lark's Client.builder() is a fluent chain: app_id().app_secret()
        # .log_level().build() — make every link return the builder itself.
        builder.app_id.return_value = builder
        builder.app_secret.return_value = builder
        builder.log_level.return_value = builder
        builder.build.return_value = fake_client
        client_cls = mock.MagicMock()
        client_cls.builder.return_value = builder
        fake_lark = mock.MagicMock()
        fake_lark.Client = client_cls
        fake_lark.LogLevel.WARNING = "warning"
        return fake_lark, client_cls, builder, fake_client

    def _clear_feishu_env(self):
        for var in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
            os.environ.pop(var, None)

    def _set_feishu_env(self):
        os.environ["FEISHU_APP_ID"] = "cli_test_app_id"
        os.environ["FEISHU_APP_SECRET"] = "test_secret"

    def setUp(self):
        self._clear_feishu_env()

    def tearDown(self):
        self._clear_feishu_env()


class TestGetClientEnvFallback(_EnvFallbackCase):
    def test_returns_none_without_injection_and_env(self):
        for name in self.TOOL_MODULES:
            with self.subTest(module=name):
                mod = self._fresh(name)
                self.assertIsNone(mod.get_client())

    def test_builds_client_from_env_credentials(self):
        for name in self.TOOL_MODULES:
            with self.subTest(module=name):
                mod = self._fresh(name)
                fake_lark, client_cls, builder, fake_client = self._make_fake_lark()
                self._set_feishu_env()
                try:
                    with mock.patch.dict(sys.modules, {"lark_oapi": fake_lark}):
                        got = mod.get_client()
                finally:
                    self._clear_feishu_env()
                self.assertIs(got, fake_client)
                builder.app_id.assert_called_once_with("cli_test_app_id")
                builder.app_secret.assert_called_once_with("test_secret")

    def test_builds_client_once_and_caches_per_thread(self):
        for name in self.TOOL_MODULES:
            with self.subTest(module=name):
                mod = self._fresh(name)
                fake_lark, client_cls, builder, fake_client = self._make_fake_lark()
                self._set_feishu_env()
                try:
                    with mock.patch.dict(sys.modules, {"lark_oapi": fake_lark}):
                        first = mod.get_client()
                        second = mod.get_client()
                finally:
                    self._clear_feishu_env()
                self.assertIs(first, fake_client)
                self.assertIs(second, fake_client)
                self.assertEqual(builder.build.call_count, 1)

    def test_injected_client_takes_priority_over_env(self):
        for name in self.TOOL_MODULES:
            with self.subTest(module=name):
                mod = self._fresh(name)
                injected = object()
                mod.set_client(injected)
                fake_lark, _, _, _ = self._make_fake_lark()
                self._set_feishu_env()
                try:
                    with mock.patch.dict(sys.modules, {"lark_oapi": fake_lark}):
                        got = mod.get_client()
                finally:
                    self._clear_feishu_env()
                self.assertIs(got, injected)

    def test_missing_one_env_var_returns_none(self):
        for name in self.TOOL_MODULES:
            for keep in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
                with self.subTest(module=name, keep=keep):
                    mod = self._fresh(name)
                    os.environ[keep] = "partial"
                    try:
                        self.assertIsNone(mod.get_client())
                    finally:
                        os.environ.pop(keep, None)


if __name__ == "__main__":
    unittest.main()
