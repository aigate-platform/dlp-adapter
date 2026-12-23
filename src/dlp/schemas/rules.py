from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, strict=True)
    source: str = Field(min_length=1, strict=True)
    enabled: bool = Field(strict=True)
    definition: dict[str, Any]


class RuleList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Rule]


class RuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    definition: dict[str, Any]


class RuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = Field(default=None, strict=True)
    definition: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_update(self):
        for name in self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError("Null values are not allowed")
        return self


class Ack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool = Field(strict=True)


class Error(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
