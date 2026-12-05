from __future__ import annotations

import re
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

import yaml

from .base import Classification


class Classifier:
    def __init__(self, rules_path: str | Path | None = None):
        self.rules_path = Path(rules_path or Path(__file__).parent / "rules" / "default.yaml")
        self._lock = threading.RLock()
        self.rules = self._read_rules()
        self._compiled_rules = self._compile_rules(self.rules)

    def _read_rules(self) -> list[dict[str, Any]]:
        parsed = yaml.safe_load(self.rules_path.read_text(encoding="utf-8")) or {}
        if not isinstance(parsed, dict) or not isinstance(parsed.get("rules", []), list):
            raise ValueError("classifier rules must contain a rules list")
        rules = [self._validate_rule(rule) for rule in parsed.get("rules", [])]
        names = [rule["name"] for rule in rules]
        if len(names) != len(set(names)):
            raise ValueError("classifier rule names must be unique")
        return rules

    @staticmethod
    def validate_pattern(pattern: str) -> None:
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"invalid regex pattern: {exc}") from exc

    @staticmethod
    def _validate_rule(rule: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(rule, dict):
            raise ValueError("each classifier rule must be a mapping")
        name = rule.get("name")
        phase = rule.get("phase")
        pattern = rule.get("pattern")
        tool = rule.get("tool")
        confidence = rule.get("confidence", 0.9)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("rule name must not be empty")
        if phase not in {"recon", "testing", "reporting"}:
            raise ValueError(f"invalid classifier phase in rule {name}")
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"rule {name} must have a non-empty pattern")
        Classifier.validate_pattern(pattern)
        if tool is not None and (not isinstance(tool, str) or not tool.strip()):
            raise ValueError(f"rule {name} tool must be a non-empty string or null")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise ValueError(f"rule {name} confidence must be between 0 and 1")
        return {"name": name.strip(), "phase": phase, "pattern": pattern,
                "tool": tool, "confidence": float(confidence)}

    def list_rules(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(rule) for rule in self.rules]

    @staticmethod
    def _compile_rules(rules: list[dict[str, Any]]) -> tuple[tuple[dict[str, Any], re.Pattern[str]], ...]:
        return tuple((rule, re.compile(rule["pattern"], re.IGNORECASE)) for rule in rules)

    def _install_rules(self, rules: list[dict[str, Any]]) -> None:
        self.rules = rules
        self._compiled_rules = self._compile_rules(rules)

    def _save_rules(self, rules: list[dict[str, Any]]) -> None:
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        contents = yaml.safe_dump({"rules": rules}, sort_keys=False, allow_unicode=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{self.rules_path.name}.", suffix=".tmp", dir=self.rules_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.rules_path)
        except BaseException:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise

    def add_rule(self, rule: dict[str, Any], position: int | None = None) -> dict[str, Any]:
        validated = self._validate_rule(rule)
        with self._lock:
            if any(existing["name"] == validated["name"] for existing in self.rules):
                raise ValueError(f"classifier rule already exists: {validated['name']}")
            rules = list(self.rules)
            index = len(rules) if position is None else max(0, min(position, len(rules)))
            rules.insert(index, validated)
            self._save_rules(rules)
            self._install_rules(rules)
            return dict(validated)

    def update_rule(self, name: str, updates: dict[str, Any], position: int | None = None) -> dict[str, Any]:
        with self._lock:
            current_index = next((i for i, item in enumerate(self.rules) if item["name"] == name), None)
            if current_index is None:
                raise KeyError(name)
            updated = self._validate_rule({**self.rules[current_index], **updates})
            if any(i != current_index and item["name"] == updated["name"] for i, item in enumerate(self.rules)):
                raise ValueError(f"classifier rule already exists: {updated['name']}")
            rules = list(self.rules)
            rules.pop(current_index)
            index = current_index if position is None else max(0, min(position, len(rules)))
            rules.insert(index, updated)
            self._save_rules(rules)
            self._install_rules(rules)
            return dict(updated)

    def delete_rule(self, name: str) -> bool:
        with self._lock:
            index = next((i for i, item in enumerate(self.rules) if item["name"] == name), None)
            if index is None:
                return False
            rules = list(self.rules)
            del rules[index]
            self._save_rules(rules)
            self._install_rules(rules)
            return True

    def classify(self, command: str, argv: list[str] | None = None) -> Classification:
        text = " ".join([command, *(argv or [])])
        with self._lock:
            rules = self._compiled_rules
        for rule, pattern in rules:
            if pattern.search(text):
                return Classification(rule["phase"], rule["name"], float(rule.get("confidence", 0.9)), rule.get("tool"))
        return Classification("uncategorized")
