from __future__ import annotations

import socket
import uuid
from dataclasses import dataclass, field


@dataclass
class SessionState:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    command_seq: int = 0
    output_seq: int = 0

    def next_command_seq(self) -> int:
        self.command_seq += 1
        self.output_seq = 0
        return self.command_seq

    def next_output_seq(self) -> int:
        self.output_seq += 1
        return self.output_seq


class SessionManager:
    def __init__(self, shell: str = "", tty: str = ""):
        self.state = SessionState()
        self.shell = shell
        self.tty = tty

    def open_payload(self, pid: int | None = None, name: str = "") -> dict:
        return {
            "session_id": self.state.session_id,
            "name": name,
            "shell": self.shell,
            "tty": self.tty,
            "pid": pid,
            "hostname": socket.gethostname(),
        }

    def close_payload(self) -> dict:
        return {"session_id": self.state.session_id}
