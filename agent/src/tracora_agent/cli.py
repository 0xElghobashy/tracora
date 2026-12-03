from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .config import AgentConfig
from .daemon import default_socket_path


def _server_url() -> str:
    endpoint = os.environ.get("TRACORA_SERVER_URL", f"http://127.0.0.1:{os.environ.get('TRACORA_PORT', '8765')}").rstrip("/")
    parsed = urlparse(endpoint)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("Tracora is local-only; TRACORA_SERVER_URL must use a loopback address")
    return endpoint


def _health() -> bool:
    try:
        with urllib.request.urlopen(_server_url() + "/health", timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError, RuntimeError):
        return False


def _token_path() -> Path:
    return AgentConfig.from_environment().token_file.parent / "dashboard.token"


def serve() -> None:
    from backend.app.server import main as serve_main
    serve_main()


def _send_control(message: dict, timeout: float = 2.0) -> dict:
    path = default_socket_path()
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(str(path))
        with client.makefile("rwb") as stream:
            stream.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
            stream.flush()
            response = stream.readline()
        if not response:
            raise RuntimeError("Tracora daemon closed the local control connection")
        return json.loads(response)
    except OSError as exc:
        raise RuntimeError("Tracora agent is not connected; run `tracora connect` first") from exc
    finally:
        client.close()


def connect() -> None:
    if not _health():
        raise SystemExit("Tracora serve is not running. Start it first with `tracora serve`.")
    config = AgentConfig.from_environment()
    if not config.token_file.is_file():
        raise SystemExit(f"Agent token missing at {config.token_file}; start `tracora serve` first.")
    path = default_socket_path()
    try:
        if _send_control({"type": "daemon.status"}).get("type") == "daemon.ready":
            print("Tracora agent is already connected.")
            return
    except RuntimeError:
        pass
    log_path = path.parent / "agent.log"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with log_path.open("ab", buffering=0) as log:
        subprocess.Popen([sys.executable, "-m", "tracora_agent.daemon", "--foreground", "--socket", str(path)],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                         close_fds=True, env=os.environ.copy())
    for _ in range(50):
        if path.exists():
            try:
                check = _send_control({"type": "daemon.status"})
                if check.get("type") == "daemon.ready":
                    print(f"Tracora agent connected ({path}).")
                    return
            except RuntimeError:
                pass
        time.sleep(0.1)
    message = "Tracora agent failed to start."
    try:
        message += f" See {log_path}."
    except OSError:
        pass
    raise SystemExit(message)


def disconnect() -> None:
    try:
        response = _send_control({"type": "daemon.stop"}, timeout=5)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    if response.get("type") != "daemon.stopping":
        raise SystemExit(response.get("detail", "Tracora agent did not stop cleanly"))
    for _ in range(50):
        if not default_socket_path().exists():
            print("Tracora agent stopped; queued events were flushed where the backend acknowledged them.")
            return
        time.sleep(0.1)
    print("Stop requested; any unacknowledged events remain in the local spool.")


def attach() -> None:
    path = default_socket_path()
    if not path.exists():
        raise SystemExit("Tracora agent is not connected. Run `tracora connect` first.")
    shell = os.environ.get("TRACORA_SHELL", os.environ.get("SHELL", "/bin/bash"))
    os.execv(sys.executable, [sys.executable, "-m", "tracora_agent.pty_proxy", "--socket", str(path), "--shell", shell])


def note(text: str) -> None:
    if not text.strip():
        raise SystemExit('Usage: tracora note "note text"')
    try:
        response = _send_control({"type": "note", "session_id": os.environ.get("TRACORA_SESSION_ID", ""),
                                  "text": text, "cwd": os.getcwd()})
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    if response.get("type") != "note.saved":
        raise SystemExit(response.get("detail", "Could not save note; run this from a monitored Tracora terminal."))
    print("Note recorded.")


def status() -> None:
    connected = False
    try:
        connected = _send_control({"type": "daemon.status"}).get("type") == "daemon.ready"
    except RuntimeError:
        pass
    print(f"Backend: {'running' if _health() else 'stopped'}")
    print(f"Agent: {'connected' if connected else 'disconnected'}")
    if connected:
        print(f"Socket: {default_socket_path()}")


def tracora_main() -> None:
    parser = argparse.ArgumentParser(prog="tracora", description="Tracora local penetration testing workspace")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the local backend")
    sub.add_parser("connect", help="start the background local agent")
    sub.add_parser("disconnect", help="stop the agent and flush acknowledged events")
    sub.add_parser("attach", help="replace this shell with a monitored PTY shell")
    note_parser = sub.add_parser("note", help="record an explicit reporting note")
    note_parser.add_argument("text", nargs="+")
    sub.add_parser("status", help="show backend and agent status")
    args = parser.parse_args()
    actions = {"serve": serve, "connect": connect, "disconnect": disconnect,
               "attach": attach, "status": status}
    if args.command == "note":
        note(" ".join(args.text))
    else:
        actions[args.command]()


def main() -> None:
    from .daemon import main as daemon_main
    daemon_main()
