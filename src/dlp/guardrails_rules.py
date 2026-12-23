from urllib.parse import quote

import httpx

from dlp.rules import (
    RuleNotFound,
    RuleConflict,
    RuleInvalid,
)


class GuardrailsRulesClient:

    def __init__(self, base_url, timeout=10):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def request(self, method, path="", body=None):
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            follow_redirects=False,
        ) as client:
            response = await client.request(
                method,
                "/v1/rules" + path,
                json=body,
            )

        if response.status_code == 404:
            raise RuleNotFound()

        if response.status_code == 409:
            raise RuleConflict()

        if response.status_code in (400, 422):
            raise RuleInvalid()

        response.raise_for_status()
        return response.json()

    @staticmethod
    def normalize(data):
        return {
            "rule_id": data["rule_id"],
            "source": data["source"],
            "enabled": data["enabled"],
            "definition": {
                k: v for k, v in data.items()
                if k not in (
                    "rule_id", "source", "enabled"
                )
            },
        }

    async def list_rules(self):
        data = await self.request("GET")
        return [
            self.normalize(rule)
            for rule in data["rules"]
        ]

    async def create_rule(self, definition):
        if {"source", "enabled"} & definition.keys():
            raise RuleInvalid()

        data = await self.request(
            "POST", body=definition
        )
        return self.normalize(data)

    async def update_rule(self, rule_id, changes):
        path = "/" + quote(rule_id, safe="")
        current = await self.request("GET", path)

        if current["source"] != "custom":
            if "definition" in changes:
                raise RuleConflict()

            if changes.get("enabled") is False:
                raise RuleConflict()

        if "definition" in changes:
            if "enabled" in changes:
                raise RuleInvalid()

            definition = changes["definition"]

            if {"rule_id", "source", "enabled"} & definition.keys():
                raise RuleInvalid()

            current = await self.request(
                "PUT", path, definition
            )

        if "enabled" in changes:
            current = await self.request(
                "PATCH", path,
                {"enabled": changes["enabled"]}
            )

        return self.normalize(current)

    async def delete_rule(self, rule_id):
        path = "/" + quote(rule_id, safe="")
        current = await self.request("GET", path)

        if current["source"] != "custom":
            raise RuleConflict()

        await self.request("DELETE", path)
