from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .base import Classification


class Classifier:
    def __init__(self, rules_path: str | Path | None = None):
        self.rules_path = Path(rules_path or Path(__file__).parent / "rules" / "default.yaml")
        self.rules = self._read_rules()

    def _read_rules(self) -> list[dict[str, Any]]:
        parsed = yaml.safe_load(self.rules_path.read_text(encoding="utf-8")) or {}
        if not isinstance(parsed, dict) or not isinstance(parsed.get("rules", []), list):
            raise ValueError("classifier rules must contain a rules list")
        for rule in parsed.get("rules", []):
            if rule.get("phase") not in {"recon", "testing", "reporting"}:
                raise ValueError(f"invalid classifier phase in rule {rule.get('name')}")
            re.compile(rule["pattern"], re.IGNORECASE)
        return parsed.get("rules", [])

    def classify(self, command: str, argv: list[str] | None = None) -> Classification:
        text = " ".join([command, *(argv or [])])
        for rule in self.rules:
            if re.search(rule["pattern"], text, flags=re.IGNORECASE):
                return Classification(rule["phase"], rule["name"], float(rule.get("confidence", 0.9)), rule.get("tool"))
        return Classification("uncategorized")
