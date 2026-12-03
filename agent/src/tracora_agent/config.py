from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AgentConfig:
    endpoint: str = "ws://127.0.0.1:8765/ws/agent"
    token_file: Path = Path("~/.local/share/tracora/agent.token").expanduser()
    heartbeat_seconds: int = 30

    @classmethod
    def from_environment(cls) -> "AgentConfig":
        data_dir = Path(os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser()
        token_file = Path(os.environ.get("TRACORA_AGENT_TOKEN_FILE", str(data_dir / "agent.token"))).expanduser()
        endpoint = os.environ.get("TRACORA_AGENT_ENDPOINT")
        if endpoint is None:
            endpoint = f"ws://127.0.0.1:{os.environ.get('TRACORA_PORT', '8765')}/ws/agent"
        return cls(
            endpoint=endpoint,
            token_file=token_file,
            heartbeat_seconds=max(5, int(os.environ.get("TRACORA_HEARTBEAT_SECONDS", "30"))),
        )

    def token(self) -> str:
        return self.token_file.read_text(encoding="ascii").strip()
