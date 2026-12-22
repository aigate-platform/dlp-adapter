import pytest

from fastapi.testclient import TestClient
from dlp.main import create_app, CacheConflict, DLPUnavailable

PATH = "/interop/v1/check"
HEADERS = {"Authorization": "Bearer test-token"}

PAYLOAD = {
    "request_id": "error-001",
    "fragments": [{"id": "f1", "text": "Test"}],
}


@pytest.mark.parametrize("error,status,code", [
    (CacheConflict, 409, "REQUEST_CONFLICT"),
    (DLPUnavailable, 503, "DLP_UNAVAILABLE"),
    (RuntimeError, 500, "INTERNAL_ERROR"),
])
@pytest.mark.parametrize("async_first", [True, False])
def test_error_consistency(error, status, code, async_first):
    calls = []

    async def processor(caller, payload):
        calls.append(caller)
        raise error("Private internal details")

    app = create_app(
        processor=processor,
        credentials={"test-service": "test-token"},
    )

    with TestClient(app) as client:
        if async_first:
            response = client.post(
                PATH + "?async=true",
                json=PAYLOAD,
                headers=HEADERS,
            )
            assert response.status_code == 202

        response = client.post(
            PATH,
            json=PAYLOAD,
            headers=HEADERS,
        )

        assert response.status_code == status
        assert response.json()["error"]["code"] == code

        response = client.get(
            PATH + "/error-001",
            headers=HEADERS,
        )

        assert response.status_code == 200
        assert response.json()["status"] == "failed"
        assert response.json()["error"]["code"] == code
        assert "Private internal details" not in response.text
        assert len(calls) == 1
