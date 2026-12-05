"""Small file-locked reader for the agent's durable JSONL queue."""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class Spool:
    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if self.path.is_symlink():
                raise ValueError("agent spool must not be a symbolic link")
            if self.path.exists() and not self.path.is_file():
                raise ValueError("agent spool must be a regular file")
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and {"v", "type", "id", "ts", "payload"} <= record.keys():
                records.append(record)
        return records

    def read(self) -> list[dict[str, Any]]:
        with self.locked():
            return self._read()

    def discard(self) -> int:
        with self.locked():
            count = len(self._read())
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            return count

    def remove_ids(self, message_ids: set[str]) -> int:
        with self.locked():
            if not self.path.exists():
                return 0
            valid_records = []
            removed = 0
            corrupted = False
            required = {"v", "type", "id", "ts", "payload"}
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    corrupted = True
                    continue
                if not isinstance(record, dict) or not required <= record.keys():
                    corrupted = True
                    continue
                if record.get("id") in message_ids:
                    removed += 1
                else:
                    valid_records.append(record)
            if not removed and not corrupted:
                return 0
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                for record in valid_records:
                    stream.write(json.dumps(record, separators=(",", ":")) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            return removed
