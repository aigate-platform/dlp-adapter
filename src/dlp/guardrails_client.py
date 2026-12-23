from collections import Counter

import httpx

from dlp.schemas.interop import CheckResult


class GuardrailsUnavailable(Exception):
    pass


class GuardrailsClient:

    def __init__(self, base_url, timeout=15):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def scan(self, caller, payload):
        texts = [f.text for f in payload.fragments]

        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                follow_redirects=False,
            ) as client:

                settings = await client.get("/v1/settings")
                settings.raise_for_status()

                config = settings.json()

                if config.get("enabled") is not True:
                    raise GuardrailsUnavailable()

                if config.get("mode") != "enforce":
                    raise GuardrailsUnavailable()

                response = await client.post(
                    "/v1/scan",
                    json={"texts": texts},
                )

                response.raise_for_status()
                data = response.json()

            masked = data["masked_texts"]
            placeholders = data["placeholders"]
            triggered = data["triggered_rule_ids"]

            if not isinstance(masked, list):
                raise GuardrailsUnavailable()

            if len(masked) != len(texts):
                raise GuardrailsUnavailable()

            if not all(isinstance(t, str) for t in masked):
                raise GuardrailsUnavailable()

            if not isinstance(placeholders, list):
                raise GuardrailsUnavailable()

            if not isinstance(triggered, list):
                raise GuardrailsUnavailable()

            if not all(isinstance(r, str) for r in triggered):
                raise GuardrailsUnavailable()

            counts = Counter()
            seen = set()

            for item in placeholders:
                marker = item["placeholder"]
                original = item["original"]
                rule_id = item["rule_id"]

                if not all(
                    isinstance(v, str) and v
                    for v in (marker, original, rule_id)
                ):
                    raise GuardrailsUnavailable()

                if marker in seen:
                    raise GuardrailsUnavailable()

                if any(marker in text for text in texts):
                    raise GuardrailsUnavailable()

                seen.add(marker)

                occurrences = sum(
                    text.count(marker) for text in masked
                )

                if occurrences == 0:
                    raise GuardrailsUnavailable()

                if any(original in text for text in masked):
                    raise GuardrailsUnavailable()

                counts[rule_id] += occurrences

            if set(triggered) != set(counts):
                raise GuardrailsUnavailable()

            if bool(counts) != (masked != texts):
                raise GuardrailsUnavailable()

            return CheckResult.model_validate({
                "request_id": payload.request_id,
                "status": "done",
                "verdict": "mask" if counts else "allow",
                "fragments": [
                    {"id": fragment.id, "text": text}
                    for fragment, text
                    in zip(payload.fragments, masked)
                ],
                "incident": {
                    "detected": bool(counts),
                    "entity_counts": dict(counts),
                },
            }).model_dump()

        except Exception:
            raise GuardrailsUnavailable(
                "Guardrails scan failed"
            ) from None
