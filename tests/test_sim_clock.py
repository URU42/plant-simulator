"""시뮬레이터 시계 (기획서 7.4): 모든 구성요소는 컴퓨터 시계가 아니라 이 시계를 본다."""
import asyncio
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

from common import sim_clock
from common.sim_clock import KST, SimClock, align_down, floor_to_interval


def test_align_down_to_interval():
    t = datetime(2026, 11, 8, 17, 23, 17, tzinfo=KST)
    assert align_down(t, 10) == datetime(2026, 11, 8, 17, 23, 10, tzinfo=KST)
    assert floor_to_interval(t, 600) == datetime(2026, 11, 8, 17, 20, 0, tzinfo=KST)


async def test_backfill_clock_never_sleeps():
    start = datetime(2026, 8, 1, tzinfo=KST)
    clock = SimClock.backfill(start)
    t0 = time.monotonic()
    await clock.sleep_until(start + timedelta(days=30))
    assert time.monotonic() - t0 < 0.05
    assert clock.now() == start + timedelta(days=30)


async def test_accelerated_clock_runs_speed_times_faster(monkeypatch):
    start = datetime(2026, 11, 8, tzinfo=KST)
    elapsed = 0.0
    requested = []

    async def sleep(seconds: float) -> None:
        nonlocal elapsed
        requested.append(seconds)
        # 이벤트 루프가 요청 시각보다 25ms 늦게 재개되는 경우를 포함한다.
        elapsed += seconds + 0.025

    monkeypatch.setattr(sim_clock, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(sim_clock, "asyncio", SimpleNamespace(sleep=sleep))
    clock = SimClock.accelerated(start, speed=600)
    await clock.sleep_until(start + timedelta(seconds=60))
    assert requested == [0.1]
    assert clock.now() == start + timedelta(seconds=75)


async def test_live_clock_tracks_wall_time():
    clock = SimClock.live()
    now = clock.now()
    assert now.tzinfo is not None
    assert abs((now - datetime.now(KST)).total_seconds()) < 1
    await clock.sleep_until(now)   # 과거 시각은 즉시 반환


async def test_controlled_clock_pauses_wait_and_changes_speed():
    import asyncio
    from common.sim_clock import ControlledClock

    start = datetime(2026, 11, 24, tzinfo=KST)
    clock = ControlledClock(start)
    deadline = asyncio.create_task(clock.sleep_until(start + timedelta(seconds=2)))
    await asyncio.sleep(0.02)
    assert not deadline.done() and clock.now() == start
    clock.update(phase="running", rate=20)
    await asyncio.sleep(0.02)
    clock.update(phase="paused")
    frozen = clock.now()
    await asyncio.sleep(0.12)
    assert clock.now() == frozen and not deadline.done()
    clock.update(phase="running", rate=60)
    await asyncio.wait_for(deadline, timeout=0.5)
    assert clock.now() >= start + timedelta(seconds=2)
