from __future__ import annotations

import asyncio
import json
from typing import Any


class JsonLineIPC:
    """Small newline-delimited JSON transport used by the daemon boundary."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer

    async def receive(self) -> dict[str, Any]:
        line = await self.reader.readline()
        if not line:
            raise EOFError
        message = json.loads(line)
        if not isinstance(message, dict):
            raise ValueError("IPC message must be an object")
        return message

    async def send(self, message: dict[str, Any]) -> None:
        self.writer.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        await self.writer.drain()
