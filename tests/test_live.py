import io
import json

import pytest
from textual.widgets import DataTable, Static

from textual_openui import live
from textual_openui.demo import Demo
from textual_openui.renderer import OpenUI


@pytest.mark.asyncio
async def test_gateway_reads_delta_events_and_closes_connection(monkeypatch):
    response = io.BytesIO(
        b': proxy heartbeat\n\n'
        b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"root = Stack(["}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"])"}}]}\n\n'
        b'data: [DONE]\n\n'
        b'data: {"choices":[{"delta":{"content":"ignored"}}]}\n'
    )

    def open_fake(request, *, timeout):
        assert request.full_url == "https://api.thesys.dev/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer not-a-real-key"
        body = json.loads(request.data)
        assert body["model"] == "provider/test"
        assert body["stream"] is True
        assert body["messages"][-1] == {"role": "user", "content": "test"}
        return response

    monkeypatch.setattr(live, "urlopen", open_fake)
    assert [d async for d in live.completions("test", model="provider/test", api_key="not-a-real-key")] == [
        "root = Stack([", "])",
    ]
    assert response.closed


@pytest.mark.asyncio
async def test_live_deltas_reach_native_widget_and_replay_is_disabled():
    async def chunks():
        yield 'root = Stack([grid])\ngrid = Table([Col("Name", people)])\n'
        yield 'people = ["Ada", "Bo"]\n'

    app = Demo(live=chunks)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.query_one(OpenUI).query_one(DataTable).row_count == 2
        assert app.query_one("#status", Static).render().plain.startswith("●  COMPLETE")
        assert app.check_action("replay", ()) is False
