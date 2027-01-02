from __future__ import annotations

import asyncio
import math
import random
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from core.worker_pool import (
    AsyncWorkerPool,
    DedupeConflictError,
    NonRetryableError,
    PoolClosedError,
    QueueFullError,
    RetryableError,
    RetryConfig,
    TaskContext,
    TaskStatus,
    TokenBucket,
    WorkerPoolConfig,
    compute_backoff,
)


def test_validation_guards() -> None:
    with pytest.raises(TypeError):
        TokenBucket(True, 5.0)
    with pytest.raises(TypeError):
        AsyncWorkerPool(rate_per_second=True, burst=5.0)
    with pytest.raises(ValueError):
        TokenBucket(float("nan"), 5.0)
    with pytest.raises(ValueError):
        RetryConfig(base_delay=10.0, max_delay=5.0)
    with pytest.raises(ValueError, match="multiplier must be >= 1.0"):
        RetryConfig(multiplier=0.5)
    with pytest.raises(TypeError):
        WorkerPoolConfig(num_workers=False)


def test_compute_backoff_modes() -> None:
    rng = random.Random(42)
    assert compute_backoff(0, base_delay=1.0, max_delay=10.0, jitter="none") == 1.0
    assert compute_backoff(2, base_delay=1.0, max_delay=10.0, jitter="none") == 4.0
    assert compute_backoff(100, base_delay=1.0, max_delay=10.0, jitter="none") == 10.0

    for _ in range(50):
        val_full = compute_backoff(1, base_delay=2.0, max_delay=10.0, jitter="full", rng=rng)
        assert 0.0 <= val_full <= 4.0
        val_eq = compute_backoff(1, base_delay=2.0, max_delay=10.0, jitter="equal", rng=rng)
        assert 2.0 <= val_eq <= 4.0

    # Typo'lu jitter modu sessizce "full"'a düşmek yerine ValueError ile
    # hemen hata vermelidir (fail fast).
    with pytest.raises(ValueError, match="jitter must be 'full', 'equal', or 'none'"):
        compute_backoff(1, base_delay=1.0, max_delay=10.0, jitter="ful")

    # A multiplier below 1.0 would shrink the delay instead of backing off;
    # compute_backoff rejects it with the same contract RetryConfig enforces.
    with pytest.raises(ValueError, match="multiplier must be >= 1.0"):
        compute_backoff(2, base_delay=8.0, max_delay=60.0, multiplier=0.5, jitter="none")

    # --- Overflow boundary cases -------------------------------------------
    # mult ** attempt explodes with OverflowError for huge multipliers long
    # before base * growth is ever compared to the cap; the log-space bound
    # must short-circuit to max_delay instead (regression: the old
    # ``mult ** min(attempt, 64)`` raised before isfinite could see it).
    assert (
        compute_backoff(2, base_delay=1.0, max_delay=1e308, multiplier=1e308, jitter="none")
        == 1e308
    )
    # base_delay == 0.0 short-circuits before any exponentiation.
    assert (
        compute_backoff(10**18, base_delay=0.0, max_delay=1e308, multiplier=1e308, jitter="none")
        == 0.0
    )
    # Astronomically large attempts cap cleanly - never a mult ** 10**18.
    for attempt in (10**9, 10**18):
        assert compute_backoff(attempt, base_delay=1.0, max_delay=60.0, jitter="none") == 60.0
    # Tiny base with a huge multiplier: the log-space product is exact and
    # stays bounded - ln(1e-300) + 2*ln(1e200) = 100*ln(10), i.e. ~1e100 -
    # while the 60.0-cap variant trips the threshold (attempt 2 >= ~1.51).
    assert (
        compute_backoff(2, base_delay=1e-300, max_delay=60.0, multiplier=1e200, jitter="none")
        == 60.0
    )
    assert compute_backoff(
        2, base_delay=1e-300, max_delay=1e308, multiplier=1e200, jitter="none"
    ) == pytest.approx(math.exp(math.log(1e-300) + 2 * math.log(1e200)), rel=1e-12)
    # Subnormal base_delay (5e-324) against a huge cap: the permanent
    # log-space form computes the TRUE product (~4.94e292, under the cap)
    # instead of clamping, and caps exactly once the product genuinely
    # exceeds max_delay (attempt 3).
    assert compute_backoff(
        2, base_delay=5e-324, max_delay=1e308, multiplier=1e308, jitter="none"
    ) == pytest.approx(math.exp(math.log(5e-324) + 2 * math.log(1e308)), rel=1e-12)
    assert (
        compute_backoff(3, base_delay=5e-324, max_delay=1e308, multiplier=1e308, jitter="none")
        == 1e308
    )
    assert compute_backoff(
        2, base_delay=5e-324, max_delay=1e308, multiplier=1e150, jitter="none"
    ) == pytest.approx(5e-324 * (1e150**2))
    # Huge int attempt: the threshold is an int-vs-float COMPARISON, so
    # 10**1000 is never converted to float (float(10**1000) itself raises
    # OverflowError: int too large to convert to float).
    assert (
        compute_backoff(10**1000, base_delay=1.0, max_delay=60.0, multiplier=2.0, jitter="none")
        == 60.0
    )

    # Randomized extreme-input invariant across all jitter modes: the result
    # always stays inside [0.0, max_delay] and never raises OverflowError.
    fuzz = random.Random(20270102)
    caps = [1e-300, 1e-100, 1.0, 60.0, 1e150, 1e308]
    bases = [0.0, 5e-324, 1e-300, 1.0, 1e150, 1e307, 1e308]
    # 0.5 is gone from the grid: multiplier < 1.0 is now rejected outright.
    mults = [1.0, 1.0 + 2**-52, 2.0, 10.0, 1e150, 1e307, 1e308]
    attempts = [0, 1, 2, 3, 64, 65, 10**6, 10**9, 10**18]
    for _ in range(500):
        cap = fuzz.choice(caps)
        base = min(fuzz.choice(bases), cap)  # keep base <= cap legal
        mult = fuzz.choice(mults)
        attempt = fuzz.choice(attempts)
        mode = fuzz.choice(("none", "equal", "full"))
        value = compute_backoff(
            attempt, base_delay=base, max_delay=cap, multiplier=mult, jitter=mode, rng=fuzz
        )
        assert 0.0 <= value <= cap, (attempt, base, cap, mult, mode, value)


def test_token_bucket_fifo_and_timeout() -> None:
    async def _run() -> None:
        bucket = TokenBucket(rate_per_second=20.0, max_tokens=2.0)
        await bucket.acquire(2.0)
        with pytest.raises(TimeoutError):
            await bucket.acquire(1.0, timeout=0.01)
        await bucket.acquire(1.0, timeout=0.2)

    asyncio.run(_run())


def test_sync_and_async_handlers_with_priority_and_dedupe(tmp_path: Path) -> None:
    async def _run() -> None:
        db = tmp_path / "queue.db"
        order: list[str] = []

        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=1,
            poll_interval=0.02,
            rate_per_second=100.0,
            burst=10.0,
        )

        @pool.handler("async_job")
        async def handle_async(payload: Any, ctx: TaskContext) -> dict[str, Any]:
            order.append(f"async:{payload['name']}")
            return {"ok": payload["name"], "attempt": ctx.attempt}

        @pool.handler("sync_job")
        def handle_sync(payload: Any, ctx: TaskContext) -> int:
            order.append(f"sync:{payload['val']}")
            return int(payload["val"]) * 2

        id1 = await pool.enqueue("async_job", {"name": "low"}, priority=1, dedupe_key="k1")
        id1_dup = await pool.enqueue("async_job", {"name": "low"}, priority=1, dedupe_key="k1")
        id2 = await pool.enqueue("sync_job", {"val": 21}, priority=10)
        assert id1 == id1_dup

        async with pool:
            await pool.wait_until_idle(timeout=5.0)
            rec_sync = await pool.get_task(id2)
            rec_async = await pool.get_task(id1)
            assert rec_sync is not None and rec_sync.status == TaskStatus.SUCCEEDED
            assert rec_sync.result == 42
            assert rec_async is not None and rec_async.status == TaskStatus.SUCCEEDED
            assert order == ["sync:21", "async:low"]

            # Terminal görev sonrası aynı dedupe_key yeniden kullanılabilir
            id3 = await pool.enqueue("async_job", {"name": "reused"}, dedupe_key="k1")
            assert id3 != id1

    asyncio.run(_run())


def test_retry_backoff_and_dead_letter_requeue(tmp_path: Path) -> None:
    async def _run() -> None:
        db = tmp_path / "retry.db"
        attempts_seen = 0

        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=2,
            poll_interval=0.02,
            retry_config=RetryConfig(max_retries=2, base_delay=0.02, max_delay=0.1, jitter="none"),
        )

        @pool.handler("flaky")
        async def flaky(payload: Any, ctx: TaskContext) -> str:
            nonlocal attempts_seen
            attempts_seen += 1
            if attempts_seen < 3:
                raise RetryableError("temp fault", retry_after=0.03)
            return "recovered"

        @pool.handler("fatal")
        async def fatal(payload: Any, ctx: TaskContext) -> None:
            raise NonRetryableError("bad schema")

        async with pool:
            t_flaky = await pool.enqueue("flaky", {"x": 1})
            t_fatal = await pool.enqueue("fatal", {"x": 2})
            await pool.wait_until_idle(timeout=5.0)

            r1 = await pool.get_task(t_flaky)
            r2 = await pool.get_task(t_fatal)
            assert r1 is not None and r1.status == TaskStatus.SUCCEEDED and r1.result == "recovered"
            assert r2 is not None and r2.status == TaskStatus.DEAD_LETTER and r2.attempts == 1

            # Dead-letter görevi tekrar kuyruğa al
            assert await pool.requeue_dead_letter(t_fatal) is True
            await pool.wait_until_idle(timeout=5.0)
            r2_after = await pool.get_task(t_fatal)
            assert r2_after is not None and r2_after.status == TaskStatus.DEAD_LETTER

    asyncio.run(_run())


def test_lease_id_fencing_and_reaper_recovery(tmp_path: Path) -> None:
    """A true 2-worker race: reclaim + fresh lease against a lingering zombie.

    Worker 1 claims attempt 1, signals ``attempt1_started`` and freezes on
    ``gate1`` inside the handler. The test expires its lease in SQLite and runs
    the reaper's ``_reclaim_sync``, which requeues the row; worker 2 then claims
    attempt 2 under a new lease_id, signals ``attempt2_started`` and parks on
    ``gate2``, so the new lease is held in RUNNING state deliberately. Only
    WHILE worker 2 actively owns that lease does the test release ``gate1``:
    worker 1 wakes, returns its result and its completion write hits the
    ``lease_id`` fence in ``_complete_sync`` (rowcount 0 -> ``False``). The
    ``complete_calls`` recorder OBSERVES that fenced attempt rather than
    assuming it - the verdict is silent (no counter, no DB change). ``gate2``
    then lets worker 2 finish, and the final row must carry worker 2's result.
    """

    async def _run() -> None:
        db = tmp_path / "lease.db"
        attempt1_started = asyncio.Event()
        attempt2_started = asyncio.Event()
        gate1 = asyncio.Event()
        gate2 = asyncio.Event()

        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=2,
            poll_interval=0.02,
            lease_timeout=30.0,
        )

        @pool.handler("slow_once")
        async def slow_once(payload: Any, ctx: TaskContext) -> str:
            if ctx.attempt == 1:
                # Worker 1: announce the claim, then freeze mid-handler.
                attempt1_started.set()
                await gate1.wait()
                return "stale_zombie_result"
            # Worker 2 (attempt 2): announce the new claim, then hold the NEW
            # lease until the test releases gate2, so worker 1's wake-up below
            # happens while worker 2 still owns the row. The result differs
            # from attempt 1 so the final assert can tell the two writers apart.
            attempt2_started.set()
            await gate2.wait()
            return "fresh_attempt_2_result"

        # Record every completion attempt and its fenced verdict.
        complete_calls: list[dict[str, Any]] = []
        original_complete = pool._complete_sync

        def _recording_complete(task_id: int, lease_id: str, result_json: str) -> bool:
            ok = original_complete(task_id, lease_id, result_json)
            complete_calls.append(
                {"task_id": task_id, "lease_id": lease_id, "result": result_json, "ok": ok}
            )
            return ok

        pool._complete_sync = _recording_complete

        async with pool:
            try:
                tid = await pool.enqueue("slow_once", {"a": 1})
                await asyncio.wait_for(attempt1_started.wait(), timeout=2.0)

                # Attempt 1 runs under worker 1's lease; a completion write under
                # a wrong lease_id must be refused even while it is valid.
                rec_running = await pool.get_task(tid)
                assert rec_running is not None and rec_running.lease_id is not None
                old_lease_id = rec_running.lease_id
                assert (
                    await asyncio.to_thread(
                        pool._complete_sync, tid, "wrong-lease-id", '"hijacked"'
                    )
                    is False
                )

                # Expire the lease and let the reaper reclaim the row.
                assert pool._conn is not None
                with pool._thread_lock:
                    pool._conn.execute(
                        "UPDATE tasks SET lease_expires_at = 0.0 WHERE id = ?", (tid,)
                    )
                reclaimed = await asyncio.to_thread(pool._reclaim_sync, time.time())
                assert reclaimed == 1

                # Worker 2's handler announces attempt 2 only AFTER its claim
                # committed (new lease_id, attempts=2, RUNNING) - and it parks on
                # gate2, so this state is stable when the test reads it once.
                await asyncio.wait_for(attempt2_started.wait(), timeout=2.0)
                rec2 = await pool.get_task(tid)
                assert rec2 is not None
                assert rec2.status == TaskStatus.RUNNING, rec2
                assert rec2.lease_id is not None and rec2.lease_id != old_lease_id, rec2
                assert rec2.attempts == 2, rec2
                new_lease_id = rec2.lease_id

                # Release the zombie WHILE worker 2 still holds the NEW lease and
                # wait until its stale write attempt is OBSERVED (fenced, False).
                gate1.set()
                deadline = time.monotonic() + 2.0
                while not any(c["lease_id"] == old_lease_id for c in complete_calls):
                    assert time.monotonic() < deadline, (
                        f"the zombie never attempted to complete: {complete_calls}"
                    )
                    await asyncio.sleep(0.005)
                zombie = next(c for c in complete_calls if c["lease_id"] == old_lease_id)
                assert zombie["result"] == '"stale_zombie_result"'
                assert zombie["ok"] is False, "the zombie write was not fenced"

                # Only now let worker 2 finish under the lease it holds.
                gate2.set()
                await pool.wait_until_idle(timeout=2.0)

                rec_final = await pool.get_task(tid)
                assert rec_final is not None
                assert rec_final.status == TaskStatus.SUCCEEDED
                assert rec_final.attempts == 2, "the task must have run exactly twice"
                assert rec_final.lease_id is None, "completion must clear the lease"
                # The stored result is worker 2's value: the zombie could not
                # overwrite it even though it woke mid-hold and tried first.
                assert rec_final.result == "fresh_attempt_2_result", (
                    f"stale zombie overwrote the fresh attempt's result: {rec_final.result!r}"
                )
                fresh = [c for c in complete_calls if c["lease_id"] == new_lease_id]
                assert len(fresh) == 1 and fresh[0]["ok"] is True, complete_calls
                # Exactly one completion write landed (worker 2's); the zombie's
                # fenced attempt incremented no counter.
                final_stats = await pool.stats()
                assert final_stats.processed_success == 1, final_stats
            finally:
                # A failed assertion must never leave a worker coroutine parked
                # on a gate: pool exit drains with drain_timeout=None (a bare
                # gather of the worker tasks), so a handler blocked on an unset
                # Event would hang the whole run instead of failing it.
                gate1.set()
                gate2.set()

    asyncio.run(_run())


def test_graceful_shutdown_rolls_back_attempt_and_queue_limit(tmp_path: Path) -> None:
    async def _run() -> None:
        db = tmp_path / "shutdown.db"
        started = asyncio.Event()

        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=1,
            poll_interval=0.02,
            max_queue_size=2,
        )

        @pool.handler("hang")
        async def hang(payload: Any, ctx: TaskContext) -> None:
            started.set()
            await asyncio.sleep(10.0)

        await pool.enqueue("hang", {"i": 1})
        await pool.enqueue("hang", {"i": 2})
        with pytest.raises(QueueFullError):
            await pool.enqueue("hang", {"i": 3})

        await pool.start()
        await asyncio.wait_for(started.wait(), timeout=2.0)
        await pool.stop(drain_timeout=0.05)

        stats = await pool.stats()
        assert stats.pending == 2
        await pool.close()
        with pytest.raises(PoolClosedError):
            await pool.enqueue("hang", {"i": 4})

    asyncio.run(_run())


def test_blocking_sync_handler_keeps_event_loop_responsive(tmp_path: Path) -> None:
    """H-1 regression: a blocking sync handler must never starve the event loop."""

    async def _run() -> None:
        db = tmp_path / "blocking.db"
        loop_free = asyncio.Event()
        progress: list[str] = []

        # lease_timeout 0.6s -> heartbeat every lease_timeout/3 = 0.2s (see
        # AsyncWorkerPool._heartbeat_loop), so a heartbeat that is late by well
        # under 0.4s still cannot let the lease lapse. The old 0.25s/0.083s pair
        # left only ~0.17s of slack, which a loaded GitHub Actions Windows
        # runner (2-core class, slow SQLite + timer coalescing) eats through:
        # the lease was seen 55ms stale there.
        pool = AsyncWorkerPool(db_path=db, num_workers=2, poll_interval=0.02, lease_timeout=0.6)

        @pool.handler("blocker")
        def blocker(payload: Any, ctx: TaskContext) -> str:
            progress.append("blocking:start")
            time.sleep(1.5)  # blocks a worker thread, never the event loop
            progress.append("blocking:end")
            return f"done-{payload['i']}"

        @pool.handler("fast")
        async def fast(payload: Any, ctx: TaskContext) -> str:
            progress.append("fast:done")
            loop_free.set()
            return "fast-ok"

        async with pool:
            tid_blocker = await pool.enqueue("blocker", {"i": 1})
            await pool.enqueue("fast", {"i": 2})

            # If the sync handler ran on the loop, the loop would be frozen for
            # the whole sleep and this wait could only fire after it ends.
            await asyncio.wait_for(loop_free.wait(), timeout=0.5)

            # Past the lease deadline: only a live heartbeat loop can keep
            # extending the lease while the handler blocks. This wait has to sit
            # BETWEEN two bounds or the assertion stops proving anything:
            #   > lease_timeout (0.6s) - otherwise the assertion is also satisfied
            #     by a lease that was never extended at all, and a DEAD heartbeat
            #     passes (measured: 0.45s here let a no-op heartbeat through 6/6);
            #   < the handler's sleep (1.5s) - the task must still be RUNNING.
            # 0.8s clears the deadline by ~0.2s and still has 0.7s of handler left.
            await asyncio.sleep(0.8)
            rec = await pool.get_task(tid_blocker)
            assert rec is not None and rec.status == TaskStatus.RUNNING
            assert rec.lease_expires_at is not None
            assert rec.lease_expires_at > time.time()

            await pool.wait_until_idle(timeout=5.0)
            rec = await pool.get_task(tid_blocker)
            assert rec is not None
            assert rec.status == TaskStatus.SUCCEEDED
            assert rec.result == "done-1"

        assert progress.index("fast:done") < progress.index("blocking:end")

    asyncio.run(_run())


def test_sync_handler_returning_awaitable_is_awaited(tmp_path: Path) -> None:
    """H-1 detail: a sync handler that returns an awaitable is still awaited."""

    async def _run() -> None:
        db = tmp_path / "awaitable.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.02)

        @pool.handler("sync_awaitable")
        def sync_awaitable(payload: Any, ctx: TaskContext) -> Any:
            async def _inner() -> str:
                await asyncio.sleep(0)
                return "awaited-inside"

            return _inner()

        async with pool:
            tid = await pool.enqueue("sync_awaitable", {"i": 1})
            await pool.wait_until_idle(timeout=5.0)
            rec = await pool.get_task(tid)
            assert rec is not None
            assert rec.status == TaskStatus.SUCCEEDED
            assert rec.result == "awaited-inside"

    asyncio.run(_run())


def test_sync_handler_timeout_is_enforced(tmp_path: Path) -> None:
    """H-B regression: task_timeout and per-handler timeout bound sync handlers.

    Sync handlers used to run through a bare ``asyncio.to_thread(...)`` with no
    ``asyncio.wait_for``, so a configured timeout was silently discarded for
    exactly the handler class the H-1 offloading introduced - while the very
    same timeout worked for coroutines.
    """

    async def _run() -> None:
        db = tmp_path / "sync_timeout.db"
        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=1,
            poll_interval=0.02,
            task_timeout=0.25,
            # A long, jitter-free backoff keeps the task observably 'retrying'
            # after the timeout instead of being re-claimed immediately.
            retry_config=RetryConfig(max_retries=3, base_delay=30.0, max_delay=30.0, jitter="none"),
        )

        @pool.handler("blocking")
        def blocking(payload: Any, ctx: TaskContext) -> str:
            time.sleep(5.0)
            return "too-late"

        @pool.handler("blocking_per_handler", timeout=0.25)
        def blocking_per_handler(payload: Any, ctx: TaskContext) -> str:
            time.sleep(5.0)
            return "too-late"

        async with pool:
            pool_wide = await pool.enqueue("blocking", {"i": 1})
            per_handler = await pool.enqueue("blocking_per_handler", {"i": 2})
            await asyncio.sleep(1.2)

            rec = await pool.get_task(pool_wide)
            assert rec is not None and rec.status == TaskStatus.RETRYING, rec
            assert rec.error is not None and "TimeoutError" in rec.error, rec.error

            rec2 = await pool.get_task(per_handler)
            assert rec2 is not None and rec2.status == TaskStatus.RETRYING, rec2
            assert rec2.error is not None and "TimeoutError" in rec2.error, rec2.error

    asyncio.run(_run())


def test_sync_handlers_run_on_a_dedicated_executor(tmp_path: Path) -> None:
    """H-B regression: handler load must not starve the loop's default executor.

    The SQLite bridge, the lease heartbeat and the lease reaper all reach the
    loop's default executor through ``asyncio.to_thread``. Handlers sharing it
    could therefore block the very machinery that keeps their own lease alive.
    """

    async def _run() -> None:
        db = tmp_path / "dedicated.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=3, poll_interval=0.02, task_timeout=5.0)
        release = threading.Event()

        @pool.handler("blocker")
        def blocker(payload: Any, ctx: TaskContext) -> str:
            release.wait(10.0)
            return "done"

        async with pool:
            assert pool._executor is not None, "start() must create a dedicated executor"
            assert pool._executor._max_workers >= max(4, 3 * 2)

            for i in range(3):
                await pool.enqueue("blocker", {"i": i})
            await asyncio.sleep(0.4)

            # Every worker is parked inside a handler thread; DB reads must still
            # answer instantly because they use the separate default executor.
            started = time.monotonic()
            stats = await asyncio.wait_for(pool.stats(), timeout=2.0)
            assert time.monotonic() - started < 1.0, "default executor was starved"
            assert stats.running == 3, stats
            release.set()

    asyncio.run(_run())


def test_closed_pool_reads_raise_pool_closed(tmp_path: Path) -> None:
    """M-1 regression: reads after close() must fail instead of reopening the DB."""

    async def _run() -> None:
        db = tmp_path / "closed.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.02)

        @pool.handler("noop")
        async def noop(payload: Any, ctx: TaskContext) -> int:
            return 1

        async with pool:
            tid = await pool.enqueue("noop", {"i": 1})
            await pool.wait_until_idle(timeout=5.0)

        # close() has run: every storage entry point must refuse instead of
        # silently leaking a freshly reopened connection.
        with pytest.raises(PoolClosedError):
            await pool.stats()
        with pytest.raises(PoolClosedError):
            await pool.get_task(tid)
        with pytest.raises(PoolClosedError):
            await pool.requeue_dead_letter(tid)
        with pytest.raises(PoolClosedError):
            await pool.purge_finished()
        with pytest.raises(PoolClosedError):
            await pool.enqueue("noop", {"i": 2})
        with pytest.raises(PoolClosedError):
            await pool.start()
        assert pool._conn is None

    asyncio.run(_run())


def test_crash_loop_breaker_dead_letters_expired_running_tasks(tmp_path: Path) -> None:
    """M-2 regression: expired 'running' tasks past max_retries dead-letter, not requeue."""

    async def _run() -> None:
        db = tmp_path / "crashloop.db"
        pool = AsyncWorkerPool(
            db_path=db,
            num_workers=1,
            poll_interval=0.02,
            retry_config=RetryConfig(max_retries=1, base_delay=0.01, max_delay=0.02, jitter="none"),
        )

        try:
            tid_crashed = await pool.enqueue("boom", {"i": 1})
            tid_fresh = await pool.enqueue("boom", {"i": 2})

            # A worker claims both tasks, then "dies": both leases just expire.
            assert await asyncio.to_thread(pool._claim_sync, time.time(), 30.0) is not None
            assert await asyncio.to_thread(pool._claim_sync, time.time(), 30.0) is not None

            with pool._thread_lock:
                assert pool._conn is not None
                # The first task already burned every retry (crash-loop candidate);
                # the second is still exactly within its retry budget.
                pool._conn.execute(
                    "UPDATE tasks SET attempts = 5, lease_expires_at = 0.0 WHERE id = ?",
                    (tid_crashed,),
                )
                pool._conn.execute(
                    "UPDATE tasks SET lease_expires_at = 0.0 WHERE id = ?", (tid_fresh,)
                )

            reclaimed = await asyncio.to_thread(pool._reclaim_sync, time.time())
            assert reclaimed == 2  # 1 dead-lettered + 1 requeued

            rec_crashed = await pool.get_task(tid_crashed)
            rec_fresh = await pool.get_task(tid_fresh)
            assert rec_crashed is not None
            assert rec_crashed.status == TaskStatus.DEAD_LETTER
            assert rec_crashed.error is not None and "Crash-loop" in rec_crashed.error
            assert rec_fresh is not None
            assert rec_fresh.status == TaskStatus.PENDING
            assert rec_fresh.attempts == 1
        finally:
            await pool.close()

    asyncio.run(_run())


def test_requeue_dead_letter_raises_dedupe_conflict(tmp_path: Path) -> None:
    """M-3 regression: a dedupe-blocked requeue raises DedupeConflictError."""

    async def _run() -> None:
        db = tmp_path / "dedupe_conflict.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.02)

        @pool.handler("fatal")
        async def fatal(payload: Any, ctx: TaskContext) -> None:
            raise NonRetryableError("nope")

        @pool.handler("hold")
        async def hold(payload: Any, ctx: TaskContext) -> None:
            await asyncio.sleep(10.0)

        await pool.start()
        try:
            tid_old = await pool.enqueue("fatal", {"i": 1}, dedupe_key="dup-key")
            await pool.wait_until_idle(timeout=5.0)
            rec_old = await pool.get_task(tid_old)
            assert rec_old is not None and rec_old.status == TaskStatus.DEAD_LETTER

            # Same dedupe_key re-enqueued while the first task is still active.
            tid_new = await pool.enqueue("hold", {"i": 2}, dedupe_key="dup-key")
            rec_new = await pool.get_task(tid_new)
            deadline = time.monotonic() + 5.0
            while rec_new is None or rec_new.status != TaskStatus.RUNNING:
                if time.monotonic() > deadline:
                    pytest.fail("the worker never claimed the dedupe-key task")
                await asyncio.sleep(0.01)
                rec_new = await pool.get_task(tid_new)

            # Requeueing tid_old would collide with the active dedupe_key index;
            # the raw sqlite3.IntegrityError must surface as DedupeConflictError.
            with pytest.raises(DedupeConflictError):
                await pool.requeue_dead_letter(tid_old)
            # A non-dead-letter task is simply a no-op (False), never an error.
            assert await pool.requeue_dead_letter(tid_new) is False
        finally:
            await pool.stop(drain_timeout=0.05)
            await pool.close()

    asyncio.run(_run())


def test_token_bucket_rejects_use_from_second_event_loop() -> None:
    """L-5 regression: a bucket bound to one loop must not be driven from another."""

    async def _first(bucket: TokenBucket) -> None:
        await bucket.acquire(1.0)

    async def _second(bucket: TokenBucket) -> None:
        with pytest.raises(RuntimeError):
            await bucket.acquire(1.0)

    bucket = TokenBucket(rate_per_second=10.0, max_tokens=5.0)
    asyncio.run(_first(bucket))
    asyncio.run(_second(bucket))


def test_dedupe_hits_do_not_count_against_queue_limit(tmp_path: Path) -> None:
    """L-6 regression: a pure dedupe-hit batch succeeds even on a full queue."""

    async def _run() -> None:
        db = tmp_path / "dedupe_queue.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.02, max_queue_size=2)

        @pool.handler("job")
        async def job(payload: Any, ctx: TaskContext) -> None:
            await asyncio.sleep(10.0)

        tid = await pool.enqueue("job", {"i": 1}, dedupe_key="k1")
        await pool.start()
        try:
            await pool.enqueue("job", {"i": 2})  # queue is now full (2 active)
            # The dedupe hit reuses the existing id instead of raising QueueFullError.
            assert await pool.enqueue("job", {"i": 3}, dedupe_key="k1") == tid
            with pytest.raises(QueueFullError):
                await pool.enqueue("job", {"i": 4})
        finally:
            await pool.stop(drain_timeout=0.05)
            await pool.close()

    asyncio.run(_run())


def test_purge_finished_keeps_newest_terminal_tasks(tmp_path: Path) -> None:
    """L-9: purge_finished() removes old terminal rows but keeps the newest ones."""

    async def _run() -> None:
        db = tmp_path / "purge.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=2, poll_interval=0.02)

        @pool.handler("ok")
        async def ok(payload: Any, ctx: TaskContext) -> int:
            return int(payload["i"])

        async with pool:
            await pool.enqueue_many([("ok", {"i": i}) for i in range(10)])
            await pool.wait_until_idle(timeout=5.0)
            assert (await pool.stats()).succeeded == 10

            assert await pool.purge_finished(keep=4) == 6
            stats = await pool.stats()
            assert stats.succeeded == 4
            assert stats.total == 4

    asyncio.run(_run())


def test_wait_until_idle_can_ignore_future_scheduled_tasks(tmp_path: Path) -> None:
    """L-10: include_scheduled=False returns while only future-dated work remains."""

    async def _run() -> None:
        db = tmp_path / "scheduled.db"
        ran: list[int] = []
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.02)

        @pool.handler("job")
        async def job(payload: Any, ctx: TaskContext) -> None:
            ran.append(int(payload["i"]))

        async with pool:
            await pool.enqueue("job", {"i": 1})
            await pool.wait_until_idle(timeout=5.0)
            assert ran == [1]

            # A task delayed well into the future blocks the default idle wait...
            await pool.enqueue("job", {"i": 2}, delay=30.0)
            with pytest.raises(TimeoutError):
                await pool.wait_until_idle(timeout=0.2)

            # ...but include_scheduled=False treats it as no outstanding work.
            started = time.monotonic()
            await pool.wait_until_idle(timeout=5.0, include_scheduled=False)
            assert time.monotonic() - started < 2.0
            assert ran == [1]
            assert (await pool.stats()).pending == 1

    asyncio.run(_run())


def test_close_fences_concurrent_stats_and_enqueue(tmp_path: Path) -> None:
    """M-1 regression: close() must fence concurrent data-plane callers.

    The wrapper holds the event loop in the exact window the old code left
    open: the database is already closed but ``_closed`` is still ``False``.
    A racing ``enqueue()`` / ``stats()`` must be rejected instead of silently
    reopening the database and leaking a connection.
    """

    async def _run() -> None:
        db = tmp_path / "close_fence.db"
        pool = AsyncWorkerPool(db_path=db, num_workers=1, poll_interval=0.01)

        @pool.handler("job")
        async def job(payload: Any, ctx: TaskContext) -> int:
            return int(payload["i"])

        await pool.start()
        await pool.stop()
        assert pool._conn is not None

        db_closed = threading.Event()
        original_close_db_sync = pool._close_db_sync

        def _slow_close_db_sync() -> None:
            original_close_db_sync()
            db_closed.set()
            time.sleep(0.1)

        pool._close_db_sync = _slow_close_db_sync  # type: ignore[method-assign]
        close_task = asyncio.create_task(pool.close())
        await asyncio.to_thread(db_closed.wait)

        with pytest.raises(PoolClosedError):
            await pool.enqueue("job", {"i": 1})
        with pytest.raises(PoolClosedError):
            await pool.stats()

        await close_task
        assert pool._conn is None, "close() left a data-plane caller's connection open"

    asyncio.run(_run())


def test_pool_cannot_be_reused_across_event_loops(tmp_path: Path) -> None:
    """L-2 regression: start() binds the pool to its first running event loop."""

    pool = AsyncWorkerPool(db_path=tmp_path / "two_loops.db", num_workers=1, poll_interval=0.01)

    @pool.handler("job")
    async def job(payload: Any, ctx: TaskContext) -> int:
        return int(payload["i"])

    async def _first() -> None:
        await pool.start()
        await pool.enqueue("job", {"i": 1})
        await pool.wait_until_idle(timeout=5.0)
        await pool.stop()

    asyncio.run(_first())

    async def _second() -> None:
        with pytest.raises(RuntimeError, match="cannot be reused across different event loops"):
            await pool.start()

    asyncio.run(_second())
    pool._close_db_sync()
