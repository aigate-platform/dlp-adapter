import asyncio
import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timezone


class StateConflict(Exception):
    pass


class StateCapacity(Exception):
    pass


@dataclass
class Entry:
    fingerprint: str
    result: dict
    expires: float | None = None
    task: asyncio.Task | None = None
    error_status: int = 503


class InteropState:
    def __init__(self, ttl, capacity=128, clock=time.time):
        if ttl <= 0 or capacity <= 0:
            raise ValueError("Invalid state configuration")

        self.ttl = ttl
        self.capacity = capacity
        self.clock = clock
        self.entries = {}

    def cleanup(self):
        now = self.clock()

        for key, entry in list(self.entries.items()):
            if entry.expires is not None:
                if now >= entry.expires + self.ttl:
                    del self.entries[key]

    def submit(self, caller, payload, processor):
        self.cleanup()

        key = (caller, payload.request_id)

        fingerprint = hashlib.sha256(
            payload.model_dump_json().encode()
        ).hexdigest()

        existing = self.entries.get(key)

        if existing is not None:
            if existing.fingerprint != fingerprint:
                raise StateConflict()
            return existing

        if len(self.entries) >= self.capacity:
            raise StateCapacity()

        entry = Entry(
            fingerprint=fingerprint,
            result={
                "request_id": payload.request_id,
                "status": "pending",
            },
        )

        self.entries[key] = entry

        async def run():
            try:
                entry.result = await processor(caller, payload)
            except Exception as exc:
                entry.error_status = getattr(exc, 'status_code', 503)

                errors = {
                    409: (
                        "REQUEST_CONFLICT",
                        "Request identifier conflict",
                    ),
                    500: (
                        "INTERNAL_ERROR",
                        "Internal processing error",
                    ),
                    503: (
                        "DLP_UNAVAILABLE",
                        "DLP processing unavailable",
                    ),
                }

                code, message = errors.get(
                    entry.error_status, errors[503]
                )
                entry.result = {
                    "request_id": payload.request_id,
                    "status": "failed",
                    "error": {
                        "code": code,
                        "message": message,
                    },
                }
            finally:
                entry.expires = self.clock() + self.ttl

                entry.result["expires_at"] = (
                    datetime.fromtimestamp(
                        entry.expires, timezone.utc
                    ).isoformat().replace("+00:00", "Z")
                )

        entry.task = asyncio.create_task(run())

        return entry

    def get(self, caller, request_id):
        self.cleanup()

        entry = self.entries.get((caller, request_id))

        if entry is None:
            return 404, None

        if entry.expires is not None:
            if self.clock() >= entry.expires:
                return 410, None

        return 200, entry.result
