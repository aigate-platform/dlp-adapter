from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator


class Fragment(BaseModel):
    id: str = Field(min_length=1, strict=True)
    text: str = Field(strict=True)


class CheckRequest(BaseModel):
    request_id: str = Field(min_length=1, strict=True)
    fragments: list[Fragment] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_ids(self):
        ids = [fragment.id for fragment in self.fragments]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate fragment IDs")
        return self


class Incident(BaseModel):
    detected: bool = Field(strict=True)
    entity_counts: dict[str, Annotated[int, Field(ge=0, strict=True)]]


class CheckResult(BaseModel):
    request_id: str
    status: Literal["done"]
    verdict: Literal["allow", "mask", "block"]
    fragments: list[Fragment]
    incident: Incident

    @model_validator(mode="after")
    def validate_block(self):
        if self.verdict == "block" and self.fragments:
            raise ValueError("Blocked result must be empty")
        return self


class PendingResult(BaseModel):
    request_id: str
    status: Literal["pending"]


class ErrorDetail(BaseModel):
    code: str
    message: str


class FailedResult(BaseModel):
    request_id: str
    status: Literal["failed"]
    error: ErrorDetail
