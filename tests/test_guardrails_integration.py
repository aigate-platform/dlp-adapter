import asyncio
import os
import uuid

import pytest

from dlp.guardrails_client import GuardrailsClient
from dlp.guardrails_rules import GuardrailsRulesClient
from dlp.rules import RuleConflict
from dlp.schemas.interop import CheckRequest


URL = os.getenv("TEST_GUARDRAILS_URL")

pytestmark = pytest.mark.skipif(
    not URL,
    reason="Guardrails integration URL not configured",
)


@pytest.mark.parametrize("text,verdict", [
    ("Hello world", "allow"),
    ("Email: demo@example.com", "mask"),
])
def test_real_scan(text, verdict):
    async def scenario():
        client = GuardrailsClient(URL)
        payload = CheckRequest(
            request_id=str(uuid.uuid4()),
            fragments=[{"id": "f1", "text": text}],
        )
        result = await client.scan("test", payload)
        assert result["verdict"] == verdict

        if verdict == "mask":
            assert "demo@example.com" not in str(result)
            assert result["incident"]["detected"] is True
        else:
            assert result["fragments"][0]["text"] == text
            assert result["incident"]["detected"] is False

    asyncio.run(scenario())


def test_real_rules():
    async def scenario():
        client = GuardrailsRulesClient(URL)
        rules = await client.list_rules()
        assert rules

        rule_id = "dlp-test-" + uuid.uuid4().hex[:8]

        definition = {
            "rule_id": rule_id,
            "name": "Integration test",
            "group": "CUSTOM",
            "data_type": 6,
            "regex": "DLPTEST[0-9]{6}",
            "masking": {
                "capture_groups": [],
                "placeholder": "DLPTEST",
            },
        }

        created = await client.create_rule(definition)

        try:
            assert created["rule_id"] == rule_id
            assert created["source"] == "custom"

            updated = dict(definition)
            updated.pop("rule_id")
            updated["name"] = "Updated test"

            result = await client.update_rule(
                rule_id, {"definition": updated}
            )
            assert result["definition"]["name"] == "Updated test"

            result = await client.update_rule(
                rule_id, {"enabled": False}
            )
            assert result["enabled"] is False

        finally:
            await client.delete_rule(rule_id)

        rules = await client.list_rules()
        assert not any(
            r["rule_id"] == rule_id for r in rules
        )

    asyncio.run(scenario())


def test_builtin_protection():
    async def scenario():
        client = GuardrailsRulesClient(URL)

        with pytest.raises(RuleConflict):
            await client.update_rule(
                "pii.email", {"enabled": False}
            )

        with pytest.raises(RuleConflict):
            await client.delete_rule("pii.email")

    asyncio.run(scenario())
