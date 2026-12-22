from fastapi.testclient import TestClient

from dlp.main import create_app


PATH = "/internal/v1/dlp/rules"
HEADERS = {"Authorization": "Bearer rules-test"}


class FakeRulesClient:
    def __init__(self):
        self.rules = {
            "builtin-1": {
                "id": "builtin-1",
                "builtin": True,
                "definition": {"name": "Built-in"},
            }
        }

    async def list_rules(self):
        return list(self.rules.values())

    async def create_rule(self, definition):
        rule = {
            "id": "custom-1",
            "builtin": False,
            "definition": definition,
        }
        self.rules[rule["id"]] = rule
        return rule

    async def update_rule(self, rule_id, definition):
        self.rules[rule_id]["definition"] = definition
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

        rule_id = response.json()["id"]
        url = f"{PATH}/{rule_id}"

        response = client.patch(
            url,
            json={"definition": {"name": "Updated"}},
            headers=HEADERS,
        )
        assert response.status_code == 200
        assert response.json()["definition"]["name"] == "Updated"

        assert len(client.get(
            PATH, headers=HEADERS
        ).json()) == 2

        assert client.delete(
            url, headers=HEADERS
        ).status_code == 204

        assert len(client.get(
            PATH, headers=HEADERS
        ).json()) == 1

        assert client.delete(
            url, headers=HEADERS
        ).status_code == 404


def test_builtin_protection():
    with make_client(FakeRulesClient()) as client:
        assert client.delete(
            PATH + "/builtin-1",
            headers=HEADERS,
        ).status_code == 409


def test_rules_auth():
    with make_client(FakeRulesClient()) as client:
        assert client.get(PATH).status_code == 401


def test_engine_unavailable():
    with make_client(None) as client:
        assert client.get(
            PATH, headers=HEADERS
        ).status_code == 503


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
        ).json()) == 1
