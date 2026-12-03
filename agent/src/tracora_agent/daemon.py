from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import socket
from pathlib import Path
from typing import Any

from .config import AgentConfig
from .ipc import JsonLineIPC
from .session_manager import SessionManager
from .ws_client import WebSocketClient


def default_socket_path() -> Path:
    default = _data_dir() / "agent.sock"
    return Path(os.environ.get("TRACORA_SOCKET", str(default))).expanduser()


def _data_dir() -> Path:
    return Path(os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser()


class AgentDaemon:
    def __init__(self, config: AgentConfig | None = None, socket_path: str | Path | None = None):
        self.config = config or AgentConfig.from_environment()
        self.socket_path = Path(socket_path or default_socket_path()).expanduser()
        self.client = WebSocketClient(self.config)
        self.server: asyncio.AbstractServer | None = None
        self.stop = asyncio.Event()
        self._proxy_tasks: set[asyncio.Task] = set()
        self._term_counter = 0
        self._sessions: dict[str, dict[str, Any]] = {}
        self._writers: set[asyncio.StreamWriter] = set()
        self._client_task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None

    async def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.socket_path.is_symlink():
            raise RuntimeError(f"refusing symlink for agent socket: {self.socket_path}")
        if self.socket_path.exists():
            if self.socket_path.is_socket():
                probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    probe.connect(str(self.socket_path))
                except OSError:
                    self.socket_path.unlink()
                else:
                    raise RuntimeError(f"Tracora agent daemon is already running ({self.socket_path})")
                finally:
                    probe.close()
            else:
                raise RuntimeError(f"refusing to replace non-socket path: {self.socket_path}")
        self.server = await asyncio.start_unix_server(self._handle_proxy, path=str(self.socket_path), limit=1024 * 1024)
        os.chmod(self.socket_path, 0o600)
        self._write_pid()
        self._client_task = asyncio.create_task(self.client.run(self.stop))
        self._heartbeat_task = asyncio.create_task(self._heartbeat())

    async def _heartbeat(self) -> None:
        while not self.stop.is_set():
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=self.config.heartbeat_seconds)
                break
            except asyncio.TimeoutError:
                await self.client.enqueue("heartbeat", {"sessions": list(self._sessions)})

    def _write_pid(self) -> None:
        pid_file = self.socket_path.with_suffix(".pid")
        fd = os.open(pid_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(str(os.getpid()))

    async def _handle_proxy(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        transport = JsonLineIPC(reader, writer)
        current_task = asyncio.current_task()
        if current_task:
            self._proxy_tasks.add(current_task)
        self._writers.add(writer)
        session_id = ""
        owns_session = False
        try:
            opening = await transport.receive()
            if opening.get("type") == "daemon.stop":
                await transport.send({"type": "daemon.stopping"})
                self.stop.set()
                return
            if opening.get("type") == "daemon.status":
                await transport.send({"type": "daemon.ready", "socket": str(self.socket_path),
                                       "sessions": len(self._sessions)})
                return
            if opening.get("type") == "note":
                session_id = str(opening.get("session_id", ""))
                session = self._sessions.get(session_id)
                if not session:
                    await transport.send({"type": "error", "detail": "note requires an active Tracora terminal"})
                    return
                manager = session["manager"]
                seq = manager.state.next_command_seq()
                text = str(opening.get("text", ""))
                await self.client.enqueue("command.start", {
                    "session_id": session_id, "seq": seq, "command": "tracora note",
                    "argv": [text], "cwd": str(opening.get("cwd", "")), "phase": "reporting",
                })
                await self.client.enqueue("command.end", {
                    "session_id": session_id, "seq": seq, "exit_code": 0, "duration_ms": 0,
                })
                await transport.send({"type": "note.saved"})
                return
            if opening.get("type") != "proxy.open":
                await transport.send({"type": "error", "detail": "first IPC event must be proxy.open"})
                return
            self._term_counter += 1
            shell = str(opening.get("shell", "shell"))
            tty = str(opening.get("tty", ""))
            tty_label = tty.removeprefix("/dev/") if tty else "no-tty"
            name = f"term-{self._term_counter} · {shell} · {tty_label}"
            session = SessionManager(shell=shell, tty=tty)
            session_id = session.state.session_id
            owns_session = True
            self._sessions[session_id] = {"name": name, "manager": session, "sequence_map": {}}
            await self.client.enqueue("session.open", session.open_payload(int(opening.get("pid", 0)) or None, name))
            await transport.send({"type": "proxy.ready", "session_id": session_id, "name": name})
            while not self.stop.is_set():
                try:
                    event = await transport.receive()
                except EOFError:
                    break
                await self._handle_event(session_id, event)
        except (ConnectionError, OSError, ValueError, json.JSONDecodeError):
            pass
        finally:
            if owns_session and session_id and session_id in self._sessions:
                await self.client.enqueue("session.close", {"session_id": session_id})
                self._sessions.pop(session_id, None)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            self._writers.discard(writer)
            if current_task:
                self._proxy_tasks.discard(current_task)

    async def _handle_event(self, session_id: str, event: dict[str, Any]) -> None:
        kind = event.get("type")
        session = self._sessions.get(session_id)
        manager = session["manager"] if session else None
        sequence_map = session["sequence_map"] if session else {}
        if kind == "command.start":
            client_seq = int(event["seq"])
            if client_seq not in sequence_map:
                sequence_map[client_seq] = manager.state.next_command_seq() if manager else client_seq
            payload = {**event, "session_id": session_id, "seq": sequence_map[client_seq]}
            await self.client.enqueue("command.start", payload)
        elif kind == "command.interactive":
            await self.client.enqueue("command.interactive", {
                "session_id": session_id, "command_seq": sequence_map.get(int(event["seq"]), int(event["seq"])),
            })
        elif kind == "command.end":
            client_seq = int(event["seq"])
            await self.client.enqueue("command.end", {
                "session_id": session_id, "seq": sequence_map.get(client_seq, client_seq),
                "exit_code": event.get("exit_code"), "duration_ms": event.get("duration_ms"),
                "status": event.get("status"),
            })
        elif kind == "output.chunk":
            client_seq = int(event.get("command_seq", 0))
            payload = {**event, "session_id": session_id,
                       "command_seq": sequence_map.get(client_seq, client_seq)}
            await self.client.enqueue("output.chunk", payload)

    async def serve(self) -> None:
        await self.start()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.stop.set)
            except NotImplementedError:
                pass
        assert self.server
        async with self.server:
            await self.stop.wait()
        self.server.close()
        await self.server.wait_closed()
        for writer in tuple(self._writers):
            if not writer.is_closing():
                writer.write(b'{"type":"daemon.disconnect"}\n')
                try:
                    await writer.drain()
                except (ConnectionError, OSError):
                    pass
        await asyncio.sleep(0.05)
        for writer in tuple(self._writers):
            writer.close()
        for writer in tuple(self._writers):
            try:
                await writer.wait_closed()
            except OSError:
                pass
        if self._proxy_tasks:
            await asyncio.gather(*tuple(self._proxy_tasks), return_exceptions=True)
        # Proxy handlers persist session.close and any interrupted command end before flush.
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            await asyncio.gather(self._heartbeat_task, return_exceptions=True)
        await self.client.flush(timeout=5.0)
        if self._client_task:
            if not self._client_task.done():
                self._client_task.cancel()
            await asyncio.gather(self._client_task, return_exceptions=True)
        await self.client.close()
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        try:
            self.socket_path.with_suffix(".pid").unlink()
        except FileNotFoundError:
            pass


def _daemonize() -> None:
    """Detach using a traditional double fork; all handles are closed in child."""
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)
    os.chdir("/")
    os.umask(0o077)
    fd = os.open(os.devnull, os.O_RDWR)
    for target in (0, 1, 2):
        os.dup2(fd, target)
    if fd > 2:
        os.close(fd)


async def run(config: AgentConfig | None = None, socket_path: str | Path | None = None) -> None:
    daemon = AgentDaemon(config, socket_path)
    await daemon.serve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Tracora local agent daemon")
    parser.add_argument("--socket", default=str(default_socket_path()))
    parser.add_argument("--foreground", action="store_true")
    args = parser.parse_args()
    if not args.foreground:
        _daemonize()
    try:
        asyncio.run(run(socket_path=args.socket))
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
