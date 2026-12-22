import asyncio
import secrets

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict


class RuleNotFound(Exception):
    pass


class RuleConflict(Exception):
    pass


class RuleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition: dict


def create_rules_router(client=None, token="", lock=None):
    router = APIRouter(
        prefix="/internal/v1/dlp/rules",
        tags=["DLP Rules"],
    )

    lock = lock if lock is not None else asyncio.Lock()

    def authorize(request):
        auth = request.headers.get("Authorization", "")

        if not token or not secrets.compare_digest(
            auth.encode(), f"Bearer {token}".encode()
        ):
            raise HTTPException(401, "Access denied")

        if client is None:
            raise HTTPException(503, "Rules engine unavailable")

    async def execute(method, *args):
        try:
            return await asyncio.wait_for(
                method(*args), timeout=30
            )
        except RuleNotFound:
            raise HTTPException(404, "Rule not found") from None
        except RuleConflict:
            raise HTTPException(409, "Rule conflict") from None
        except Exception:
            raise HTTPException(
                503, "Rules engine unavailable"
            ) from None

    async def check_mutable(rule_id):
        rules = await execute(client.list_rules)

        for rule in rules:
            if rule["id"] == rule_id:
                if rule.get("builtin") is not False:
                    raise HTTPException(
                        409, "Built-in rule cannot be changed"
                    )
                return

        raise HTTPException(404, "Rule not found")

    @router.get("")
    async def list_rules(request: Request):
        authorize(request)

        async with lock:
            return await execute(client.list_rules)

    @router.post("", status_code=201)
    async def create_rule(
        body: RuleDefinition, request: Request
    ):
        authorize(request)

        async with lock:
            return await execute(
                client.create_rule, body.definition
            )

    @router.patch("/{id}")
    async def update_rule(
        id: str, body: RuleDefinition, request: Request
    ):
        authorize(request)

        async with lock:
            await check_mutable(id)

            return await execute(
                client.update_rule, id, body.definition
            )

    @router.delete("/{id}", status_code=204)
    async def delete_rule(id: str, request: Request):
        authorize(request)

        async with lock:
            await check_mutable(id)
            await execute(client.delete_rule, id)

    return router
