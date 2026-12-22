import time

from fastapi.testclient import TestClient

from dlp.main import create_app


HEADERS = {"Authorization": "Bearer token-a"}

PAYLOAD = {
    "request_id": "async-001",
    "fragments": [{"id": "f1", "text": "Hello"}],
}


def test_async_api():
    calls = []

    async def processor(caller, payload):
        calls.append(caller)
        return {
            "request_id": payload.request_id,
            "status": "done",
            "verdict": "allow",
            "fragments": [
                f.model_dump() for f in payload.fragments
            ],
            "incident": {
                "detected": False,
                "entity_counts": {},
            },
        }

    app = create_app(
        processor=processor,
        credentials={
            "service-a": "token-a",
            "service-b": "token-b",
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/interop/v1/check?async=true",
            json=PAYLOAD,
            headers=HEADERS,
        )

        assert response.status_code == 202
        assert response.json()["status"] == "pending"

        path = "/interop/v1/check/async-001"

        for _ in range(100):
            response = client.get(path, headers=HEADERS)
            if response.json()["status"] == "done":
                break
            time.sleep(0.01)

        assert response.status_code == 200
        assert response.json()["status"] == "done"
        assert response.json()["expires_at"].endswith("Z")

        assert client.get(path, headers=HEADERS).status_code == 200
        assert len(calls) == 1

        assert client.get(
            path,
            headers={"Authorization": "Bearer token-b"},
        ).status_code == 404

        assert client.get(path).status_code == 401

        assert client.get(
            "/interop/v1/check/unknown",
            headers=HEADERS,
        ).status_code == 404

        changed = {
            **PAYLOAD,
            "fragments": [{"id": "f1", "text": "Changed"}],
        }

        assert client.post(
            "/interop/v1/check?async=true",
            json=changed,
            headers=HEADERS,
        ).status_code == 409

        entry = app.state.interop.entries[
            ("service-a", "async-001")
        ]
        entry.expires = time.time() - 1

        assert client.get(
            path, headers=HEADERS
        ).status_code == 410
