from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Phase = Literal["recon", "testing", "reporting", "uncategorized"]
ActivityStatus = Literal["running", "success", "failed", "interrupted"]
IngestionSource = Literal["live", "spool", "bash_history", "zsh_history"]
RecoveryMode = Literal["recover_all", "new_only_keep_db", "new_only_clear_db"]
HistoryImportSource = Literal["spool", "bash", "zsh"]
HistoryImportScope = Literal["count", "last_n", "all"]

DEFAULT_RECOVERY_SETTINGS = {
    "recovery_mode": "recover_all",
    "history_import_sources": ["spool", "bash", "zsh"],
    "history_import_scope": "count",
    "history_import_limit": 50,
}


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


class ManualActivityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, max_length=4096, strict=True)
    phase: Phase
    cwd: str = Field(default="dashboard", max_length=4096, strict=True)
    output: str | None = Field(default=None, strict=True)
    session_id: str | None = Field(default=None, min_length=1, max_length=128, strict=True)

    @field_validator("command")
    @classmethod
    def command_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("command must not be blank")
        return value

    @field_validator("output")
    @classmethod
    def output_must_fit_chunk_limit(cls, value: str | None) -> str | None:
        if value is not None and len(value.encode("utf-8")) > 64 * 1024:
            raise ValueError("output must be at most 64 KiB when encoded as UTF-8")
        return value


class ClassifierRuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128, strict=True)
    phase: Literal["recon", "testing", "reporting"]
    pattern: str = Field(min_length=1, max_length=2048, strict=True)
    tool: str | None = Field(default=None, max_length=128, strict=True)
    confidence: float = Field(default=0.9, ge=0, le=1)
    position: int | None = Field(default=None, ge=0)
    reclassify_existing: bool = False


class ClassifierPatternValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: str = Field(min_length=1, max_length=2048, strict=True)


class ClassifierRuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128, strict=True)
    phase: Literal["recon", "testing", "reporting"] | None = None
    pattern: str | None = Field(default=None, min_length=1, max_length=2048, strict=True)
    tool: str | None = Field(default=None, max_length=128, strict=True)
    confidence: float | None = Field(default=None, ge=0, le=1)
    position: int | None = Field(default=None, ge=0)
    reclassify_existing: bool = False


class RecoverySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_mode: RecoveryMode = "recover_all"
    history_import_sources: list[HistoryImportSource] = Field(default_factory=lambda: ["spool", "bash", "zsh"], strict=True)
    history_import_scope: HistoryImportScope = "count"
    history_import_limit: int = Field(default=50, gt=0, strict=True)

    @field_validator("history_import_sources")
    @classmethod
    def sources_must_be_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("history import sources must not contain duplicates")
        return value


class RecoverySettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_mode: RecoveryMode | None = None
    history_import_sources: list[HistoryImportSource] | None = Field(default=None, strict=True)
    history_import_scope: HistoryImportScope | None = None
    history_import_limit: int | None = Field(default=None, gt=0, strict=True)

    @field_validator("history_import_sources")
    @classmethod
    def sources_must_be_unique(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("history import sources must not contain duplicates")
        return value


class SettingUpdate(BaseModel):
    value: str
