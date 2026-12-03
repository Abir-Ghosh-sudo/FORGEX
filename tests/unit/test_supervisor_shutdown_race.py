"""Regression tests for supervisor shutdown racing with process creation."""

from __future__ import annotations

import asyncio
import sys

import pytest

from forgex.runtime.supervisor import ProcessSupervisor


@pytest.mark.asyncio
async def test_shutdown_cannot_miss_a_process_being_spawned(tmp_path, monkeypatch):
    supervisor = ProcessSupervisor(terminate_grace_period=1.0)
    spawn_entered = asyncio.Event()
    allow_spawn = asyncio.Event()
    original_spawn = supervisor._spawn

    async def delayed_spawn(argv, *, cwd, env):
        spawn_entered.set()
        await allow_spawn.wait()
        return await original_spawn(argv, cwd=cwd, env=env)

    monkeypatch.setattr(supervisor, "_spawn", delayed_spawn)
    execution = asyncio.create_task(
        supervisor.execute(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=tmp_path,
            timeout=40,
        )
    )

    try:
        await asyncio.wait_for(spawn_entered.wait(), timeout=5)
        shutdown = asyncio.create_task(supervisor.shutdown())
        await asyncio.sleep(0)
        allow_spawn.set()

        await asyncio.wait_for(shutdown, timeout=10)
        result = await asyncio.wait_for(execution, timeout=10)

        assert supervisor.is_closed
        assert result.return_code != 0
        assert supervisor._processes == {}
    finally:
        allow_spawn.set()
        await supervisor.shutdown()
        if not execution.done():
            execution.cancel()
            with pytest.raises(asyncio.CancelledError):
                await execution
