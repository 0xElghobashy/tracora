from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path


class TokenStore:
    """Creates and reads independent local WebSocket credentials."""

    def __init__(self, data_dir: str | Path | None = None):
        base = Path(data_dir or os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser()
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = base.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(f"Tracora data path is not a directory: {base}")
        if info.st_mode & 0o077:
            raise PermissionError(f"Tracora data directory must be private (mode 0700): {base}")
        self.agent_token = self._load_or_create(base / "agent.token")
        self.dashboard_token = self._load_or_create(base / "dashboard.token")
        if secrets.compare_digest(self.agent_token, self.dashboard_token):
            raise RuntimeError("agent and dashboard credentials must differ")

    @staticmethod
    def _load_or_create(path: Path) -> str:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if path.is_symlink() or not path.is_file():
                raise RuntimeError(f"unsafe token file: {path}")
            os.chmod(path, 0o600)
            token = path.read_text(encoding="ascii").strip()
            if not token:
                raise RuntimeError(f"empty token file: {path}")
            return token
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            token = secrets.token_urlsafe(32)
            stream.write(token + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return token
