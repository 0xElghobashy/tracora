import json
import os

from backend.app.auth import TokenStore
from backend.app.classifier.engine import Classifier
from backend.app.redaction import redact_text


def test_tokens_are_distinct_and_private(tmp_path):
    tokens = TokenStore(tmp_path)
    assert tokens.agent_token != tokens.dashboard_token
    assert (tmp_path / "agent.token").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "dashboard.token").stat().st_mode & 0o777 == 0o600


def test_classifier_rules():
    classifier = Classifier()
    assert classifier.classify("nmap", ["-sV"]).phase == "recon"
    assert classifier.classify("tracora", ["note", "report.md"]).phase == "reporting"
    assert classifier.classify("pandoc", ["notes.md", "-o", "report.pdf"]).phase == "reporting"
    assert classifier.classify("sqlmap", ["-u", "http://target"]).phase == "testing"
    assert classifier.classify("echo", ["hello"]).phase == "uncategorized"


def test_redaction():
    assert redact_text("password=supersecret email test@example.com") == "password=[REDACTED] email [REDACTED]"
    assert redact_text("key: value", [r"key:\s*\w+"]) == "[REDACTED]"
