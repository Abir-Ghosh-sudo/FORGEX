"""Application resource lifecycle regression tests."""

from __future__ import annotations

import pytest

from forgex.core.application import ForgexApplication


class FakeModelManager:
    def __init__(self):
        self.close_calls = 0

    def generate(self, messages, **kwargs):
        return "{}"

    async def generate_async(self, messages, **kwargs):
        return "{}"

    def close(self):
        self.close_calls += 1


@pytest.mark.asyncio
@pytest.mark.parametrize("start_first", [False, True])
async def test_application_shutdown_closes_model_manager(tmp_path, start_first):
    manager = FakeModelManager()
    application = ForgexApplication(workspace=tmp_path, model_manager=manager)

    if start_first:
        await application.start()

    await application.shutdown()

    assert manager.close_calls == 1
    assert application.is_shutdown
