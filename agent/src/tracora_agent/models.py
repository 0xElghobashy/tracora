from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def envelope(message_type: str, payload: dict[str, Any], message_id: str | None = None) -> dict[str, Any]:
    """Build the shared protocol envelope without coupling the agent to FastAPI."""
    return {
        "v": 1,
        "type": message_type,
        "id": message_id or str(uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }


def chunk_payload(data: bytes, *, session_id: str, command_seq: int, seq: int) -> dict[str, Any]:
    if len(data) > 64 * 1024:
        raise ValueError("output chunk exceeds 64 KiB")
    return {
        "session_id": session_id,
        "command_seq": command_seq,
        "seq": seq,
        "data_base64": __import__("base64").b64encode(data).decode("ascii"),
    }
