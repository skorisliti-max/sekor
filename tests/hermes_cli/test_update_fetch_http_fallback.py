"""Regression tests for the update-path HTTP/1.1 fetch fallback (#95777).

git negotiates HTTP/2 by default; on networks where HTTP/2 to the git host
dead-stalls after the TLS handshake the fetch receives zero bytes forever.
The ``--check`` path and the apply path must bound each attempt and retry
once over HTTP/1.1 instead of hanging indefinitely.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import hermes_cli.update_cmd as uc


def _ok(returncode=0, stderr="", stdout=""):
    return SimpleNamespace(returncode=returncode, stderr=stderr, stdout=stdout)


def _is_fetch(argv):
    return len(argv) > 1 and argv[1] == "fetch"


def _is_http11_fetch(argv):
    return len(argv) > 3 and argv[1:3] == ["-c", "http.version=HTTP/1.1"]


def _patch_check_github(monkeypatch, tmp_path):
    from pathlib import Path
    repo = tmp_path / "hermes-agent"
    repo.mkdir(exist_ok=True)
    (repo / ".git").mkdir(exist_ok=True)
    m = uc._m()
    monkeypatch.setattr(m, "PROJECT_ROOT", repo, raising=False)
    import hermes_cli.update_contract as contract
    monkeypatch.setattr(contract, "evaluate_update_admission", lambda root: None)
    monkeypatch.setattr(contract, "record_refusal_receipt", lambda refusal: None)


def test_check_path_fetch_stall_retries_over_http11(monkeypatch, capsys, tmp_path):
    """A stalled HTTP/2 fetch in --check retries over HTTP/1.1 and completes."""
    fetch_calls = []

    def mock_run(argv, **kwargs):
        if _is_http11_fetch(argv):
            fetch_calls.append("http11")
            return _ok()
        if _is_fetch(argv):
            fetch_calls.append("http2")
            raise uc.subprocess.TimeoutExpired(cmd=argv, timeout=kwargs.get("timeout"))
        if argv[1:3] == ["rev-parse", "--is-shallow-repository"]:
            return _ok(stdout="false")
        if argv[1:2] == ["remote"]:
            return _ok(returncode=1)
        if argv[1:2] == ["rev-list"]:
            return _ok(stdout="0")
        return _ok(stdout="")

    monkeypatch.setattr(uc.subprocess, "run", mock_run)
    monkeypatch.delenv("HERMES_GIT_FETCH_TIMEOUT", raising=False)
    _patch_check_github(monkeypatch, tmp_path)

    uc._cmd_update_check("main", branch_explicit=False)

    assert fetch_calls == ["http2", "http11"], "stall must retry once over HTTP/1.1"
    assert "HTTP/1.1" in capsys.readouterr().out


def test_check_path_double_stall_exits_bounded(monkeypatch, capsys, tmp_path):
    """Both attempts stalling exits with a bounded error, not a hang."""

    def mock_run(argv, **kwargs):
        if _is_fetch(argv) or _is_http11_fetch(argv):
            raise uc.subprocess.TimeoutExpired(cmd=argv, timeout=kwargs.get("timeout"))
        if argv[1:3] == ["rev-parse", "--is-shallow-repository"]:
            return _ok(stdout="false")
        if argv[1:2] == ["remote"]:
            return _ok(returncode=1)
        return _ok(stdout="")

    monkeypatch.setattr(uc.subprocess, "run", mock_run)
    monkeypatch.delenv("HERMES_GIT_FETCH_TIMEOUT", raising=False)
    _patch_check_github(monkeypatch, tmp_path)

    with pytest.raises(SystemExit) as excinfo:
        uc._cmd_update_check("main", branch_explicit=False)

    assert excinfo.value.code == 1
    assert "HTTP/1.1" in capsys.readouterr().out


def test_check_path_plain_fetch_failure_has_no_retry(monkeypatch, capsys, tmp_path):
    """A normal non-zero exit (auth, DNS) fails directly — the retry is for
    stalls, not every failure."""
    fetch_calls = []

    def mock_run(argv, **kwargs):
        if _is_fetch(argv) or _is_http11_fetch(argv):
            fetch_calls.append(list(argv))
            return _ok(returncode=128, stderr="fatal: Authentication failed")
        if argv[1:3] == ["rev-parse", "--is-shallow-repository"]:
            return _ok(stdout="false")
        if argv[1:2] == ["remote"]:
            return _ok(returncode=1)
        return _ok(stdout="")

    monkeypatch.setattr(uc.subprocess, "run", mock_run)
    _patch_check_github(monkeypatch, tmp_path)

    with pytest.raises(SystemExit):
        uc._cmd_update_check("main", branch_explicit=False)

    assert len(fetch_calls) == 1, "non-stall failure must not trigger the retry"


def test_fetch_timeout_is_env_overridable(monkeypatch, tmp_path):
    """HERMES_GIT_FETCH_TIMEOUT adjusts the per-attempt bound."""
    captured = {}

    def mock_run(argv, **kwargs):
        if _is_fetch(argv):
            captured["timeout"] = kwargs.get("timeout")
            return _ok(returncode=128, stderr="x")
        if argv[1:3] == ["rev-parse", "--is-shallow-repository"]:
            return _ok(stdout="false")
        if argv[1:2] == ["remote"]:
            return _ok(returncode=1)
        return _ok(stdout="")

    monkeypatch.setattr(uc.subprocess, "run", mock_run)
    monkeypatch.setenv("HERMES_GIT_FETCH_TIMEOUT", "42")
    _patch_check_github(monkeypatch, tmp_path)

    with pytest.raises(SystemExit):
        uc._cmd_update_check("main", branch_explicit=False)

    assert captured["timeout"] == 42


def test_apply_path_carries_the_fallback_wiring():
    """The apply-path fetch (in _cmd_update_impl) retries over HTTP/1.1 too."""
    import inspect

    impl_src = inspect.getsource(uc)
    # 3 inline check-path sites + 1 apply-path site must all carry the retry.
    assert impl_src.count("http.version=HTTP/1.1") >= 4, (
        "all update-path fetch sites must retry over HTTP/1.1 (#95777)"
    )
