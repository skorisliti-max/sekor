"""Consumes official observer hooks to aggregate per-turn LLM streaming perf metrics.

Data sources are all first-party Hermes hooks; the agent hot path is not
modified for data collection:

  - ``post_api_request`` (synchronous, fired from conversation_loop.py):
      ``session_id / api_call_count / started_at / ended_at / usage.output_tokens``
  - ``on_stream_delta`` (async observer worker, fired from run_agent.py):
      ``session_id / iteration(api_call_count)``; the callback timestamp
      approximates when that token arrived.

Metric semantics:

  - TTFT (time to first token) = first-delta arrival − ``started_at`` (API call
    start) — i.e. how long the model took from request to its first token
    (same-process wall clock; the only error term is the observer queue's
    millisecond-level dispatch delay).
  - Generation window ``gen_ms`` = ``ended_at`` − first-delta arrival, the pure
    LLM output time. Tool execution / API queueing are excluded so TPS is not
    diluted.
  - TPS denominator: only calls that recorded a first delta (text turns)
    contribute ``output_tokens``. Tool turns (no text delta) are excluded so
    tool-argument generation never pollutes the text rate.

Registration follows the first-party precedent (agent/outbound_webhooks.py,
agent/shell_hooks.py): append callbacks directly to
``get_plugin_manager()._hooks``. Registered once at import time.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

_TURN_KEYS = ("calls", "ttft_calls", "ttft_ms", "gen_ms", "output_tokens")


class StreamPerfCollector:
    """Aggregates streaming perf metrics for the in-flight turn, per session.

    - ``begin_turn(sid)``                  : open a new turn (reset aggregation)
    - ``on_first_delta(sid, call, at)``    : first-delta timestamp (idempotent)
    - ``on_api_done(sid, call, started_at, ended_at, output_tokens)``: aggregate
    - ``end_turn(sid)``                    : return the summary and clean up

    Thread safety: ``on_stream_delta`` fires on the observer worker thread while
    ``post_api_request`` fires synchronously on the agent thread; both may run
    concurrently, so all mutation goes through a lock.
    """

    def __init__(self, on_update: Optional[Callable[[str, Dict[str, Any]], None]] = None) -> None:
        self._lock = threading.Lock()
        self._turns: Dict[str, Dict[str, Any]] = {}
        # (session_id, api_call_count) -> (first delta ts, HTTP request sent ts, first chunk ts)
        # First-token time = min(first chunk, first text delta) — reasoning models
        # emit their first text delta well after the first chunk, so TTFT is
        # measured against the earlier first chunk (which includes reasoning).
        self._pending: Dict[Tuple[str, int], Tuple[float, Optional[float], Optional[float]]] = {}
        # Invoked after each API call completes (real-time, incremental semantics).
        # Signature: (agent_sid, per-call delta).
        self._on_update = on_update

    def set_on_update(self, on_update: Optional[Callable[[str, Dict[str, Any]], None]]) -> None:
        with self._lock:
            self._on_update = on_update

    def begin_turn(self, sid: str) -> None:
        if not sid:
            return
        with self._lock:
            self._turns[sid] = {k: (0 if k != "ttft_ms" else 0.0) for k in _TURN_KEYS}

    def on_first_delta(
        self,
        sid: str,
        call: int,
        at: float,
        request_sent_at: Optional[float] = None,
        first_chunk_at: Optional[float] = None,
    ) -> None:
        """Record the first-delta timestamp (i.e. the first-token moment).

        Only the first arrival is kept; later calls for the same key are ignored.
        """
        if not sid:
            return
        key = (sid, call)
        with self._lock:
            if key not in self._pending:
                self._pending[key] = (at, request_sent_at, first_chunk_at)

    def on_api_done(
        self,
        sid: str,
        call: int,
        started_at: float,
        ended_at: float,
        output_tokens: int,
    ) -> None:
        if not sid:
            return
        key = (sid, call)
        with self._lock:
            pending = self._pending.pop(key, None)
            turn = self._turns.get(sid)
            if turn is None:
                return  # No in-flight turn (late event) → drop; never pollute another turn.
            turn["calls"] += 1
            if pending is None:
                # Tool turn (no text delta): contributes no TTFT / gen window /
                # output_tokens, so tool-argument generation and queueing never
                # dilute TPS.
                return
            first, request_sent_at, first_chunk_at = pending
            # First-token time = min(first chunk, first text delta): for
            # reasoning models the first chunk arrives well before the first
            # text delta; TTFT should reflect the earlier first token.
            first_token_at = min(first, first_chunk_at) if first_chunk_at is not None else first
            # Prefer the HTTP request-sent moment as the TTFT baseline (excludes
            # agent-side request preparation). Falls back to post_api_request's
            # started_at when the field is absent (older backend).
            sent = request_sent_at if request_sent_at is not None else float(started_at)
            turn["ttft_calls"] += 1
            ttft_ms = max(0.0, first_token_at - float(sent)) * 1000
            turn["ttft_ms"] += ttft_ms
            api_end = float(ended_at)
            api_dur = max(0.0, api_end - float(sent)) if request_sent_at is not None else max(0.0, api_end - float(started_at))
            gen = max(0.0, api_end - first_token_at)
            if gen < 0.3 * api_dur + 0.05:
                # Batch-return signature (provider buffers tokens; first ≈ last):
                # no per-token generation window is observable client-side —
                # generation spans the whole call. Degrade to the call duration
                # so TPS isn't spuriously inflated by gen ≈ 0.
                gen = api_dur
            turn["gen_ms"] += gen * 1000
            turn["output_tokens"] += max(0, int(output_tokens or 0))
            # Real-time push (incremental): this call's TTFT / gen window /
            # output tokens are delivered immediately so the frontend can show
            # them before the turn completes, without waiting for message.complete.
            if self._on_update is not None:
                try:
                    self._on_update(
                        sid,
                        {
                            "calls": 1,
                            "ttft_calls": 1,
                            "ttft_ms": round(ttft_ms, 1),
                            "gen_ms": round(gen * 1000, 1),
                            "output_tokens": max(0, int(output_tokens or 0)),
                        },
                    )
                except Exception:
                    logger.debug("stream_perf on_update callback failed", exc_info=True)

    def end_turn(self, sid: str) -> Optional[Dict[str, Any]]:
        if not sid:
            return None
        with self._lock:
            turn = self._turns.pop(sid, None)
            if turn is None or not turn["calls"]:
                # Empty turn (no calls) or unknown session → treat as no stats.
                if turn is None:
                    for key in [k for k in self._pending if k[0] == sid]:
                        self._pending.pop(key, None)
                return None
            # Defensive: drop any pending entries left for this session (in the
            # normal flow all pending entries pair with an on_api_done before end_turn).
            for key in [k for k in self._pending if k[0] == sid]:
                self._pending.pop(key, None)
            return {
                "calls": turn["calls"],
                "ttft_calls": turn["ttft_calls"],
                "ttft_ms": round(turn["ttft_ms"], 1),
                "gen_ms": round(turn["gen_ms"], 1),
                "output_tokens": turn["output_tokens"],
            }


def _make_post_api_request_cb(collector: StreamPerfCollector):
    """post_api_request: on API call completion, aggregate TTFT / gen window / output tokens."""

    def _cb(**kwargs: Any) -> None:
        try:
            sid = str(kwargs.get("session_id") or "")
            call = int(kwargs.get("api_call_count") or 0)
            started_at = kwargs.get("started_at")
            ended_at = kwargs.get("ended_at")
            if not sid or started_at is None or ended_at is None:
                return
            usage = kwargs.get("usage") or {}
            out = (
                int(usage.get("output_tokens") or 0)
                if isinstance(usage, dict)
                else 0
            )
            collector.on_api_done(sid, call, float(started_at), float(ended_at), out)
        except Exception:
            logger.debug("stream_perf post_api_request hook failed", exc_info=True)

    return _cb


def _make_on_stream_delta_cb(collector: StreamPerfCollector):
    """on_stream_delta: the first delta marks the first-token moment.

    Prefers the payload's ``delta_at`` (recorded on the agent's synchronous
    token path, accurate); falls back to the callback wall-clock time when the
    field is absent (async worker; kept only for backward compatibility).
    """

    def _cb(**kwargs: Any) -> None:
        try:
            sid = str(kwargs.get("session_id") or "")
            call = int(kwargs.get("iteration") or 0)
            if not sid:
                return
            delta_at = kwargs.get("delta_at")
            at = float(delta_at) if delta_at is not None else time.time()
            sent = kwargs.get("request_sent_at")
            request_sent_at = float(sent) if sent is not None else None
            fca = kwargs.get("first_chunk_at")
            first_chunk_at = float(fca) if fca is not None else None
            collector.on_first_delta(sid, call, at, request_sent_at, first_chunk_at)
        except Exception:
            logger.debug("stream_perf on_stream_delta hook failed", exc_info=True)

    return _cb


_registered = False


def register_stream_perf_hooks() -> StreamPerfCollector:
    """Register the official observer hooks and return the global collector (idempotent)."""
    global _registered
    if _registered:
        return _COLLECTOR
    try:
        from hermes_cli.plugins import get_plugin_manager

        manager = get_plugin_manager()
        manager._hooks.setdefault("post_api_request", []).append(
            _make_post_api_request_cb(_COLLECTOR)
        )
        manager._hooks.setdefault("on_stream_delta", []).append(
            _make_on_stream_delta_cb(_COLLECTOR)
        )
        _registered = True
        logger.debug("stream_perf hooks registered")
    except Exception:
        logger.debug("stream_perf hooks registration failed", exc_info=True)
    return _COLLECTOR


_COLLECTOR = StreamPerfCollector()
