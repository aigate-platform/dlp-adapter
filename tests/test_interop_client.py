from datetime import datetime, timedelta, timezone
import asyncio

import httpx
import pytest

from dlp.interop_client import InteropClient, CheckRejected
from dlp.schemas.interop import CheckRequest


PAYLOAD = CheckRequest(
    request_id="partner-001",
    fragments=[
        {"id": "f1", "text": "demo@example.com"},
        {"id": "f2", "text": "Hello"},
    ],
)

RESULT = {
    "request_id": "partner-001",
    "status": "done",
    "verdict": "mask",
    "fragments": [
        {"id": "f1", "text": "<EMAIL_1>"},
        {"id": "f2", "text": "Hello"},
    ],
    "incident": {
        "detected": True,
        "entity_counts": {"email": 1},
    },
}


def make_client(handler):
    return InteropClient(
        base_url="https://partner.test",
        token="test-token",
        timeout=0.1,
        poll_interval=0.001,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_success(mode):
    async def scenario():
        calls = []

        def handler(request):
            if mode == "async" and request.method == "POST":
                return httpx.Response(
                    202,
                    json={
                        "request_id": PAYLOAD.request_id,
                        "status": "pending",
                    },
                )

            result = dict(RESULT)

            if mode == "async":
                result["expires_at"] = (
                    datetime.now(timezone.utc)
                    + timedelta(minutes=5)
                ).isoformat()

            return httpx.Response(200, json=result)

        async def model(fragments):
            calls.extend(fragments)

        await make_client(handler).forward(PAYLOAD, model)

        assert len(calls) == 2
        assert calls[0].text == "<EMAIL_1>"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "mode",
    [
        "block",
        "timeout",
        "unknown_verdict",
        "missing_fragment",
        "wrong_id",
        "wrong_fragment_id",
        "failed",
        "unavailable",
    ],
)
def test_fail_closed(mode):
    async def scenario():
        calls = []

        async def handler(request):
            data = dict(RESULT)

            if mode == "block":
                data.update(verdict="block", fragments=[])

            elif mode == "timeout":
                await asyncio.sleep(1)

            elif mode == "unknown_verdict":
                data["verdict"] = "unknown"

            elif mode == "missing_fragment":
                data["fragments"] = data["fragments"][:1]

            elif mode == "wrong_id":
                data["request_id"] = "another-request"

            elif mode == "wrong_fragment_id":
                data["fragments"] = [
                    {"id": "wrong", "text": "Hello"},
                    data["fragments"][1],
                ]

            elif mode == "failed":
                data["status"] = "failed"

            elif mode == "unavailable":
                return httpx.Response(503)

            return httpx.Response(200, json=data)

        async def model(fragments):
            calls.append(fragments)

        with pytest.raises(CheckRejected):
            await make_client(handler).forward(PAYLOAD, model)

        assert calls == []

    asyncio.run(scenario())


@pytest.mark.parametrize("expiry", [
    None,
    "invalid-date",
    "2000-01-01T00:00:00Z",
    "2099-01-01T00:00:00",
])
def test_invalid_async_expiry(expiry):
    async def scenario():
        calls = []

        def handler(request):
            if request.method == "POST":
                return httpx.Response(
                    202,
                    json={
                        "request_id": PAYLOAD.request_id,
                        "status": "pending",
                    },
                )

            result = dict(RESULT)

            if expiry is not None:
                result["expires_at"] = expiry

            return httpx.Response(200, json=result)

        async def model(fragments):
            calls.extend(fragments)

        with pytest.raises(CheckRejected):
            await make_client(handler).forward(PAYLOAD, model)

        assert not calls

    asyncio.run(scenario())
