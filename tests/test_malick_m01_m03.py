import asyncio
import pytest
from httpx import ASGITransport, AsyncClient

from dlp.guardrails_stub import (
    GuardrailsIncompleteError,
    GuardrailsStubClient,
    GuardrailsTimeoutError,
    build_stub_processor,
)
from dlp.interop_state import InteropState
from dlp.main import create_app
from dlp.schemas.interop import CheckRequest, Fragment


@pytest.mark.asyncio
async def test_m01_guardrails_stub_cases_and_counter():
    stub = GuardrailsStubClient()

    r_safe = await stub.scan(["Safe text without sensitive data"])
    assert r_safe.placeholders == []
    assert stub.scan_call_count == 1

    r_safe_ru = await stub.scan(["Безопасный текст без персональных данных"])
    assert r_safe_ru.placeholders == []
    assert stub.scan_call_count == 2

    r_phone = await stub.scan(["Call +7 (999) 123-45-67 now"])
    assert r_phone.maskedTexts == ["Call <PHONE_1> now"]
    assert len(r_phone.placeholders) == 1
    assert stub.scan_call_count == 3

    r_email = await stub.scan(["Send to demo@example.com and cc demo@example.com"])
    assert r_email.maskedTexts == ["Send to <EMAIL_1> and cc <EMAIL_1>"]
    assert len(r_email.placeholders) == 1
    assert stub.scan_call_count == 4

    with pytest.raises(GuardrailsTimeoutError):
        await stub.scan(["__SIMULATE_TIMEOUT__"])
    with pytest.raises(GuardrailsIncompleteError):
        await stub.scan(["__SIMULATE_INCOMPLETE__"])


@pytest.mark.asyncio
async def test_m02_m03_deduplication_conflict_and_caller_isolation():
    stub = GuardrailsStubClient()
    app = create_app(
        processor=build_stub_processor(stub),
        credentials={"routing": "tok-r", "backend": "tok-b"},
    )
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "request_id": "req-m02-1",
            "fragments": [{"id": "f1", "text": "Call +7 (999) 123-45-67 now"}],
        }
        res1, res2 = await asyncio.gather(
            client.post("/interop/v1/check", json=payload, headers={"Authorization": "Bearer tok-r"}),
            client.post("/interop/v1/check", json=payload, headers={"Authorization": "Bearer tok-r"}),
        )
        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json() == res2.json()
        assert stub.scan_call_count == 1

        diff_payload = {
            "request_id": "req-m02-1",
            "fragments": [{"id": "f1", "text": "Modified text"}],
        }
        res_conflict = await client.post(
            "/interop/v1/check", json=diff_payload, headers={"Authorization": "Bearer tok-r"}
        )
        assert res_conflict.status_code == 409

        res_other = await client.post(
            "/interop/v1/check", json=payload, headers={"Authorization": "Bearer tok-b"}
        )
        assert res_other.status_code == 200
        assert stub.scan_call_count == 2


@pytest.mark.asyncio
async def test_m03_parallel_failure_release_and_memory_eviction():
    stub = GuardrailsStubClient()
    app = create_app(
        processor=build_stub_processor(stub),
        credentials={"routing": "tok-r"},
    )
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        fail_payload = {
            "request_id": "req-fail-1",
            "fragments": [{"id": "f1", "text": "__SIMULATE_TIMEOUT__"}],
        }
        r1, r2 = await asyncio.gather(
            client.post("/interop/v1/check", json=fail_payload, headers={"Authorization": "Bearer tok-r"}),
            client.post("/interop/v1/check", json=fail_payload, headers={"Authorization": "Bearer tok-r"}),
        )
        assert r1.status_code == 503
        assert r2.status_code == 503
        assert stub.scan_call_count == 1

    # Memory byte limit eviction check
    state = InteropState(ttl=60, capacity=10, max_bytes=300)
    p1 = CheckRequest(request_id="r1", fragments=[Fragment(id="1", text="x" * 100)])
    p2 = CheckRequest(request_id="r2", fragments=[Fragment(id="1", text="y" * 100)])

    async def ok_proc(caller, req):
        return {"request_id": req.request_id, "status": "done", "data": "z" * 200}

    e1 = state.submit("svc", p1, ok_proc)
    await e1.task
    e2 = state.submit("svc", p2, ok_proc)
    await e2.task
    assert ("svc", "r1") not in state.entries
