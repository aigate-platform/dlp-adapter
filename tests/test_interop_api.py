from fastapi.testclient import TestClient

from dlp.main import create_app, CacheConflict, DLPUnavailable


HEADERS = {"Authorization": "Bearer test-token"}

PAYLOAD = {
    "request_id": "req-001",
    "fragments": [
        {
            "id": "f1",
            "text": "demo@example.com demo@example.com"
        },
        {"id": "f2", "text": "Hello"},
    ],
}


def make_client(processor=None, limit=1048576):
    return TestClient(create_app(
        processor=processor,
        credentials={"test-service": "test-token"},
        max_body=limit,
    ))


async def mock_processor(caller, payload):
    return {
        "request_id": payload.request_id,
        "status": "done",
        "verdict": "mask",
        "fragments": [
            {
                "id": f.id,
                "text": f.text.replace(
                    "demo@example.com", "<EMAIL_1>"
                )
            }
            for f in payload.fragments
        ],
        "incident": {
            "detected": True,
            "entity_counts": {"email": 2},
        },
    }


def test_mask():
    response = make_client(mock_processor).post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["verdict"] == "mask"
    assert [f["id"] for f in data["fragments"]] == ["f1", "f2"]
    assert data["incident"]["entity_counts"]["email"] == 2
    assert "demo@example.com" not in response.text
    assert "placeholders" not in data


def test_unauthorized():
    response = make_client().post(
        "/interop/v1/check", json=PAYLOAD
    )
    assert response.status_code == 401


def test_invalid_requests():
    async def forbidden_scan(caller, payload):
        raise AssertionError("Scan must not be called")

    client = make_client(forbidden_scan)

    for fragments in [[], [PAYLOAD["fragments"][0]] * 2]:
        response = client.post(
            "/interop/v1/check",
            json={"request_id": "req-002", "fragments": fragments},
            headers=HEADERS,
        )
        assert response.status_code == 400
        assert response.json()["status"] == "failed"


def test_payload_limit():
    response = make_client(limit=10).post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 413


def test_engine_unavailable():
    response = make_client().post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 503
    assert response.json()["status"] == "failed"
    assert "demo@example.com" not in response.text
    assert "verdict" not in response.json()


def test_cache_conflict():
    async def conflict(caller, payload):
        raise CacheConflict()

    response = make_client(conflict).post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 409


def test_missing_fragment():
    async def incomplete(caller, payload):
        result = await mock_processor(caller, payload)
        result["fragments"].pop()
        return result

    response = make_client(incomplete).post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 503


def test_wrong_request_id():
    async def wrong_id(caller, payload):
        result = await mock_processor(caller, payload)
        result["request_id"] = "wrong"
        return result

    response = make_client(wrong_id).post(
        "/interop/v1/check",
        json=PAYLOAD,
        headers=HEADERS,
    )
    assert response.status_code == 503
