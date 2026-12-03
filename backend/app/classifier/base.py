from dataclasses import dataclass
from typing import Literal

Phase = Literal["recon", "testing", "reporting", "uncategorized"]


@dataclass(frozen=True)
class Classification:
    phase: Phase
    rule: str | None = None
    confidence: float = 0.0
    tool_name: str | None = None
