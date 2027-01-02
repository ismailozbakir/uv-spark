"""Unified, production-grade async worker pool (Python 3.12+, stdlib only).

Execution model
---------------
Coroutines run directly on the event loop. Every other callable is a *sync*
handler and runs on this pool's **dedicated** ``ThreadPoolExecutor`` (created in
:meth:`AsyncWorkerPool.start`, torn down in :meth:`AsyncWorkerPool.stop`), never
on the loop's default executor. That separation is load-bearing: the SQLite
bridge, the per-task lease heartbeat and the lease reaper all hop through
``asyncio.to_thread`` onto the *default* executor, so running handlers there as
well would let a blocking handler starve the very machinery that keeps its lease
alive (audit H-B).

``task_timeout`` (pool-wide) and the per-handler ``timeout=`` are enforced for
coroutine handlers **and** for sync handlers. A timed-out or cancelled Python
thread cannot be forcibly killed - it keeps running to completion in the
background and its result is discarded, so handlers must stay idempotent
(audit M-A).

Shutdown is bounded by ``stop(drain_timeout=...)``. Because sync handlers are
cancelled rather than terminated, a handler with no ``task_timeout`` can still
outlive its task, so pass ``drain_timeout`` whenever one is unset (audit L-H).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import functools
import inspect
import json
import logging
import math
import random
import sqlite3
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self

__all__ = [
    "AsyncWorkerPool",
    "DedupeConflictError",
    "DuplicateHandlerError",
    "HandlerFunc",
    "JitterMode",
    "NonRetryableError",
    "PoolClosedError",
    "PoolStats",
    "QueueFullError",
    "RetryConfig",
    "RetryableError",
    "TaskContext",
    "TaskNotFoundError",
    "TaskRecord",
    "TaskStatus",
    "TokenBucket",
    "TokenBucketConfig",
    "UnknownTaskTypeError",
    "WorkerPool",
    "WorkerPoolConfig",
    "WorkerPoolError",
    "compute_backoff",
]


logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 1
_ACTIVE_STATUSES: tuple[str, ...] = ("pending", "running", "retrying")
_MAX_ERROR_CHARS = 4000
_MAX_RESULT_CHARS = 65536
_CRASH_LOOP_ERROR = "Crash-loop breaker: lease expired after attempts exceeded max_retries"
JitterMode = Literal["full", "equal", "none"]


class WorkerPoolError(Exception):
    """Base exception for all worker pool errors."""


class PoolClosedError(WorkerPoolError):
    """Operation attempted on a closed worker pool."""


class QueueFullError(WorkerPoolError):
    """Task rejected because max_queue_size limit was reached."""


class DuplicateHandlerError(WorkerPoolError):
    """Duplicate task_type registered with replace=False."""


class DedupeConflictError(WorkerPoolError):
    """Requeue blocked because the task's dedupe_key is still held by an active task."""


class UnknownTaskTypeError(WorkerPoolError):
    """No handler registered for the requested task_type."""


class TaskNotFoundError(WorkerPoolError):
    """Requested task ID does not exist in storage."""


class RetryableError(WorkerPoolError):
    """Transient error; task will be retried after backoff (or retry_after)."""

    def __init__(self, message: str = "", *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after: float | None = (
            None
            if retry_after is None
            else _validate_non_negative_number(retry_after, "retry_after")
        )


class NonRetryableError(WorkerPoolError):
    """Permanent error; task goes straight to dead_letter without retrying."""


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    DEAD_LETTER = "dead_letter"


def _validate_positive_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result) or result <= 0.0:
        raise ValueError(f"{name} must be finite and > 0: {value!r}")
    return result


def _validate_non_negative_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result) or result < 0.0:
        raise ValueError(f"{name} must be finite and >= 0: {value!r}")
    return result


def _validate_int(value: int, name: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be int, got {type(value).__name__}")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}: {value!r}")
    return value


def _truncate(text: str, limit: int = _MAX_ERROR_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


@dataclass(frozen=True, slots=True)
class TokenBucketConfig:
    rate_per_second: float
    max_tokens: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "rate_per_second",
            _validate_positive_number(self.rate_per_second, "rate_per_second"),
        )
        object.__setattr__(
            self,
            "max_tokens",
            _validate_positive_number(self.max_tokens, "max_tokens"),
        )


@dataclass(frozen=True, slots=True)
class RetryConfig:
    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    multiplier: float = 2.0
    jitter: JitterMode = "full"

    def __post_init__(self) -> None:
        _validate_int(self.max_retries, "max_retries", minimum=0)
        object.__setattr__(
            self, "base_delay", _validate_non_negative_number(self.base_delay, "base_delay")
        )
        object.__setattr__(
            self, "max_delay", _validate_positive_number(self.max_delay, "max_delay")
        )
        object.__setattr__(
            self, "multiplier", _validate_positive_number(self.multiplier, "multiplier")
        )
        if self.multiplier < 1.0:
            raise ValueError(f"multiplier must be >= 1.0, got {self.multiplier!r}")
        if self.jitter not in ("full", "equal", "none"):
            raise ValueError(f"jitter must be 'full', 'equal', or 'none', got {self.jitter!r}")
        if self.base_delay > self.max_delay:
            raise ValueError("base_delay cannot exceed max_delay")


@dataclass(frozen=True, slots=True)
class WorkerPoolConfig:
    db_path: str | Path = "worker_pool.db"
    num_workers: int = 4
    poll_interval: float = 0.25
    lease_timeout: float = 30.0
    reaper_interval: float = 15.0
    task_timeout: float | None = None
    max_queue_size: int | None = None
    rate_limit: TokenBucketConfig | None = None
    retry: RetryConfig = field(default_factory=RetryConfig)

    def __post_init__(self) -> None:
        if isinstance(self.db_path, (bytes, bytearray)) or not isinstance(
            self.db_path, (str, Path)
        ):
            raise TypeError("db_path must be str or Path")
        if not str(self.db_path).strip():
            raise ValueError("db_path cannot be empty")
        _validate_int(self.num_workers, "num_workers", minimum=1)
        object.__setattr__(
            self, "poll_interval", _validate_positive_number(self.poll_interval, "poll_interval")
        )
        object.__setattr__(
            self, "lease_timeout", _validate_positive_number(self.lease_timeout, "lease_timeout")
        )
        object.__setattr__(
            self,
            "reaper_interval",
            _validate_positive_number(self.reaper_interval, "reaper_interval"),
        )
        if self.task_timeout is not None:
            object.__setattr__(
                self, "task_timeout", _validate_positive_number(self.task_timeout, "task_timeout")
            )
        if self.max_queue_size is not None:
            _validate_int(self.max_queue_size, "max_queue_size", minimum=1)
        if not isinstance(self.retry, RetryConfig):
            raise TypeError("retry must be RetryConfig")
        if self.rate_limit is not None and not isinstance(self.rate_limit, TokenBucketConfig):
            raise TypeError("rate_limit must be TokenBucketConfig")


@dataclass(frozen=True, slots=True)
class TaskContext:
    task_id: int
    task_type: str
    payload: Any
    attempt: int
    max_retries: int
    priority: int
    enqueued_at: float
    scheduled_at: float

    @property
    def is_retry(self) -> bool:
        return self.attempt > 1


@dataclass(frozen=True, slots=True)
class TaskRecord:
    id: int
    task_type: str
    payload: Any
    status: TaskStatus
    priority: int
    attempts: int
    max_retries: int
    created_at: float
    updated_at: float
    scheduled_at: float
    lease_id: str | None = None
    lease_expires_at: float | None = None
    result: Any = None
    error: str | None = None
    dedupe_key: str | None = None
    payload_json: str = ""


@dataclass(frozen=True, slots=True)
class PoolStats:
    pending: int = 0
    running: int = 0
    retrying: int = 0
    succeeded: int = 0
    dead_letter: int = 0
    total: int = 0
    processed_success: int = 0
    processed_failure: int = 0
    retries_scheduled: int = 0
    dead_lettered: int = 0

    @property
    def active(self) -> int:
        return self.pending + self.running + self.retrying


HandlerFunc = Callable[[Any, TaskContext], Any | Awaitable[Any]]


def _dumps_json(value: Any, *, what: str = "value") -> str:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{what} is not valid standard JSON: {exc}") from exc


def _loads_json(raw: str, *, what: str = "JSON") -> Any:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"{what} failed to parse: {exc}") from exc


class TokenBucket:
    """Async FIFO token bucket bound to the event loop that first drives it.

    The bucket holds an asyncio.Lock across waits to prevent starvation and is
    bound lazily on first use: driving the same bucket from a second event loop
    (or a foreign thread) raises RuntimeError instead of silently corrupting
    the token ledger.
    """

    __slots__ = (
        "_capacity",
        "_last_refill",
        "_lock",
        "_loop",
        "_rate",
        "_thread_ident",
        "_tokens",
    )

    def __init__(self, rate_per_second: float, max_tokens: float) -> None:
        self._rate = _validate_positive_number(rate_per_second, "rate_per_second")
        self._capacity = _validate_positive_number(max_tokens, "max_tokens")
        self._tokens = self._capacity
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread_ident: int | None = None

    def _bind_or_assert(self) -> None:
        """Bind the bucket to its first event loop; reject cross-loop/thread use."""
        loop = asyncio.get_running_loop()
        ident = threading.get_ident()
        if self._loop is None:
            self._loop = loop
            self._thread_ident = ident
            return
        if loop is not self._loop:
            raise RuntimeError(
                "TokenBucket is bound to a different event loop; "
                "create a separate TokenBucket per event loop"
            )
        if ident != self._thread_ident:
            raise RuntimeError(
                "TokenBucket must be driven from the event loop thread that first used it"
            )

    @classmethod
    def from_config(cls, config: TokenBucketConfig) -> TokenBucket:
        return cls(config.rate_per_second, config.max_tokens)

    @property
    def available_tokens(self) -> float:
        self._refill()
        return self._tokens

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        if elapsed > 0.0:
            self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
            self._last_refill = now

    async def acquire(self, tokens: float = 1.0, *, timeout: float | None = None) -> None:
        self._bind_or_assert()
        cost = _validate_positive_number(tokens, "tokens")
        if cost > self._capacity:
            raise ValueError(f"tokens ({cost}) cannot exceed capacity ({self._capacity})")
        deadline = (
            None
            if timeout is None
            else time.monotonic() + _validate_positive_number(timeout, "timeout")
        )
        async with self._lock:
            while True:
                self._refill()
                if self._tokens >= cost:
                    self._tokens -= cost
                    return
                wait = (cost - self._tokens) / self._rate
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.0:
                        raise TimeoutError(f"Timed out waiting for {cost} token(s)")
                    wait = min(wait, remaining)
                await asyncio.sleep(wait)

    def refund(self, tokens: float = 1.0) -> None:
        self._bind_or_assert()
        cost = _validate_positive_number(tokens, "tokens")
        self._refill()
        self._tokens = min(self._capacity, self._tokens + cost)


def compute_backoff(
    attempt: int,
    *,
    base_delay: float,
    max_delay: float,
    multiplier: float = 2.0,
    jitter: JitterMode = "full",
    rng: random.Random | None = None,
) -> float:
    """Overflow-safe exponential backoff with full, equal, or no jitter."""
    if jitter not in ("full", "equal", "none"):
        raise ValueError(f"jitter must be 'full', 'equal', or 'none', got {jitter!r}")
    _validate_int(attempt, "attempt", minimum=0)
    base = _validate_non_negative_number(base_delay, "base_delay")
    cap = _validate_positive_number(max_delay, "max_delay")
    mult = _validate_positive_number(multiplier, "multiplier")
    if mult < 1.0:
        raise ValueError(f"multiplier must be >= 1.0, got {multiplier!r}")
    if base > cap:
        raise ValueError("base_delay cannot exceed max_delay")
    # Overflow-safe growth: bound the product in log space BEFORE any
    # exponentiation can overflow IEEE-754 float64. The old
    # ``mult ** min(attempt, 64)`` raised OverflowError for e.g.
    # multiplier=1e308 with attempt=2 - long before ``base * growth`` was
    # ever compared to the cap, so ``math.isfinite`` could never rescue it.
    if base == 0.0:
        raw = 0.0
    elif attempt == 0 or mult == 1.0:
        raw = min(cap, base)
    else:
        # Permanent log-space form: nothing but the final result is ever
        # exponentiated, so neither cap / base (subnormal base) nor
        # mult ** attempt (huge multiplier/attempt) can overflow mid-flight.
        log_base = math.log(base)
        log_cap = math.log(cap)
        log_mult = math.log(mult)
        # attempt >= (ln(cap) - ln(base)) / ln(mult) is the exact cap
        # condition, and it is an int-vs-float COMPARISON: a huge int
        # attempt like 10**1000 never has to become a float (which would
        # raise OverflowError: int too large to convert to float).
        threshold = (log_cap - log_base) / log_mult
        if attempt >= threshold:
            raw = cap
        else:
            log_result = log_base + attempt * log_mult
            try:
                # attempt < threshold keeps log_result below ln(cap) up to
                # last-ulp rounding; the guard catches that single edge.
                raw = min(cap, math.exp(log_result))
            except OverflowError:
                raw = cap
    if jitter == "none":
        return raw
    rand = rng if rng is not None else random
    if jitter == "equal":
        half = raw / 2.0
        return half + rand.uniform(0.0, half)
    return rand.uniform(0.0, raw)


@dataclass(slots=True)
class _HandlerEntry:
    func: HandlerFunc
    rate_limit: TokenBucket | None = None
    timeout: float | None = None


class AsyncWorkerPool:
    """Persistent, rate-limited, lease-fenced async worker pool backed by SQLite."""

    def __init__(
        self,
        db_path: str | Path = "worker_pool.db",
        *,
        num_workers: int = 4,
        poll_interval: float = 0.25,
        lease_timeout: float = 30.0,
        reaper_interval: float = 15.0,
        task_timeout: float | None = None,
        max_queue_size: int | None = None,
        rate_per_second: float | None = None,
        burst: float | None = None,
        retry_config: RetryConfig | None = None,
        config: WorkerPoolConfig | None = None,
    ) -> None:
        if config is not None:
            self._config = config
        else:
            if (rate_per_second is None) != (burst is None):
                raise ValueError("rate_per_second and burst must be provided together")
            rate_limit = (
                None
                if rate_per_second is None
                else TokenBucketConfig(
                    rate_per_second=rate_per_second,
                    max_tokens=burst,
                )
            )

            self._config = WorkerPoolConfig(
                db_path=db_path,
                num_workers=num_workers,
                poll_interval=poll_interval,
                lease_timeout=lease_timeout,
                reaper_interval=reaper_interval,
                task_timeout=task_timeout,
                max_queue_size=max_queue_size,
                rate_limit=rate_limit,
                retry=retry_config if retry_config is not None else RetryConfig(),
            )

        self._db_path = Path(self._config.db_path)
        self._handlers: dict[str, _HandlerEntry] = {}
        self._global_bucket = (
            TokenBucket.from_config(self._config.rate_limit) if self._config.rate_limit else None
        )
        self._conn: sqlite3.Connection | None = None
        self._executor: concurrent.futures.ThreadPoolExecutor | None = None
        self._thread_lock = threading.Lock()
        self._lifecycle_lock = asyncio.Lock()
        self._shutdown_event = asyncio.Event()
        self._wakeup = asyncio.Event()
        self._worker_tasks: list[asyncio.Task[None]] = []
        self._reaper_task: asyncio.Task[None] | None = None
        self._running = False
        self._closed = False
        self._bound_loop: asyncio.AbstractEventLoop | None = None
        self._counters = {
            "processed_success": 0,
            "processed_failure": 0,
            "retries_scheduled": 0,
            "dead_lettered": 0,
        }

    def register(
        self,
        task_type: str,
        handler: HandlerFunc,
        *,
        rate_limit: TokenBucketConfig | None = None,
        timeout: float | None = None,
        replace: bool = False,
    ) -> HandlerFunc:
        if not isinstance(task_type, str) or not task_type.strip():
            raise ValueError("task_type must be a non-empty string")
        if not callable(handler):
            raise TypeError("handler must be callable (sync or async)")
        if timeout is not None:
            _validate_positive_number(timeout, "timeout")
        if task_type in self._handlers and not replace:
            raise DuplicateHandlerError(f"Handler '{task_type}' already registered")
        self._handlers[task_type] = _HandlerEntry(
            func=handler,
            rate_limit=TokenBucket.from_config(rate_limit) if rate_limit else None,
            timeout=timeout,
        )
        return handler

    def handler(
        self,
        task_type: str,
        *,
        rate_limit: TokenBucketConfig | None = None,
        timeout: float | None = None,
        replace: bool = False,
    ) -> Callable[[HandlerFunc], HandlerFunc]:
        def decorator(func: HandlerFunc) -> HandlerFunc:
            return self.register(
                task_type,
                func,
                rate_limit=rate_limit,
                timeout=timeout,
                replace=replace,
            )

        return decorator

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        if self._bound_loop is not None and loop is not self._bound_loop:
            raise RuntimeError("AsyncWorkerPool cannot be reused across different event loops")
        async with self._lifecycle_lock:
            if self._closed:
                raise PoolClosedError("WorkerPool is closed")
            if self._running:
                raise RuntimeError("WorkerPool is already running")
            self._bound_loop = loop
            await asyncio.to_thread(self._ensure_db_sync)
            reclaimed = await asyncio.to_thread(self._reclaim_sync, time.time())
            if reclaimed:
                logger.info("Reclaimed %d expired lease(s) on startup", reclaimed)
            self._shutdown_event.clear()
            self._wakeup.clear()
            self._worker_tasks = [
                asyncio.create_task(self._worker_loop(), name=f"worker-{i}")
                for i in range(self._config.num_workers)
            ]
            self._reaper_task = asyncio.create_task(self._reaper_loop(), name="lease-reaper")
            self._executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=max(4, self._config.num_workers * 2),
                thread_name_prefix="worker-pool",
            )
            self._running = True

    async def stop(self, *, drain_timeout: float | None = None) -> None:
        """Stop the workers, keeping the database open for further reads.

        ``drain_timeout`` bounds how long in-flight handlers may finish before
        they are cancelled (audit L-H). Leave it ``None`` only when every
        handler is a coroutine or carries a ``task_timeout``: a cancelled sync
        handler keeps running in its thread, so an unbounded drain can block
        until that handler returns.
        """
        if drain_timeout is not None:
            _validate_non_negative_number(drain_timeout, "drain_timeout")
        async with self._lifecycle_lock:
            await self._stop_locked(drain_timeout)

    async def _stop_locked(self, drain_timeout: float | None = None) -> None:
        """Body of :meth:`stop`; the caller must already hold ``_lifecycle_lock``."""
        if not self._running and not self._worker_tasks:
            return
        self._shutdown_event.set()
        self._wakeup.set()
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper_task
            self._reaper_task = None
        if self._worker_tasks:
            if drain_timeout is None:
                await asyncio.gather(*self._worker_tasks, return_exceptions=True)
            else:
                _, pending = await asyncio.wait(self._worker_tasks, timeout=drain_timeout)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
            self._worker_tasks = []
        self._running = False
        await self._shutdown_executor_async()

    async def _shutdown_executor_async(self) -> None:
        """Release the handler executor without waiting on orphaned handler threads.

        ``wait=False`` keeps shutdown bounded (audit L-H): threads still running
        a handler that was cancelled finish on their own and their result is
        discarded, while ``cancel_futures`` drops handlers that never started.
        """
        executor, self._executor = self._executor, None
        if executor is not None:
            # cancel_futures is keyword-only, so it needs a partial, not *args.
            await asyncio.to_thread(
                functools.partial(executor.shutdown, wait=False, cancel_futures=True)
            )

    async def close(self) -> None:
        """Stop the pool and release the database.

        ``_lifecycle_lock`` is held across both the stop and the database close
        so an ``enqueue_many`` racing with shutdown can never observe a window
        where ``_closed`` is still ``False`` but the workers are already gone
        (audit L-I).
        """
        async with self._lifecycle_lock:
            if self._closed:
                return
            # Audit M-1: fence data-plane callers before the database closes.
            self._closed = True
            await self._stop_locked(None)
            # Idempotent, and needed even when stop() already ran: _stop_locked
            # returns early for an already-stopped pool, so without this the
            # executor would outlive close().
            await self._shutdown_executor_async()
            await asyncio.to_thread(self._close_db_sync)

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def enqueue(
        self,
        task_type: str,
        payload: Any = None,
        *,
        priority: int = 0,
        max_retries: int | None = None,
        delay: float = 0.0,
        dedupe_key: str | None = None,
    ) -> int:
        ids = await self.enqueue_many(
            [(task_type, payload)],
            priority=priority,
            max_retries=max_retries,
            delay=delay,
            dedupe_keys=[dedupe_key],
        )
        return ids[0]

    async def enqueue_many(
        self,
        items: Iterable[tuple[str, Any]],
        *,
        priority: int = 0,
        max_retries: int | None = None,
        delay: float = 0.0,
        dedupe_keys: Iterable[str | None] | None = None,
    ) -> list[int]:
        if self._closed:
            raise PoolClosedError("WorkerPool is closed")
        _validate_int(priority, "priority")
        retries = (
            self._config.retry.max_retries
            if max_retries is None
            else _validate_int(max_retries, "max_retries", minimum=0)
        )
        delay_sec = _validate_non_negative_number(delay, "delay")

        item_list = list(items)
        if not item_list:
            return []
        keys_list = list(dedupe_keys) if dedupe_keys is not None else [None] * len(item_list)
        if len(keys_list) != len(item_list):
            raise ValueError("dedupe_keys length must match items length")

        specs: list[tuple[str, str, int, int, str | None]] = []
        for (t_type, payload), d_key in zip(item_list, keys_list, strict=True):
            if not isinstance(t_type, str) or not t_type.strip():
                raise ValueError("task_type must be a non-empty string")
            if d_key is not None and (not isinstance(d_key, str) or not d_key.strip()):
                raise ValueError("dedupe_key must be a non-empty string")
            specs.append((t_type, _dumps_json(payload, what="payload"), priority, retries, d_key))

        async with self._lifecycle_lock:
            if self._closed:
                raise PoolClosedError("WorkerPool is closed")
            now = time.time()
            await asyncio.to_thread(self._ensure_db_sync)
            ids = await asyncio.to_thread(self._enqueue_many_sync, specs, now, now + delay_sec)
            self._wakeup.set()
            return ids

    async def wait_until_idle(
        self, *, timeout: float | None = None, include_scheduled: bool = True
    ) -> None:
        """Block until the pool has no work left.

        With ``include_scheduled=False`` tasks scheduled in the future (delayed
        enqueues or backoff-scheduled retries) do not count as outstanding
        work, so callers can proceed while deferred tasks wait their turn.
        """
        if timeout is not None:
            _validate_positive_number(timeout, "timeout")
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            s = await self.stats()
            idle = s.active == 0
            if not include_scheduled and not idle:
                due = await asyncio.to_thread(self._count_due_sync, time.time())
                idle = s.running == 0 and due == 0
            if idle:
                return
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Pool did not become idle within {timeout}s (active={s.active})"
                )
            await asyncio.sleep(min(self._config.poll_interval, 0.05))

    async def purge_finished(self, *, keep: int = 1000) -> int:
        """Delete terminal tasks (succeeded/dead_letter), keeping the newest ``keep``.

        Returns the number of rows removed. Raises PoolClosedError on a closed
        pool like every other storage entry point.
        """
        keep_count = _validate_int(keep, "keep", minimum=0)
        await asyncio.to_thread(self._ensure_db_sync)
        return await asyncio.to_thread(self._purge_finished_sync, keep_count)

    async def get_task(self, task_id: int) -> TaskRecord | None:
        _validate_int(task_id, "task_id", minimum=1)
        await asyncio.to_thread(self._ensure_db_sync)
        row = await asyncio.to_thread(self._get_task_sync, task_id)
        return None if row is None else self._row_to_record(row)

    async def requeue_dead_letter(self, task_id: int) -> bool:
        _validate_int(task_id, "task_id", minimum=1)
        await asyncio.to_thread(self._ensure_db_sync)
        changed = await asyncio.to_thread(self._requeue_dead_letter_sync, task_id)
        if changed:
            self._wakeup.set()
        return changed

    async def stats(self) -> PoolStats:
        await asyncio.to_thread(self._ensure_db_sync)
        counts = await asyncio.to_thread(self._stats_sync)
        return PoolStats(
            pending=counts.get("pending", 0),
            running=counts.get("running", 0),
            retrying=counts.get("retrying", 0),
            succeeded=counts.get("succeeded", 0),
            dead_letter=counts.get("dead_letter", 0),
            total=sum(counts.values()),
            processed_success=self._counters["processed_success"],
            processed_failure=self._counters["processed_failure"],
            retries_scheduled=self._counters["retries_scheduled"],
            dead_lettered=self._counters["dead_lettered"],
        )

    async def _worker_loop(self) -> None:
        while not self._shutdown_event.is_set():
            try:
                task = await asyncio.to_thread(
                    self._claim_sync, time.time(), self._config.lease_timeout
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error claiming task")
                await self._sleep_cancellable(min(self._config.poll_interval, 0.5))
                continue
            if task is None:
                await self._wait_for_work()
                continue
            try:
                await self._process_task(task)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unhandled error processing task id=%s", task.id)

    async def _reaper_loop(self) -> None:
        while not self._shutdown_event.is_set():
            await self._sleep_cancellable(self._config.reaper_interval)
            if self._shutdown_event.is_set():
                return
            try:
                reclaimed = await asyncio.to_thread(self._reclaim_sync, time.time())
                if reclaimed:
                    logger.warning("Reaper reclaimed %d expired lease(s)", reclaimed)
                    self._wakeup.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Reaper error")

    async def _wait_for_work(self) -> None:
        try:
            await asyncio.wait_for(self._wakeup.wait(), timeout=self._config.poll_interval)
        except TimeoutError:
            pass
        if self._wakeup.is_set():
            self._wakeup.clear()

    async def _sleep_cancellable(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._shutdown_event.wait(), timeout=max(0.0, seconds))
        except TimeoutError:
            pass

    async def _acquire_rate_limits(self, task_type: str) -> bool:
        buckets: list[TokenBucket] = []
        entry = self._handlers.get(task_type)
        if entry and entry.rate_limit:
            buckets.append(entry.rate_limit)
        if self._global_bucket:
            buckets.append(self._global_bucket)
        acquired: list[TokenBucket] = []
        try:
            for bucket in buckets:
                while not self._shutdown_event.is_set():
                    try:
                        await bucket.acquire(timeout=0.1)
                        acquired.append(bucket)
                        break
                    except TimeoutError:
                        continue
                else:
                    for b in acquired:
                        b.refund()
                    return False
            return True
        except BaseException:
            for b in acquired:
                b.refund()
            raise

    async def _heartbeat_loop(self, task_id: int, lease_id: str) -> None:
        interval = max(0.05, self._config.lease_timeout / 3.0)
        while True:
            await asyncio.sleep(interval)
            ok = await asyncio.to_thread(
                self._extend_lease_sync, task_id, lease_id, self._config.lease_timeout
            )
            if not ok:
                return

    async def _process_task(self, task: TaskRecord) -> None:
        if task.lease_id is None:  # audit L-G: an explicit guard, not a strippable assert
            raise WorkerPoolError(f"Task {task.id} was claimed without a lease_id")
        entry = self._handlers.get(task.task_type)
        if entry is None:
            msg = f"Unknown task_type: {task.task_type!r}"
            fenced = await asyncio.to_thread(self._mark_dead_sync, task.id, task.lease_id, msg)
            if fenced:
                self._counters["dead_lettered"] += 1
                self._counters["processed_failure"] += 1
            return
        try:
            payload = _loads_json(task.payload_json, what="payload")
        except ValueError as exc:
            fenced = await asyncio.to_thread(self._mark_dead_sync, task.id, task.lease_id, str(exc))
            if fenced:
                self._counters["dead_lettered"] += 1
                self._counters["processed_failure"] += 1
            return

        if not await self._acquire_rate_limits(task.task_type):
            await asyncio.to_thread(self._release_sync, task.id, task.lease_id)
            return

        heartbeat = asyncio.create_task(self._heartbeat_loop(task.id, task.lease_id))
        try:
            ctx = TaskContext(
                task_id=task.id,
                task_type=task.task_type,
                payload=payload,
                attempt=task.attempts,
                max_retries=task.max_retries,
                priority=task.priority,
                enqueued_at=task.created_at,
                scheduled_at=task.scheduled_at,
            )
            timeout = entry.timeout if entry.timeout is not None else self._config.task_timeout
            result = await self._invoke_handler(entry.func, payload, ctx, timeout=timeout)
        except asyncio.CancelledError:
            await asyncio.to_thread(self._release_sync, task.id, task.lease_id)
            raise
        except NonRetryableError as exc:
            err_msg = _truncate(f"{type(exc).__name__}: {exc}")
            fenced = await asyncio.to_thread(self._mark_dead_sync, task.id, task.lease_id, err_msg)
            if fenced:
                self._counters["dead_lettered"] += 1
                self._counters["processed_failure"] += 1
        except Exception as exc:  # noqa: BLE001
            err_msg = _truncate(f"{type(exc).__name__}: {exc}")
            if task.attempts <= task.max_retries:
                delay = compute_backoff(
                    max(0, task.attempts - 1),
                    base_delay=self._config.retry.base_delay,
                    max_delay=self._config.retry.max_delay,
                    multiplier=self._config.retry.multiplier,
                    jitter=self._config.retry.jitter,
                )
                if isinstance(exc, RetryableError) and exc.retry_after is not None:
                    delay = max(delay, exc.retry_after)
                scheduled = await asyncio.to_thread(
                    self._schedule_retry_sync,
                    task.id,
                    task.lease_id,
                    time.time() + delay,
                    err_msg,
                )
                if scheduled:
                    self._counters["retries_scheduled"] += 1
                    self._counters["processed_failure"] += 1
            else:
                fenced = await asyncio.to_thread(
                    self._mark_dead_sync, task.id, task.lease_id, err_msg
                )
                if fenced:
                    self._counters["dead_lettered"] += 1
                    self._counters["processed_failure"] += 1

        else:
            try:
                raw_json = _dumps_json(result, what="result")
            except TypeError:
                raw_json = _dumps_json(repr(result), what="result")
            if len(raw_json) > _MAX_RESULT_CHARS:
                result_json = _dumps_json(
                    {"__truncated__": True, "preview": raw_json[: _MAX_RESULT_CHARS - 64]},
                    what="result",
                )
            else:
                result_json = raw_json
            if await asyncio.to_thread(self._complete_sync, task.id, task.lease_id, result_json):
                self._counters["processed_success"] += 1

        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

    async def _invoke_handler(
        self, func: HandlerFunc, payload: Any, ctx: TaskContext, *, timeout: float | None
    ) -> Any:
        """Run a handler without ever blocking the event loop.

        Coroutine functions run directly on the loop. Every other callable is a
        sync handler and runs on this pool's dedicated executor (see
        :meth:`_run_sync_offloop`) so a blocking handler can neither stall the
        loop nor starve the heartbeats, the lease reaper and sibling tasks that
        share the loop's default executor; ``timeout`` is enforced on that path
        too. A sync handler that returns an awaitable is still awaited here on
        the loop.
        """
        if inspect.iscoroutinefunction(func):
            coro = func(payload, ctx)
            return await (asyncio.wait_for(coro, timeout=timeout) if timeout else coro)
        outcome = await self._run_sync_offloop(func, payload, ctx, timeout=timeout)
        if inspect.isawaitable(outcome):
            return await (asyncio.wait_for(outcome, timeout=timeout) if timeout else outcome)
        return outcome

    async def _run_sync_offloop(
        self, func: HandlerFunc, payload: Any, ctx: TaskContext, *, timeout: float | None
    ) -> Any:
        """Run a sync handler on the dedicated executor, enforcing ``timeout``.

        Audit H-B: this used to be a bare ``asyncio.to_thread(...)`` with no
        ``wait_for``, so ``task_timeout`` and the per-handler ``timeout=`` were
        silently discarded for every sync handler while still working for
        coroutines. Routing through the dedicated executor also keeps handler
        load from crowding out ``_claim_sync``/``_complete_sync``, the heartbeat
        and the reaper, which all run on the loop's default executor.

        On timeout the *thread* is not terminated - Python cannot kill threads -
        it keeps running and its result is dropped, so handlers must be idempotent
        (audit M-A).
        """
        if self._executor is None:
            raise PoolClosedError("Worker pool executor is not running; call start() first")
        loop = asyncio.get_running_loop()
        work = loop.run_in_executor(self._executor, functools.partial(func, payload, ctx))
        return await (asyncio.wait_for(work, timeout=timeout) if timeout else work)

    def _require_conn(self) -> sqlite3.Connection:
        """Return the open connection or raise (audit L-G: no bare ``assert``).

        ``python -O`` strips ``assert``, which would have turned "database not
        initialised" into an opaque ``AttributeError: 'NoneType'``.
        """
        if self._conn is None:
            raise PoolClosedError("Database not initialized")
        return self._conn

    def _ensure_db_sync(self) -> None:
        if self._closed:
            raise PoolClosedError("WorkerPool is closed")
        with self._thread_lock:
            # Audit M-1: a thread that queued on _thread_lock during close()
            # must not reopen a database close() has already fenced off.
            if self._closed:
                raise PoolClosedError("WorkerPool is closed")
            if self._conn is not None:
                return
            if str(self._db_path) != ":memory:" and str(self._db_path.parent) not in ("", "."):
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self._db_path),
                check_same_thread=False,
                isolation_level=None,
                timeout=10.0,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000")
            if str(self._db_path) != ":memory:":
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_type        TEXT NOT NULL,
                    payload          TEXT NOT NULL,
                    status           TEXT NOT NULL DEFAULT 'pending'
                                     CHECK (status IN ('pending','running','retrying','succeeded','dead_letter')),
                    priority         INTEGER NOT NULL DEFAULT 0,
                    attempts         INTEGER NOT NULL DEFAULT 0,
                    max_retries      INTEGER NOT NULL DEFAULT 3,
                    created_at       REAL NOT NULL,
                    updated_at       REAL NOT NULL,
                    scheduled_at     REAL NOT NULL,
                    lease_id         TEXT,
                    lease_expires_at REAL,
                    result           TEXT,
                    error            TEXT,
                    dedupe_key       TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_claim
                    ON tasks (status, scheduled_at, priority DESC, created_at ASC, id ASC);
                CREATE INDEX IF NOT EXISTS idx_tasks_lease
                    ON tasks (status, lease_expires_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_dedupe_active
                    ON tasks (dedupe_key)
                    WHERE dedupe_key IS NOT NULL AND status IN ('pending', 'running', 'retrying');
                """
            )
            (existing_version,) = conn.execute("PRAGMA user_version").fetchone()
            if int(existing_version) > _SCHEMA_VERSION:
                conn.close()
                raise RuntimeError(
                    f"Database schema version {existing_version} is newer than the supported "
                    f"version {_SCHEMA_VERSION}; refusing to open it with an older pool"
                )
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            self._conn = conn

    def _close_db_sync(self) -> None:
        with self._thread_lock:
            if self._conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.close()
                self._conn = None

    def _enqueue_many_sync(
        self,
        specs: list[tuple[str, str, int, int, str | None]],
        now: float,
        scheduled_at: float,
    ) -> list[int]:
        with self._thread_lock:
            conn = self._require_conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Resolve dedupe hits first: they reuse existing task ids and
                # must not count against max_queue_size, so a pure dedupe-hit
                # batch can never be rejected as "queue full".
                results: list[int | None] = [None] * len(specs)
                fresh_indices: list[int] = []
                for index, (t_type, p_json, prio, retries, d_key) in enumerate(specs):
                    if d_key is not None:
                        existing = conn.execute(
                            f"SELECT id FROM tasks WHERE dedupe_key = ? AND status IN {tuple(_ACTIVE_STATUSES)}",
                            (d_key,),
                        ).fetchone()
                        if existing is not None:
                            results[index] = int(existing["id"])
                            continue
                    fresh_indices.append(index)
                if self._config.max_queue_size is not None and fresh_indices:
                    (active,) = conn.execute(
                        f"SELECT COUNT(*) FROM tasks WHERE status IN {tuple(_ACTIVE_STATUSES)}"
                    ).fetchone()
                    if active + len(fresh_indices) > self._config.max_queue_size:
                        raise QueueFullError(
                            f"Queue limit exceeded ({active} + {len(fresh_indices)} > {self._config.max_queue_size})"
                        )
                for index in fresh_indices:
                    t_type, p_json, prio, retries, d_key = specs[index]
                    cur = conn.execute(
                        """INSERT INTO tasks (task_type, payload, status, priority, attempts,
                                             max_retries, created_at, updated_at, scheduled_at, dedupe_key)
                           VALUES (?, ?, 'pending', ?, 0, ?, ?, ?, ?, ?)""",
                        (t_type, p_json, prio, retries, now, now, scheduled_at, d_key),
                    )
                    results[index] = int(cur.lastrowid)
                conn.execute("COMMIT")
                return [int(task_id) for task_id in results]
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise

    def _claim_sync(self, now: float, lease_timeout: float) -> TaskRecord | None:
        with self._thread_lock:
            conn = self._require_conn()
            lease_id = uuid.uuid4().hex
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    """SELECT id FROM tasks
                       WHERE status IN ('pending', 'retrying') AND scheduled_at <= ?
                       ORDER BY priority DESC, created_at ASC, id ASC LIMIT 1""",
                    (now,),
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                cur = conn.execute(
                    """UPDATE tasks
                       SET status = 'running', attempts = attempts + 1,
                           lease_id = ?, lease_expires_at = ?, updated_at = ?
                       WHERE id = ? AND status IN ('pending', 'retrying')""",
                    (lease_id, now + lease_timeout, now, int(row["id"])),
                )
                if cur.rowcount != 1:
                    conn.execute("ROLLBACK")
                    return None
                updated = conn.execute(
                    "SELECT * FROM tasks WHERE id = ?", (int(row["id"]),)
                ).fetchone()
                conn.execute("COMMIT")
                return None if updated is None else self._row_to_record(updated)
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise

    def _complete_sync(self, task_id: int, lease_id: str, result_json: str) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            cur = conn.execute(
                """UPDATE tasks SET status = 'succeeded', result = ?, error = NULL,
                       lease_id = NULL, lease_expires_at = NULL, updated_at = ?
                   WHERE id = ? AND status = 'running' AND lease_id = ?""",
                (result_json, time.time(), task_id, lease_id),
            )
            return cur.rowcount == 1

    def _schedule_retry_sync(
        self, task_id: int, lease_id: str, scheduled_at: float, error: str
    ) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            cur = conn.execute(
                """UPDATE tasks SET status = 'retrying', scheduled_at = ?, error = ?,
                       lease_id = NULL, lease_expires_at = NULL, updated_at = ?
                   WHERE id = ? AND status = 'running' AND lease_id = ?""",
                (scheduled_at, error, time.time(), task_id, lease_id),
            )
            return cur.rowcount == 1

    def _mark_dead_sync(self, task_id: int, lease_id: str, error: str) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            cur = conn.execute(
                """UPDATE tasks SET status = 'dead_letter', error = ?,
                       lease_id = NULL, lease_expires_at = NULL, updated_at = ?
                   WHERE id = ? AND status = 'running' AND lease_id = ?""",
                (error, time.time(), task_id, lease_id),
            )
            return cur.rowcount == 1

    def _release_sync(self, task_id: int, lease_id: str) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            cur = conn.execute(
                """UPDATE tasks SET status = 'pending', attempts = MAX(0, attempts - 1),
                       lease_id = NULL, lease_expires_at = NULL, updated_at = ?
                   WHERE id = ? AND status = 'running' AND lease_id = ?""",
                (time.time(), task_id, lease_id),
            )
            return cur.rowcount == 1

    def _extend_lease_sync(self, task_id: int, lease_id: str, lease_timeout: float) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            cur = conn.execute(
                """UPDATE tasks SET lease_expires_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'running' AND lease_id = ?""",
                (time.time() + lease_timeout, time.time(), task_id, lease_id),
            )
            return cur.rowcount == 1

    def _reclaim_sync(self, now: float) -> int:
        with self._thread_lock:
            conn = self._require_conn()
            # Crash-loop breaker first: a worker that keeps dying mid-task after
            # burning every retry would otherwise be requeued forever; such
            # tasks are dead-lettered instead of requeued to 'pending'. Both
            # statements share ONE transaction (audit L-J) so a crash halfway
            # can never leave half of the expired leases reclaimed.
            conn.execute("BEGIN IMMEDIATE")
            try:
                dead = conn.execute(
                    """UPDATE tasks SET status = 'dead_letter',
                           error = COALESCE(error, ?), lease_id = NULL,
                           lease_expires_at = NULL, updated_at = ?
                       WHERE status = 'running' AND lease_expires_at IS NOT NULL
                         AND lease_expires_at < ? AND attempts > max_retries""",
                    (_CRASH_LOOP_ERROR, now, now),
                )
                requeued = conn.execute(
                    """UPDATE tasks SET status = 'pending', lease_id = NULL,
                           lease_expires_at = NULL, updated_at = ?
                       WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?""",
                    (now, now),
                )
                conn.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
            return int(dead.rowcount) + int(requeued.rowcount)

    def _get_task_sync(self, task_id: int) -> sqlite3.Row | None:
        with self._thread_lock:
            return (
                self._require_conn()
                .execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
                .fetchone()
            )

    def _stats_sync(self) -> dict[str, int]:
        with self._thread_lock:
            rows = (
                self._require_conn()
                .execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")
                .fetchall()
            )
            return {str(r["status"]): int(r["n"]) for r in rows}

    def _requeue_dead_letter_sync(self, task_id: int) -> bool:
        with self._thread_lock:
            conn = self._require_conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    """UPDATE tasks SET status = 'pending', attempts = 0, scheduled_at = ?,
                           error = NULL, lease_id = NULL, lease_expires_at = NULL, updated_at = ?
                       WHERE id = ? AND status = 'dead_letter'""",
                    (time.time(), time.time(), task_id),
                )
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise DedupeConflictError(
                    f"Cannot requeue task {task_id}: its dedupe_key is still held by an "
                    "active task; finish or remove that task first"
                ) from exc
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
            return cur.rowcount == 1

    def _count_due_sync(self, now: float) -> int:
        with self._thread_lock:
            (count,) = (
                self._require_conn()
                .execute(
                    "SELECT COUNT(*) FROM tasks "
                    "WHERE status IN ('pending', 'retrying') AND scheduled_at <= ?",
                    (now,),
                )
                .fetchone()
            )
            return int(count)

    def _purge_finished_sync(self, keep: int) -> int:
        with self._thread_lock:
            conn = self._require_conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    """DELETE FROM tasks
                       WHERE status IN ('succeeded', 'dead_letter') AND id NOT IN (
                             SELECT id FROM tasks
                             WHERE status IN ('succeeded', 'dead_letter')
                             ORDER BY updated_at DESC, id DESC
                             LIMIT ?
                         )""",
                    (keep,),
                )
                conn.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
            return int(cur.rowcount)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> TaskRecord:
        try:
            payload = _loads_json(row["payload"], what="payload")
        except ValueError:
            payload = None
        result: Any = None
        if row["result"] is not None:
            try:
                result = _loads_json(row["result"], what="result")
            except ValueError:
                result = row["result"]
        return TaskRecord(
            id=int(row["id"]),
            task_type=str(row["task_type"]),
            payload=payload,
            status=TaskStatus(row["status"]),
            priority=int(row["priority"]),
            attempts=int(row["attempts"]),
            max_retries=int(row["max_retries"]),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
            scheduled_at=float(row["scheduled_at"]),
            lease_id=None if row["lease_id"] is None else str(row["lease_id"]),
            lease_expires_at=(
                None if row["lease_expires_at"] is None else float(row["lease_expires_at"])
            ),
            result=result,
            error=None if row["error"] is None else str(row["error"]),
            dedupe_key=None if row["dedupe_key"] is None else str(row["dedupe_key"]),
            payload_json=str(row["payload"]),
        )


WorkerPool = AsyncWorkerPool
