import time

from fastapi.testclient import TestClient
from dlp.main import create_app

PATH = "/interop/v1/check"
HEADERS = {"Authorization": "Bearer token-a"}

PAYLOAD = {
    "request_id": "repeat-001",
    "fragments": [{"id": "f1", "text": "Hello"}],
}


def setup():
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

    return app, calls


def test_sync_repeat():
    app, calls = setup()

    with TestClient(app) as client:
        first = client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        )
        second = client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        )

        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json() == second.json()
        assert len(calls) == 1


def test_sync_conflict():
    app, calls = setup()

    with TestClient(app) as client:
        assert client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        ).status_code == 200

        changed = {
            **PAYLOAD,
            "fragments": [
                {"id": "f1", "text": "Changed"}
            ],
        }

        response = client.post(
            PATH, json=changed, headers=HEADERS
        )

        assert response.status_code == 409
        assert len(calls) == 1


def test_caller_isolation():
    app, calls = setup()

    with TestClient(app) as client:
        assert client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        ).status_code == 200

        assert client.post(
            PATH,
            json=PAYLOAD,
            headers={
                "Authorization": "Bearer token-b"
            },
        ).status_code == 200

        assert calls == ["service-a", "service-b"]


def test_sync_then_async():
    app, calls = setup()

    with TestClient(app) as client:
        assert client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        ).status_code == 200

        response = client.post(
            PATH + "?async=true",
            json=PAYLOAD,
            headers=HEADERS,
        )

        assert response.status_code == 200
        assert response.json()["status"] == "done"
        assert len(calls) == 1


def test_async_then_sync_and_expiry():
    app, calls = setup()

    with TestClient(app) as client:
        response = client.post(
            PATH + "?async=true",
            json=PAYLOAD,
            headers=HEADERS,
        )

        assert response.status_code == 202

        response = client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        )

        assert response.status_code == 200
        assert response.json()["status"] == "done"
        assert len(calls) == 1

        entry = app.state.interop.entries[
            ("service-a", PAYLOAD["request_id"])
        ]
        entry.expires = time.time() - 1

        response = client.post(
            PATH, json=PAYLOAD, headers=HEADERS
        )

        assert response.status_code == 410
        assert len(calls) == 1
