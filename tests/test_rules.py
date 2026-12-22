import pytest
from fastapi.testclient import TestClient

from dlp.main import create_app

PATH = "/internal/v1/dlp/rules"

HEADERS = {
    "Authorization": "Bearer rules-test",
    "X-Trace-Id": "trace-test",
}


class FakeRulesClient:

    def __init__(self):
        self.rules = {
            "builtin-1": {
                "rule_id": "builtin-1",
                "source": "builtin",
                "enabled": True,
                "definition": {"name": "Built-in"},
            }
        }

    async def list_rules(self):
        return list(self.rules.values())

    async def create_rule(self, definition):
        rule = {
            "rule_id": "custom-1",
            "source": "custom",
            "enabled": True,
            "definition": definition,
        }
        self.rules[rule["rule_id"]] = rule
        return rule

    async def update_rule(self, rule_id, changes):
        self.rules[rule_id].update(changes)
        return self.rules[rule_id]

    async def delete_rule(self, rule_id):
        del self.rules[rule_id]


def make_client(engine):
    return TestClient(create_app(
        rules_client=engine,
        rules_token="rules-test",
    ))


def test_rule_lifecycle():
    with make_client(FakeRulesClient()) as client:
        response = client.post(
            PATH,
            json={"definition": {"name": "Test"}},
            headers=HEADERS,
        )

        assert response.status_code == 201
        rule = response.json()

        assert set(rule) == {
            "rule_id", "source", "enabled", "definition"
        }

        assert rule["source"] == "custom"
        assert rule["enabled"] is True

        url = f"{PATH}/{rule['rule_id']}"

        response = client.patch(
            url,
            json={
                "definition": {"name": "Updated"},
                "enabled": False,
            },
            headers=HEADERS,
        )

        assert response.status_code == 200
        assert response.json()["definition"]["name"] == "Updated"
        assert response.json()["enabled"] is False

        response = client.get(PATH, headers=HEADERS)
        assert response.status_code == 200
        assert len(response.json()["items"]) == 2

        response = client.delete(url, headers=HEADERS)
        assert response.status_code == 200
        assert response.json() == {"accepted": True}

        response = client.get(PATH, headers=HEADERS)
        assert len(response.json()["items"]) == 1

        assert client.delete(
            url, headers=HEADERS
        ).status_code == 404


def test_builtin_delete_protection():
    with make_client(FakeRulesClient()) as client:
        assert client.delete(
            PATH + "/builtin-1",
            headers=HEADERS,
        ).status_code == 409


def test_builtin_definition_protection():
    with make_client(FakeRulesClient()) as client:
        assert client.patch(
            PATH + "/builtin-1",
            json={"definition": {"name": "Changed"}},
            headers=HEADERS,
        ).status_code == 409


def test_builtin_enabled_update():
    with make_client(FakeRulesClient()) as client:
        response = client.patch(
            PATH + "/builtin-1",
            json={"enabled": False},
            headers=HEADERS,
        )

        assert response.status_code == 200
        assert response.json()["enabled"] is False


def test_rules_auth():
    with make_client(FakeRulesClient()) as client:
        assert client.get(PATH).status_code == 401


def test_wrong_token():
    with make_client(FakeRulesClient()) as client:
        assert client.get(
            PATH,
            headers={
                "Authorization": "Bearer wrong",
                "X-Trace-Id": "trace-test",
            },
        ).status_code == 401


def test_missing_trace_id():
    with make_client(FakeRulesClient()) as client:
        response = client.get(
            PATH,
            headers={"Authorization": "Bearer rules-test"},
        )

        assert response.status_code == 400
        assert response.json()["trace_id"]


def test_engine_unavailable():
    with make_client(None) as client:
        response = client.get(PATH, headers=HEADERS)
        assert response.status_code == 503
        assert response.json()["code"] == "DLP_UNAVAILABLE"


def test_write_failure():
    class BrokenClient(FakeRulesClient):
        async def create_rule(self, definition):
            raise RuntimeError("Write failed")

    with make_client(BrokenClient()) as client:
        response = client.post(
            PATH,
            json={"definition": {"name": "Test"}},
            headers=HEADERS,
        )

        assert response.status_code == 503
        assert len(client.get(
            PATH, headers=HEADERS
        ).json()["items"]) == 1


@pytest.mark.parametrize("body", [
    {},
    {"definition": None},
    {"definition": "invalid"},
    {"definition": {}, "unexpected": True},
])
def test_invalid_create(body):
    with make_client(FakeRulesClient()) as client:
        assert client.post(
            PATH, json=body, headers=HEADERS
        ).status_code == 400


@pytest.mark.parametrize("body", [
    {"enabled": "false"},
    {"enabled": None},
    {"definition": None},
    {"unknown": True},
])
def test_invalid_update(body):
    with make_client(FakeRulesClient()) as client:
        assert client.patch(
            PATH + "/builtin-1",
            json=body,
            headers=HEADERS,
        ).status_code == 400


def test_error_contract():
    with make_client(FakeRulesClient()) as client:
        response = client.delete(
            PATH + "/missing",
            headers=HEADERS,
        )

        assert response.status_code == 404
        assert response.json() == {
            "code": "NOT_FOUND",
            "message": "Rule not found",
            "trace_id": "trace-test",
        }
