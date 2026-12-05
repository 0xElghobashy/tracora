from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config import AgentConfig
from .models import envelope
from .spool import Spool


class WebSocketClient:
    """Durable outbound queue with reconnect/backoff and ack-gated spool removal."""

    def __init__(self, config: AgentConfig, spool_path: str | Path | None = None):
        self.config = config
        data_dir = Path(os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser()
        self.spool_path = Path(spool_path or data_dir / "agent-spool.jsonl").expanduser()
        self.spool_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.spool = Spool(self.spool_path)
        self._socket: Any = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._drain_lock = asyncio.Lock()

    def _read_spool(self) -> list[dict[str, Any]]:
        return self.spool.read()

    def _write_spool(self, records: list[dict[str, Any]]) -> None:
        self.spool.write(records)

    async def enqueue(self, message_type: str, payload: dict[str, Any], message_id: str | None = None) -> dict[str, Any]:
        async with self._lock:
            if message_type in {"session.open", "session.close", "command.start", "command.interactive", "output.chunk", "command.end"}:
                payload = {**payload, "source": "live"}
            message = envelope(message_type, payload, message_id or str(uuid4()))
            self.spool.append(message)
            self._wake.set()
            return message

    def _mark_spooled_records(self) -> int:
        return self.spool.mark_recovered()

    async def connect(self) -> None:
        try:
            import websockets
        except ImportError as exc:
            raise RuntimeError("install websockets with the Tracora package dependencies") from exc
        # Records already present before this connection attempt were captured
        # while offline. Mark only that snapshot; events enqueued during the
        # handshake are live and must retain their source.
        async with self._lock:
            self._mark_spooled_records()
        endpoint = self.config.endpoint + ("&" if "?" in self.config.endpoint else "?") + "token=" + self.config.token()
        self._socket = await websockets.connect(endpoint, max_size=128 * 1024, ping_interval=20)
        hello = envelope("hello", {"agent": "tracora-agent", "protocol": 1})
        await self._socket.send(json.dumps(hello))
        hello_seen = False
        config_seen = False
        hello_acked = False
        while not (hello_seen and config_seen and hello_acked):
            response = json.loads(await self._socket.recv())
            if response.get("type") == "hello.ack":
                hello_seen = True
            elif response.get("type") == "config.update":
                config_seen = True
            elif response.get("type") == "ack" and response.get("id") == hello.get("id"):
                hello_acked = True

    async def _send_record(self, message: dict[str, Any]) -> bool:
        assert self._socket is not None
        await self._socket.send(json.dumps(message, separators=(",", ":")))
        while True:
            response = json.loads(await self._socket.recv())
            if response.get("type") == "error":
                return False
            if response.get("type") == "ack" and response.get("id") == message.get("id"):
                return True
            # Heartbeats may receive a config update before their durable ack.
            if response.get("type") in {"config.update", "activity.updated", "session.updated"}:
                continue

    async def drain_once(self) -> int:
        """Send queued records until the socket closes or a record lacks an ack."""
        async with self._drain_lock:
            return await self._drain_once_locked()

    async def _drain_once_locked(self) -> int:
        if self._socket is None:
            await self.connect()
        sent = 0
        while True:
            async with self._lock:
                records = self._read_spool()
                if not records:
                    self._wake.clear()
                    return sent
                message = records[0]
            if not await self._send_record(message):
                raise ConnectionError(f"backend did not acknowledge queued {message.get('type')} event")
            async with self._lock:
                self.spool.acknowledge(message["id"])
            sent += 1

    async def run(self, stop: asyncio.Event | None = None) -> None:
        stop = stop or asyncio.Event()
        delay = 1.0
        while not stop.is_set():
            try:
                await self.drain_once()
                delay = 1.0
                if self._wake.is_set():
                    continue
                wake_task = asyncio.create_task(self._wake.wait())
                stop_task = asyncio.create_task(stop.wait())
                done, pending = await asyncio.wait({wake_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
            except asyncio.CancelledError:
                raise
            except Exception:
                await self.close()
                try:
                    await asyncio.wait_for(stop.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
                delay = min(delay * 2, 60)

    async def flush(self, timeout: float = 3.0) -> bool:
        """Best-effort drain; records remain on disk until their individual ack."""
        self._wake.set()
        try:
            await asyncio.wait_for(self.drain_once(), timeout=timeout)
        except Exception:
            return not self._read_spool()
        return not self._read_spool()

    async def send(self, message_type: str, payload: dict[str, Any], message_id: str | None = None) -> None:
        await self.enqueue(message_type, payload, message_id)

    async def receive(self) -> dict[str, Any]:
        if self._socket is None:
            raise RuntimeError("WebSocket is not connected")
        return json.loads(await self._socket.recv())

    async def close(self) -> None:
        if self._socket is not None:
            await self._socket.close()
            self._socket = None
