import asyncio
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from dlp.main import DLPUnavailable
from dlp.schemas.interop import CheckRequest, CheckResult, Fragment, Incident


class GuardrailsScanError(DLPUnavailable):
    pass


class GuardrailsTimeoutError(GuardrailsScanError):
    pass


class GuardrailsIncompleteError(GuardrailsScanError):
    pass


class PlaceholderItem(BaseModel):
    placeholder: str
    value: str
    dataType: str


class GuardrailsScanResponse(BaseModel):
    maskedTexts: list[str]
    triggeredRuleIds: list[str] = []
    placeholders: list[PlaceholderItem] = []


class GuardrailsStubClient:
    """Stub client for Guardrails Scan API (M01) with call counter and failure simulation."""

    def __init__(self, fixture_path: str | Path | None = None):
        default_path = Path(__file__).resolve().parents[2] / "fixtures" / "guardrails-scan.json"
        self.fixture_path = Path(fixture_path) if fixture_path else default_path
        self.scan_call_count: int = 0
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if self.fixture_path.exists():
            return json.loads(self.fixture_path.read_text(encoding="utf-8-sig"))
        return {}

    async def scan(
        self,
        texts: list[str],
        data_types: list[str] | None = None,
    ) -> GuardrailsScanResponse:
        self.scan_call_count += 1
        joined = "\n".join(texts)

        if "__SIMULATE_TIMEOUT__" in joined:
            await asyncio.sleep(0.02)
            raise GuardrailsTimeoutError("Guardrails scan timed out")

        if "__SIMULATE_ERROR__" in joined:
            raise GuardrailsScanError("Guardrails engine unavailable")

        if "__SIMULATE_INCOMPLETE__" in joined:
            raise GuardrailsIncompleteError("Incomplete Guardrails scan response")

        cases = self._data.get("cases", {})
        if len(texts) == 1 and texts[0] in cases:
            return GuardrailsScanResponse(**cases[texts[0]])

        allowed_types = set(
            data_types or self._data.get("dataTypes", ["EMAIL", "PHONE", "PERSON", "PASSPORT", "CARD", "INN"])
        )
        email_re = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
        phone_re = re.compile(r"(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")

        seen: dict[tuple[str, str], str] = {}
        placeholders: list[PlaceholderItem] = []
        rules: set[str] = set()
        counters: dict[str, int] = {"EMAIL": 0, "PHONE": 0}

        def tag_for(dtype: str, val: str) -> str:
            key = (dtype, val)
            if key not in seen:
                counters[dtype] += 1
                tag = f"<{dtype}_{counters[dtype]}>"
                seen[key] = tag
                placeholders.append(PlaceholderItem(placeholder=tag, value=val, dataType=dtype))
            return seen[key]

        masked_texts: list[str] = []
        for t in texts:
            cur = t
            if "EMAIL" in allowed_types:
                def _sub_email(m: re.Match) -> str:
                    rules.add("builtin-email")
                    return tag_for("EMAIL", m.group(0))
                cur = email_re.sub(_sub_email, cur)
            if "PHONE" in allowed_types:
                def _sub_phone(m: re.Match) -> str:
                    rules.add("builtin-phone")
                    return tag_for("PHONE", m.group(0))
                cur = phone_re.sub(_sub_phone, cur)
            masked_texts.append(cur)

        return GuardrailsScanResponse(
            maskedTexts=masked_texts,
            triggeredRuleIds=sorted(rules),
            placeholders=placeholders,
        )


def build_stub_processor(stub: GuardrailsStubClient | None = None):
    """Creates an Interop processor backed by GuardrailsStubClient."""
    client = stub or GuardrailsStubClient()

    async def processor(caller: str, payload: CheckRequest) -> dict[str, Any]:
        texts = [f.text for f in payload.fragments]
        scan_res = await client.scan(texts)
        if len(scan_res.maskedTexts) != len(payload.fragments):
            raise GuardrailsIncompleteError("Fragment count mismatch")

        counts: dict[str, int] = {}
        for p in scan_res.placeholders:
            counts[p.dataType] = counts.get(p.dataType, 0) + 1

        out_fragments = [
            Fragment(id=frag.id, text=masked)
            for frag, masked in zip(payload.fragments, scan_res.maskedTexts)
        ]
        detected = len(scan_res.placeholders) > 0
        return CheckResult(
            request_id=payload.request_id,
            status="done",
            verdict="mask" if detected else "allow",
            fragments=out_fragments,
            incident=Incident(detected=detected, entity_counts=counts),
        ).model_dump()

    return processor

