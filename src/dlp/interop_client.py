import asyncio
import os
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from dlp.schemas.interop import CheckRequest, CheckResult


class CheckRejected(Exception):
    """The model must not be called."""


class InteropClient:
    def __init__(
        self,
        base_url,
        token,
        timeout=30,
        poll_interval=0.25,
        transport=None,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.transport = transport

    @classmethod
    def from_env(cls):
        return cls(
            base_url=os.environ["PARTNER_DLP_URL"],
            token=os.environ["PARTNER_DLP_TOKEN"],
            timeout=float(
                os.getenv("PARTNER_DLP_TIMEOUT", "30")
            ),
        )

    async def check(self, payload: CheckRequest):
        try:
            async with asyncio.timeout(self.timeout):
                async with httpx.AsyncClient(
                    base_url=self.base_url,
                    headers={
                        "Authorization": f"Bearer {self.token}"
                    },
                    timeout=self.timeout,
                    transport=self.transport,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        "/interop/v1/check",
                        json=payload.model_dump(),
                    )

                    if response.status_code not in (200, 202):
                        raise CheckRejected()

                    data = response.json()

                    if data.get("request_id") != payload.request_id:
                        raise CheckRejected()

                    if response.status_code == 202:
                        if data.get("status") != "pending":
                            raise CheckRejected()

                        path = (
                            "/interop/v1/check/"
                            + quote(payload.request_id, safe="")
                        )

                        while data.get("status") == "pending":
                            await asyncio.sleep(self.poll_interval)

                            response = await client.get(path)

                            if response.status_code != 200:
                                raise CheckRejected()

                            data = response.json()

                            if data.get("request_id") != payload.request_id:
                                raise CheckRejected()

                    if response.request.method == "GET" or "expires_at" in data:
                        expires_at = data.get("expires_at")

                        if not isinstance(expires_at, str):
                            raise CheckRejected()

                        expiry = datetime.fromisoformat(
                            expires_at.replace("Z", "+00:00")
                        )

                        if expiry.tzinfo is None:
                            raise CheckRejected()

                        if expiry <= datetime.now(timezone.utc):
                            raise CheckRejected()

                    result = CheckResult.model_validate(data)

                    if result.verdict == "block":
                        raise CheckRejected()

                    if [f.id for f in result.fragments] != [
                        f.id for f in payload.fragments
                    ]:
                        raise CheckRejected()

                    if result.verdict == "allow":
                        if result.fragments != payload.fragments:
                            raise CheckRejected()

                    return result

        except Exception:
            raise CheckRejected(
                "DLP check failed or blocked"
            ) from None

    async def forward(self, payload, model_callback):
        result = await self.check(payload)

        return await model_callback(
            result.fragments
        )
