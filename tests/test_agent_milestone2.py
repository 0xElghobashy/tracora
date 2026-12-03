import asyncio
import json

import pytest

from tracora_agent.config import AgentConfig
from tracora_agent.daemon import AgentDaemon
from tracora_agent.segmenter import OSCMarkerParser, OutputSegmenter
from tracora_agent.ws_client import WebSocketClient


def test_private_osc_markers_are_stripped_across_reads():
    parser = OSCMarkerParser()
    first, markers, alt = parser.feed(b"before\x1b]777;TRACORA;{\"event\":\"start\",\"command\":\"id\",\"cwd\":\"/tmp\"}")
    assert first == b"before"
    assert markers == []
    assert not alt
    second, markers, alt = parser.feed(b"\x07output\x1b[?1049h")
    assert second == b"output\x1b[?1049h"
    assert markers[0]["command"] == "id"
    assert alt

    partial, _ = parser.flush()
    assert partial == b""


def test_interactive_screen_suppresses_output_bloat():
    segmenter = OutputSegmenter(4)
    assert segmenter.feed(b"abcd") == [b"abcd"]
    assert segmenter.feed(b"\x1b[?1049hscreen") == []
    assert segmenter.interactive
    assert segmenter.flush() == b""


def test_spool_records_are_removed_only_after_ack(tmp_path):
    class FakeSocket:
        def __init__(self, ack=True):
            self.ack = ack
            self.sent = []
            self.heartbeats = 0

        async def send(self, data):
            self.sent.append(json.loads(data))

        async def recv(self):
            message = self.sent[-1]
            if message["type"] == "heartbeat" and self.ack and self.heartbeats == 0:
                self.heartbeats += 1
                return json.dumps({"type": "config.update", "id": message["id"], "payload": {}})
            return json.dumps({"type": "ack" if self.ack else "error", "id": message["id"]})

    async def exercise():
        client = WebSocketClient(AgentConfig(), tmp_path / "spool.jsonl")
        client._socket = FakeSocket(ack=False)
        record = await client.enqueue("heartbeat", {"session_id": "s"})
        with pytest.raises(ConnectionError):
            await client.drain_once()
        assert client._read_spool()[0]["id"] == record["id"]
        client._socket.ack = True
        assert await client.drain_once() == 1
        assert client._read_spool() == []
        assert (tmp_path / "spool.jsonl").stat().st_mode & 0o777 == 0o600

    asyncio.run(exercise())


def test_daemon_multiplexes_terminal_sequences_and_reporting_notes(tmp_path):
    class CaptureClient:
        def __init__(self):
            self.messages = []

        async def enqueue(self, message_type, payload, message_id=None):
            record = {"type": message_type, "payload": payload}
            self.messages.append(record)
            return record

    async def exercise():
        daemon = AgentDaemon(socket_path=tmp_path / "agent.sock")
        daemon.client = CaptureClient()
        session = __import__("tracora_agent.session_manager", fromlist=["SessionManager"]).SessionManager("bash", "pts/5")
        daemon._sessions[session.state.session_id] = {"manager": session, "sequence_map": {}, "name": "term-1"}
        session_id = session.state.session_id
        await daemon._handle_event(session_id, {"type": "command.start", "seq": 1, "command": "nmap", "cwd": "/tmp"})
        await daemon._handle_event(session_id, {"type": "command.interactive", "seq": 1})
        await daemon._handle_event(session_id, {"type": "output.chunk", "command_seq": 1, "seq": 1, "data_base64": "eA=="})
        await daemon._handle_event(session_id, {"type": "command.end", "seq": 1, "exit_code": 0})
        assert [record["type"] for record in daemon.client.messages] == [
            "command.start", "command.interactive", "output.chunk", "command.end"]
        assert daemon.client.messages[2]["payload"]["command_seq"] == 1

    asyncio.run(exercise())
