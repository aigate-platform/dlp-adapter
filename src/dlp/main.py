from dlp.guardrails_rules import GuardrailsRulesClient
import asyncio
from dlp.rules import create_rules_router
from dlp.guardrails_client import (
    GuardrailsClient, GuardrailsUnavailable
)
import json
import os
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from dlp.schemas.interop import CheckRequest, CheckResult
from dlp.interop_state import (
    InteropState, StateConflict, StateCapacity
)


class CacheConflict(Exception):
    pass


class DLPUnavailable(Exception):
    pass


async def unavailable_processor(caller, payload):
    raise DLPUnavailable()


def failure(status, code, message, request_id=""):
    return JSONResponse(
        status_code=status,
        content={
            "request_id": request_id,
            "status": "failed",
            "error": {"code": code, "message": message},
        },
    )


class SyncProcessingError(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


def create_app(
    processor=None,
    credentials=None,
    max_body=1048576,
    rules_client=None,
    rules_token=None,
    rules_lock=None,
):
    app = FastAPI(title="DLP Adapter", version="1.0.0")

    app.state.processor = processor or unavailable_processor
    app.state.credentials = credentials or {}
    app.state.interop = InteropState(
        ttl=int(os.getenv("INTEROP_TTL_SECONDS", "300"))
    )

    def authenticate(request):
        auth = request.headers.get("Authorization", "")
        for name, token in app.state.credentials.items():
            if token and secrets.compare_digest(
                auth.encode(), f"Bearer {token}".encode()
            ):
                return name
        return None

    async def process(caller, payload):
        raw = await asyncio.wait_for(
            app.state.processor(caller, payload),
            timeout=30,
        )
        result = CheckResult.model_validate(raw)

        if result.request_id != payload.request_id:
            raise DLPUnavailable()

        if result.verdict != "block":
            if [f.id for f in result.fragments] != [
                f.id for f in payload.fragments
            ]:
                raise DLPUnavailable()

        if result.verdict == "allow":
            if result.fragments != payload.fragments:
                raise DLPUnavailable()

        return result.model_dump()

    async def process_sync(caller, payload):
        try:
            return await process(caller, payload)
        except CacheConflict:
            raise SyncProcessingError(409) from None
        except (DLPUnavailable, GuardrailsUnavailable, TimeoutError, ValidationError):
            raise SyncProcessingError(503) from None
        except Exception:
            raise SyncProcessingError(500) from None

    @app.post(
        "/interop/v1/check",
        response_model=CheckResult,
        responses={
            202: {"description": "Check pending"},
            410: {"description": "Result expired"},
            400: {"description": "Invalid request"},
            401: {"description": "Unauthorized"},
            409: {"description": "Request conflict"},
            413: {"description": "Payload too large"},
            503: {"description": "DLP unavailable"},
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": CheckRequest.model_json_schema()
                    }
                },
            }
        },
    )
    async def check(
        request: Request,
        async_mode: bool = False,
    ):
        caller = authenticate(request)

        if caller is None:
            return failure(401, "UNAUTHORIZED", "Access denied")

        body = bytearray()

        async for chunk in request.stream():
            if len(body) + len(chunk) > max_body:
                return failure(
                    413, "PAYLOAD_TOO_LARGE",
                    "Request body exceeds limit"
                )
            body.extend(chunk)

        try:
            payload = CheckRequest.model_validate_json(body)
        except ValidationError:
            return failure(
                400, "INVALID_REQUEST",
                "Invalid request structure"
            )

        try:
            if request.query_params.get("async") == "true" or async_mode:
                entry = app.state.interop.submit(
                    caller, payload, process_sync
                )

                status, result = app.state.interop.get(
                    caller, payload.request_id
                )

                if status == 410:
                    return failure(
                        410, "EXPIRED", "Result expired",
                        payload.request_id
                    )

                return JSONResponse(
                    status_code=202 if result["status"] == "pending" else 200,
                    content=result,
                )

            entry = app.state.interop.submit(
                caller, payload, process_sync
            )

            status, result = app.state.interop.get(
                caller, payload.request_id
            )

            if status == 410:
                return failure(
                    410, "EXPIRED", "Result expired",
                    payload.request_id
                )

            if entry.task is not None and not entry.task.done():
                await asyncio.shield(entry.task)

            if entry.result["status"] == "failed":
                status = entry.error_status

                if status == 409:
                    return failure(
                        409, "REQUEST_CONFLICT",
                        "Request identifier conflict",
                        payload.request_id
                    )

                if status == 500:
                    return failure(
                        500, "INTERNAL_ERROR",
                        "Internal processing error",
                        payload.request_id
                    )

                return failure(
                    503, "DLP_UNAVAILABLE",
                    "DLP processing unavailable",
                    payload.request_id
                )

            return {
                key: value
                for key, value in entry.result.items()
                if key != "expires_at"
            }

        except (CacheConflict, StateConflict):
            return failure(
                409, "REQUEST_CONFLICT",
                "Request identifier conflict",
                payload.request_id
            )

        except (DLPUnavailable, StateCapacity, TimeoutError, ValidationError):
            return failure(
                503, "DLP_UNAVAILABLE",
                "DLP processing unavailable",
                payload.request_id
            )

        except Exception:
            return failure(
                500, "INTERNAL_ERROR",
                "Internal processing error",
                payload.request_id
            )

    @app.get("/interop/v1/check/{request_id}")
    async def get_check(request_id: str, request: Request):
        caller = authenticate(request)

        if caller is None:
            return failure(
                401, "UNAUTHORIZED", "Access denied"
            )

        status, result = app.state.interop.get(
            caller, request_id
        )

        if status == 404:
            return failure(
                404, "NOT_FOUND", "Check not found",
                request_id
            )

        if status == 410:
            return failure(
                410, "EXPIRED", "Result expired",
                request_id
            )

        return JSONResponse(
            status_code=200,
            content=result,
        )

    app.state.rules_lock = (
        rules_lock if rules_lock is not None
        else asyncio.Lock()
    )

    app.include_router(create_rules_router(
        client=rules_client,
        token=rules_token or os.getenv("DLP_RULES_TOKEN", ""),
        lock=app.state.rules_lock,
    ))

    return app


guardrails_url = os.getenv("GUARDRAILS_BASE_URL")

guardrails = (
    GuardrailsClient(guardrails_url)
    if guardrails_url else None
)

rules_url = os.getenv("GUARDRAILS_API_URL")

app = create_app(
    rules_client=(
        GuardrailsRulesClient(rules_url)
        if rules_url else None
    ),
    processor=guardrails.scan if guardrails else None,
    credentials=json.loads(
        os.getenv("INTEROP_CREDENTIALS_JSON", "{}")
    )
)
