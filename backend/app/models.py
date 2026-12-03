from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Phase = Literal["recon", "testing", "reporting", "uncategorized"]
ActivityStatus = Literal["running", "success", "failed", "interrupted"]


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: Literal[1]
    type: str = Field(min_length=1, max_length=64)
    id: str = Field(min_length=1, max_length=128)
    ts: datetime
    payload: dict[str, Any]

    @model_validator(mode="after")
    def validate_chunk_size(self) -> "Envelope":
        if self.type == "output.chunk":
            data = self.payload.get("data", "")
            encoded = self.payload.get("data_base64")
            if not isinstance(data, (str, bytes)):
                raise ValueError("output chunk data must be a string")
            size = len(data.encode("utf-8")) if isinstance(data, str) else len(data)
            if size > 64 * 1024:
                raise ValueError("output chunk exceeds 64 KiB")
            if encoded is not None and (not isinstance(encoded, str) or len(encoded) > 4 * ((64 * 1024 + 2) // 3)):
                raise ValueError("base64 output chunk exceeds 64 KiB")
        return self

    @field_validator("ts")
    @classmethod
    def timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        return value


class PhaseReassignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: int
    phase: Phase


class SettingUpdate(BaseModel):
    value: str
