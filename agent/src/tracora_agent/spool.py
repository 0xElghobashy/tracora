"""The agent and local backend share this durable, process-locked queue."""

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
        records = []
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and {"v", "type", "id", "ts", "payload"} <= record.keys():
                records.append(record)
        return records

    def _write(self, records: list[dict[str, Any]]) -> None:
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            for record in records:
                stream.write(json.dumps(record, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def read(self) -> list[dict[str, Any]]:
        with self.locked():
            return self._read()

    def write(self, records: list[dict[str, Any]]) -> None:
        with self.locked():
            self._write(records)

    def append(self, record: dict[str, Any]) -> None:
        with self.locked():
            records = self._read()
            records.append(record)
            self._write(records)

    def acknowledge(self, message_id: str) -> None:
        with self.locked():
            records = self._read()
            remaining = [record for record in records if record["id"] != message_id]
            if len(remaining) != len(records):
                self._write(remaining)

    def mark_recovered(self) -> int:
        with self.locked():
            records = self._read()
            changed = 0
            for record in records:
                payload = record.get("payload")
                if isinstance(payload, dict) and payload.get("source") != "spool":
                    payload["source"] = "spool"
                    changed += 1
            if changed:
                self._write(records)
            return changed

    def discard(self) -> int:
        with self.locked():
            count = len(self._read())
            self._write([])
            return count
