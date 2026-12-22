import asyncio
import secrets
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from dlp.schemas.rules import (
    Rule, RuleList, RuleCreate, RuleUpdate, Ack, Error
)


class RuleNotFound(Exception):
    pass


class RuleConflict(Exception):
    pass


class RuleInvalid(Exception):
    pass


def create_rules_router(client=None, token="", lock=None):
    router = APIRouter(
        prefix="/internal/v1/dlp/rules",
        tags=["DLP Rules"],
    )

    lock = lock if lock is not None else asyncio.Lock()

    def failure(request, status, code, message):
        trace_id = request.headers.get("X-Trace-Id") or str(uuid4())

        return JSONResponse(
            status_code=status,
            content=Error(
                code=code,
                message=message,
                trace_id=trace_id,
            ).model_dump(),
        )

    def authorize(request):
        auth = request.headers.get("Authorization", "")

        if not token or not secrets.compare_digest(
            auth.encode(), f"Bearer {token}".encode()
        ):
            return failure(
                request, 401, "UNAUTHORIZED", "Access denied"
            )

        if not request.headers.get("X-Trace-Id", "").strip():
            return failure(
                request, 400, "INVALID_REQUEST",
                "X-Trace-Id is required"
            )

        if client is None:
            return failure(
                request, 503, "DLP_UNAVAILABLE",
                "Rules engine unavailable"
            )

        return None

    async def execute(method, *args):
        return await asyncio.wait_for(
            method(*args), timeout=30
        )

    async def find_rule(rule_id):
        rules = await execute(client.list_rules)

        for item in rules:
            rule = Rule.model_validate(item)

            if rule.rule_id == rule_id:
                return rule

        raise RuleNotFound()

    def handle_error(request, exc):
        if isinstance(exc, RuleNotFound):
            return failure(
                request, 404, "NOT_FOUND", "Rule not found"
            )

        if isinstance(exc, RuleConflict):
            return failure(
                request, 409, "RULE_CONFLICT",
                "Rule cannot be changed"
            )

        if isinstance(exc, RuleInvalid):
            return failure(
                request, 422, "INVALID_RULE",
                "Invalid rule definition"
            )

        return failure(
            request, 503, "DLP_UNAVAILABLE",
            "Rules engine unavailable"
        )

    @router.get("", response_model=RuleList)
    async def list_rules(request: Request):
        denied = authorize(request)
        if denied is not None:
            return denied

        try:
            async with lock:
                items = await execute(client.list_rules)
                return RuleList(items=items)

        except Exception as exc:
            return handle_error(request, exc)

    @router.post("", status_code=201, response_model=Rule)
    async def create_rule(request: Request):
        denied = authorize(request)
        if denied is not None:
            return denied

        try:
            body = RuleCreate.model_validate(
                await request.json()
            )
        except (ValidationError, ValueError):
            return failure(
                request, 400, "INVALID_REQUEST",
                "Invalid request structure"
            )

        try:
            async with lock:
                result = await execute(
                    client.create_rule, body.definition
                )
                return Rule.model_validate(result)

        except Exception as exc:
            return handle_error(request, exc)

    @router.patch("/{id}", response_model=Rule)
    async def update_rule(id: str, request: Request):
        denied = authorize(request)
        if denied is not None:
            return denied

        try:
            body = RuleUpdate.model_validate(
                await request.json()
            )
        except (ValidationError, ValueError):
            return failure(
                request, 400, "INVALID_REQUEST",
                "Invalid request structure"
            )

        changes = body.model_dump(exclude_unset=True)

        try:
            async with lock:
                rule = await find_rule(id)

                if rule.source != "custom" and "definition" in changes:
                    raise RuleConflict()

                result = await execute(
                    client.update_rule, id, changes
                )

                return Rule.model_validate(result)

        except Exception as exc:
            return handle_error(request, exc)

    @router.delete("/{id}", response_model=Ack)
    async def delete_rule(id: str, request: Request):
        denied = authorize(request)
        if denied is not None:
            return denied

        try:
            async with lock:
                rule = await find_rule(id)

                if rule.source != "custom":
                    raise RuleConflict()

                await execute(client.delete_rule, id)

                return Ack(accepted=True)

        except Exception as exc:
            return handle_error(request, exc)

    return router
