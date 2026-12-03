from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import select
import signal
import socket
import struct
import sys
import termios
import time
import tty
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .segmenter import OSCMarkerParser

DEFAULT_SOCKET = Path(os.environ.get("TRACORA_SOCKET", str(
    Path(os.environ.get("TRACORA_DATA_DIR", "~/.local/share/tracora")).expanduser() / "agent.sock"))).expanduser()


@dataclass
class PTYProcess:
    pid: int
    fd: int
    process_group: int


def spawn(shell: str | None = None, cwd: str | None = None) -> PTYProcess:
    """Spawn an interactive shell with a controlling PTY and inherited environment."""
    executable = shell or os.environ.get("SHELL", "/bin/bash")
    pid, master = pty.fork()
    if pid == 0:
        if cwd:
            os.chdir(cwd)
        os.execvp(executable, [executable, "-i"])
        raise AssertionError("execvp returned")
    return PTYProcess(pid=pid, fd=master, process_group=pid)


def close(process: PTYProcess) -> None:
    try:
        os.close(process.fd)
    except OSError:
        pass


def _dimensions(fd: int) -> bytes:
    try:
        return fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8)
    except OSError:
        return struct.pack("HHHH", 24, 80, 0, 0)


def _set_dimensions(fd: int, value: bytes) -> None:
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, value)
    except OSError:
        pass


class Proxy:
    """Terminal-to-PTY relay. OSC controls are consumed before terminal output."""

    def __init__(self, socket_path: str | Path = DEFAULT_SOCKET, shell: str | None = None):
        self.socket_path = Path(socket_path).expanduser()
        self.shell = shell or os.environ.get("SHELL", "/bin/bash")
        self.process: PTYProcess | None = None
        self.ipc: socket.socket | None = None
        self.parser = OSCMarkerParser()
        self.session_id = os.environ.get("TRACORA_SESSION_ID")
        self.command_seq = 0
        self.chunk_seq = 0
        self.active_activity = False
        self.interactive = False
        self.command_started = 0.0
        self._pending_events: list[dict[str, Any]] = []
        self._closed_by_daemon = False
        self._old_winch = None
        self._old_termios = None
        self._stdin_fd = sys.stdin.fileno()
        self._stdout_fd = sys.stdout.fileno()

    def _send(self, event: dict[str, Any]) -> None:
        if self._closed_by_daemon:
            return
        if self.ipc is None:
            if len(self._pending_events) < 1000:
                self._pending_events.append(event)
            return
        try:
            raw = json.dumps(event, separators=(",", ":")).encode() + b"\n"
            self.ipc.sendall(raw)
        except (OSError, BrokenPipeError):
            if len(self._pending_events) < 1000:
                self._pending_events.append(event)
            self.ipc = None

    def _daemon_message(self) -> None:
        if self.ipc is None:
            return
        try:
            raw = self.ipc.recv(65536)
        except OSError:
            raw = b""
        if not raw:
            self._finish(130, interrupted=True)
            self.ipc = None
            self._closed_by_daemon = True
            self._pending_events.clear()
            return
        for line in raw.splitlines():
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("type") == "daemon.disconnect":
                self._finish(130, interrupted=True)
                self.ipc.close()
                self.ipc = None
                self._closed_by_daemon = True
                self._pending_events.clear()
                return

    def _connect(self) -> None:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.connect(str(self.socket_path))
        self.ipc = client
        self.ipc.sendall(json.dumps({"type": "proxy.open", "shell": Path(self.shell).name,
                                    "tty": os.ttyname(self._stdin_fd) if os.isatty(self._stdin_fd) else "",
                                    "pid": os.getpid(), "cwd": os.getcwd()}, separators=(",", ":")).encode() + b"\n")
        self.ipc.settimeout(5)
        response = bytearray()
        while b"\n" not in response:
            part = self.ipc.recv(4096)
            if not part:
                raise RuntimeError("Tracora daemon closed the session handshake")
            response.extend(part)
        ready = json.loads(bytes(response).split(b"\n", 1)[0])
        if ready.get("type") != "proxy.ready":
            raise RuntimeError(ready.get("detail", "Tracora session handshake failed"))
        self.session_id = ready["session_id"]
        os.environ["TRACORA_SESSION_ID"] = self.session_id
        self.ipc.settimeout(None)
        for event in self._pending_events:
            self.ipc.sendall(json.dumps(event, separators=(",", ":")).encode() + b"\n")
        self._pending_events.clear()

    def _marker(self, marker: dict[str, Any]) -> None:
        marker_type = marker.get("event")
        if marker_type == "start":
            if self.active_activity:
                self._finish(130)
            self.command_seq += 1
            self.chunk_seq = 0
            self.active_activity = True
            self.interactive = False
            self.command_started = time.monotonic()
            command = str(marker.get("command", ""))
            if command.strip().startswith("tracora note "):
                # The note CLI sends one explicit reporting activity over IPC.
                self.active_activity = False
                return
            self._send({
                "type": "command.start", "seq": self.command_seq,
                "command": command, "cwd": str(marker.get("cwd", "")),
                "interactive": False,
            })
        elif marker_type == "end" and self.active_activity:
            self._finish(int(marker.get("exit_code", 0)))

    def _finish(self, exit_code: int, interrupted: bool = False) -> None:
        if not self.active_activity:
            return
        self._send({"type": "command.end", "seq": self.command_seq,
                    "exit_code": exit_code, "duration_ms": int((time.monotonic() - self.command_started) * 1000),
                    "interactive": self.interactive,
                    "status": "interrupted" if interrupted else ("success" if exit_code == 0 else "failed")})
        self.active_activity = False

    def _forward_output(self, clean: bytes, alternate: bool = False) -> None:
        if not clean:
            return
        if alternate and self.active_activity and not self.interactive:
            self.interactive = True
            self._send({"type": "command.interactive", "seq": self.command_seq})
        if b"\x1b[?1049h" in clean and self.active_activity and not self.interactive:
            self.interactive = True
            self._send({"type": "command.interactive", "seq": self.command_seq})
        try:
            os.write(self._stdout_fd, clean)
        except OSError:
            pass
        if self.active_activity and not self.interactive:
            for offset in range(0, len(clean), 60 * 1024):
                self.chunk_seq += 1
                self._send({"type": "output.chunk", "command_seq": self.command_seq,
                            "seq": self.chunk_seq, "data_base64": __import__("base64").b64encode(
                                clean[offset:offset + 60 * 1024]).decode("ascii")})

    def _pty_read(self) -> None:
        assert self.process
        try:
            data = os.read(self.process.fd, 65536)
        except OSError:
            data = b""
        if not data:
            return
        clean, markers, alternate = self.parser.feed(data)
        offset = 0
        for marker in markers:
            marker_offset = max(offset, min(len(clean), int(marker.pop("_offset", len(clean)))))
            self._forward_output(clean[offset:marker_offset], alternate)
            self._marker(marker)
            offset = marker_offset
        self._forward_output(clean[offset:], alternate)

    def _resize(self, _signum=None, _frame=None) -> None:
        if self.process:
            _set_dimensions(self.process.fd, _dimensions(self._stdin_fd))
            try:
                os.killpg(self.process.process_group, signal.SIGWINCH)
            except ProcessLookupError:
                pass

    def run(self) -> int:
        try:
            self._connect()
        except OSError as exc:
            raise RuntimeError(f"Tracora agent is unavailable at {self.socket_path}; run `tracora connect` first") from exc
        self.process = spawn(self.shell)
        _set_dimensions(self.process.fd, _dimensions(self._stdin_fd))
        is_tty = os.isatty(self._stdin_fd)
        if is_tty:
            self._old_termios = termios.tcgetattr(self._stdin_fd)
            tty.setraw(self._stdin_fd)
        self._old_winch = signal.signal(signal.SIGWINCH, self._resize)
        self._resize()
        status = 0
        try:
            while True:
                try:
                    waited, child_status = os.waitpid(self.process.pid, os.WNOHANG)
                except ChildProcessError:
                    break
                if waited:
                    status = os.waitstatus_to_exitcode(child_status)
                    break
                readers = [self.process.fd]
                if is_tty:
                    readers.append(self._stdin_fd)
                if self.ipc is not None:
                    readers.append(self.ipc.fileno())
                ready, _, _ = select.select(readers, [], [], 0.1)
                for fd in ready:
                    if self.ipc is not None and fd == self.ipc.fileno():
                        self._daemon_message()
                    elif fd == self._stdin_fd:
                        try:
                            data = os.read(fd, 65536)
                        except OSError:
                            data = b""
                        if data:
                            os.write(self.process.fd, data)
                        else:
                            try:
                                os.write(self.process.fd, b"\x04")
                            except OSError:
                                pass
                    else:
                        self._pty_read()
            # Drain terminal bytes and any final command marker.
            while True:
                ready, _, _ = select.select([self.process.fd], [], [], 0.05)
                if not ready:
                    break
                self._pty_read()
            remaining, markers = self.parser.flush()
            for marker in markers:
                self._marker(marker)
            if remaining:
                os.write(self._stdout_fd, remaining)
            self._finish(status)
        finally:
            if self._old_termios is not None:
                termios.tcsetattr(self._stdin_fd, termios.TCSADRAIN, self._old_termios)
            if self._old_winch is not None:
                signal.signal(signal.SIGWINCH, self._old_winch)
            if self.ipc:
                self.ipc.close()
            if self.process:
                close(self.process)
        return status


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a monitored interactive shell")
    parser.add_argument("--socket", default=str(DEFAULT_SOCKET))
    parser.add_argument("--shell", default=None)
    args = parser.parse_args()
    proxy = Proxy(args.socket, args.shell)
    try:
        raise SystemExit(proxy.run())
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
