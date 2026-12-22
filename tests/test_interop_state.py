import asyncio

import pytest

from dlp.interop_state import InteropState, StateConflict
from dlp.schemas.interop import CheckRequest


def test_async_lifecycle():
    async def scenario():
        now = [1000]
        calls = []

        state = InteropState(
            ttl=60,
            clock=lambda: now[0],
        )

        payload = CheckRequest(
            request_id="req-001",
            fragments=[{"id": "f1", "text": "Hello"}],
        )

        async def processor(caller, request):
            calls.append(caller)
            return {
                "request_id": request.request_id,
                "status": "done",
                "verdict": "allow",
                "fragments": [
                    f.model_dump() for f in request.fragments
                ],
                "incident": {
                    "detected": False,
                    "entity_counts": {},
                },
            }

        entry = state.submit("service-a", payload, processor)

        assert state.get("service-a", "req-001")[1]["status"] == "pending"
        assert state.get("service-b", "req-001")[0] == 404

        duplicate = state.submit(
            "service-a", payload, processor
        )

        assert duplicate is entry

        await entry.task

        for _ in range(2):
            code, result = state.get("service-a", "req-001")
            assert code == 200
            assert result["status"] == "done"
            assert result["expires_at"].endswith("Z")

        assert len(calls) == 1

        changed = CheckRequest(
            request_id="req-001",
            fragments=[{"id": "f1", "text": "Changed"}],
        )

        with pytest.raises(StateConflict):
            state.submit("service-a", changed, processor)

        now[0] += 61

        assert state.get("service-a", "req-001")[0] == 410

        now[0] += 60

        assert state.get("service-a", "req-001")[0] == 404

    asyncio.run(scenario())


def test_async_failure():
    async def scenario():
        state = InteropState(ttl=60)

        payload = CheckRequest(
            request_id="req-002",
            fragments=[
                {"id": "f1", "text": "demo@example.com"}
            ],
        )

        async def processor(caller, request):
            raise RuntimeError("demo@example.com")

        entry = state.submit("service-a", payload, processor)

        await entry.task

        code, result = state.get("service-a", "req-002")

        assert code == 200
        assert result["status"] == "failed"
        assert "demo@example.com" not in str(result)

    asyncio.run(scenario())
