from __future__ import annotations

import hashlib
import base64
import binascii
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .classifier.engine import Classifier
from .db.database import Database
from .models import RecoverySettings
from .redaction import configured_patterns, redact_text
from .spool import Spool

_BASH_TIMESTAMP = re.compile(r"^#(\d{1,12})$")
_ZSH_EXTENDED = re.compile(r"^: (\d{1,12}):\d+;(.*)$")
logger = logging.getLogger(__name__)


class RecoveryService:
    def __init__(self, db: Database, classifier: Classifier, hub, spool_path: str | Path,
                 home: str | Path | None = None):
        self.db = db
        self.classifier = classifier
        self.hub = hub
        self.spool_path = Path(spool_path).expanduser()
        self.spool = Spool(self.spool_path)
        self.home = Path(home or Path.home()).expanduser()

    def settings(self) -> dict[str, Any]:
        return RecoverySettings.model_validate(self.db.get_workspace_settings()).model_dump()

    @staticmethod
    def parse_bash_history(content: str) -> list[dict[str, Any]]:
        commands: list[dict[str, Any]] = []
        pending_timestamp: str | None = None
        for line_number, line in enumerate(content.splitlines(), start=1):
            match = _BASH_TIMESTAMP.fullmatch(line)
            if match:
                pending_timestamp = match.group(1)
                continue
            command = line.rstrip("\r")
            if command.strip():
                commands.append({"command": command, "timestamp": pending_timestamp, "line": line_number})
            pending_timestamp = None
        return commands

    @staticmethod
    def _decode_zsh_history(content: bytes | str) -> str:
        if isinstance(content, str):
            return content
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError:
            if b"\x83" not in content:
                return content.decode("utf-8", errors="replace")
            # Zsh's metafied strings use 0x83 as an escape for bytes that cannot
            # occur directly in its internal representation. Unmetafy only on
            # invalid UTF-8 so ordinary Unicode continuation bytes stay intact.
            decoded = bytearray()
            index = 0
            while index < len(content):
                value = content[index]
                if value != 0x83:
                    decoded.append(value)
                    index += 1
                    continue
                if index + 1 >= len(content):
                    decoded.extend(b"\xef\xbf\xbd")
                    index += 1
                    continue
                escaped = content[index + 1]
                decoded.append(0x83 if escaped == 0x83 else escaped ^ 0x20)
                index += 2
            return decoded.decode("utf-8", errors="replace")

    @classmethod
    def parse_zsh_history(cls, content: bytes | str) -> list[dict[str, Any]]:
        text = cls._decode_zsh_history(content)
        commands: list[dict[str, Any]] = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            match = _ZSH_EXTENDED.fullmatch(line)
            if match:
                timestamp, command = match.groups()
            else:
                timestamp, command = None, line
            if command.strip():
                commands.append({"command": command, "timestamp": timestamp, "line": line_number})
        return commands

    def pending_spool_count(self) -> int:
        return len(self.spool.read())

    def discard_spool(self) -> int:
        return self.spool.discard()

    def _spooled_activity(self, payload: dict[str, Any], sequence_key: str) -> dict[str, Any] | None:
        activity_id = payload.get("activity_id")
        try:
            if activity_id is not None:
                return self.db.get_activity(int(activity_id))
            return self.db.get_activity_by_sequence(str(payload["session_id"]), int(payload[sequence_key]))
        except (KeyError, TypeError, ValueError):
            return None

    async def broadcast_refresh(self) -> None:
        await self.hub.broadcast({
            "v": 1, "type": "workspace.refresh", "id": "recovery",
            "ts": datetime.now(timezone.utc).isoformat(), "payload": {},
        })

    async def _broadcast(self, message_type: str, payload: dict[str, Any], message_id: str = "recovery") -> None:
        await self.hub.broadcast({
            "v": 1, "type": message_type, "id": message_id,
            "ts": datetime.now(timezone.utc).isoformat(), "payload": payload,
        })

    async def replay_spool(self) -> int:
        """Apply durable agent events when no agent connection is available.

        The agent normally drains this queue itself. Replaying the same events
        is safe because session/sequence and output-chunk writes are
        idempotent; removing only the snapshot IDs also avoids deleting events
        queued while a replay is running.
        """
        records = self.spool.read()
        if not records:
            # read() ignores malformed JSON/envelopes; still remove those lines
            # so a corrupt-only queue does not persist across every startup.
            self.spool.remove_ids(set())
            return 0
        processed: set[str] = set()
        patterns = configured_patterns(self.db.get_setting("redaction_patterns"))
        removed = 0
        try:
            for record in records:
                message_type = record.get("type")
                payload = record.get("payload")
                if not isinstance(payload, dict):
                    logger.warning("Discarding spooled event with invalid payload (record_id=%s)", record.get("id"))
                    processed.add(str(record["id"]))
                    continue
                if message_type == "heartbeat":
                    processed.add(str(record["id"]))
                    continue
                if message_type == "session.open":
                    session = self.db.create_session(
                        session_id=str(payload["session_id"]), name=str(payload.get("name", "")),
                        shell=str(payload.get("shell", "")), tty=str(payload.get("tty", "")),
                        pid=payload.get("pid"), hostname=str(payload.get("hostname", "")),
                        started_at=payload.get("started_at"),
                    )
                    await self._broadcast("session.updated", session, str(record["id"]))
                elif message_type == "session.close":
                    session_id = str(payload["session_id"])
                    session = self.db.close_session(session_id, payload.get("ended_at"))
                    if session is None:
                        logger.warning(
                            "Skipping orphaned spooled session-close event (record_id=%s, session_id=%s)",
                            record.get("id"), session_id,
                        )
                        processed.add(str(record["id"]))
                        continue
                    await self._broadcast("session.updated", session, str(record["id"]))
                elif message_type == "command.start":
                    session_id = str(payload["session_id"])
                    command = str(payload["command"])
                    argv = payload.get("argv", [])
                    if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
                        raise ValueError("spooled argv must be a list of strings")
                    requested_phase = payload.get("phase")
                    if requested_phase is not None and requested_phase not in {"recon", "testing", "reporting", "uncategorized"}:
                        raise ValueError("invalid spooled activity phase")
                    session, session_created = self.db.ensure_session(
                        session_id,
                        name=str(payload.get("name") or session_id),
                        shell=str(payload.get("shell") or "bash"),
                        tty=str(payload.get("tty") or "pts/0"),
                        pid=payload.get("pid"),
                        hostname=str(payload.get("hostname") or "local"),
                        started_at=payload.get("session_started_at") or payload.get("started_at"),
                    )
                    if session_created:
                        await self._broadcast("session.updated", session, str(record["id"]))
                    classified = self.classifier.classify(command, argv)
                    activity = self.db.create_activity(
                        session_id=session_id, seq=int(payload["seq"]), command=command, argv=argv,
                        cwd=str(payload.get("cwd", "")), interactive=bool(payload.get("interactive", False)),
                        truncated=bool(payload.get("truncated", False)), phase=requested_phase or classified.phase,
                        classifier_rule=classified.rule, classifier_confidence=classified.confidence,
                        tool_name=classified.tool_name, phase_source="manual" if requested_phase else "auto",
                        ingestion_source="spool", started_at=payload.get("started_at"),
                    )
                    await self._broadcast("activity.created", activity, str(record["id"]))
                elif message_type == "command.interactive":
                    try:
                        activity = self.db.get_activity_by_sequence(
                            str(payload["session_id"]), int(payload.get("command_seq", payload.get("seq"))),
                        )
                    except (KeyError, TypeError, ValueError):
                        activity = None
                    if activity is None:
                        logger.warning(
                            "Skipping orphaned spooled command-interactive event (record_id=%s, session_id=%s, command_seq=%s)",
                            record.get("id"), payload.get("session_id"),
                            payload.get("command_seq", payload.get("seq")),
                        )
                        processed.add(str(record["id"]))
                        continue
                    updated = self.db.set_activity_interactive(activity["id"])
                    if updated:
                        await self._broadcast("activity.updated", updated, str(record["id"]))
                elif message_type in {"output.chunk", "output"}:
                    activity = self._spooled_activity(payload, "command_seq")
                    if activity is None:
                        logger.warning(
                            "Skipping orphaned spooled output event (record_id=%s, activity_id=%s, session_id=%s, command_seq=%s)",
                            record.get("id"), payload.get("activity_id"), payload.get("session_id"),
                            payload.get("command_seq"),
                        )
                        processed.add(str(record["id"]))
                        continue
                    if "data_base64" in payload:
                        try:
                            data = base64.b64decode(payload["data_base64"], validate=True)
                        except (ValueError, binascii.Error) as exc:
                            logger.warning("Discarding invalid spooled output event (record_id=%s): %s", record.get("id"), exc)
                            processed.add(str(record["id"]))
                            continue
                    else:
                        data = payload.get("data", "")
                    if not isinstance(data, (bytes, str)):
                        logger.warning("Discarding spooled output event with invalid data (record_id=%s)", record.get("id"))
                        processed.add(str(record["id"]))
                        continue
                    self.db.append_chunk(int(activity["id"]), int(payload["seq"]), data, payload.get("created_at"))
                    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else str(data)
                    await self._broadcast("output.chunk", {
                        "activity_id": int(activity["id"]), "seq": int(payload["seq"]),
                        "data": redact_text(text, patterns),
                    }, str(record["id"]))
                elif message_type in {"command.end", "command.finished"}:
                    activity = self._spooled_activity(payload, "seq")
                    if activity is None:
                        logger.warning(
                            "Skipping orphaned spooled command-finished event (record_id=%s, activity_id=%s, session_id=%s, seq=%s)",
                            record.get("id"), payload.get("activity_id"), payload.get("session_id"), payload.get("seq"),
                        )
                        processed.add(str(record["id"]))
                        continue
                    exit_code = payload.get("exit_code")
                    status = payload.get("status") or ("success" if exit_code == 0 else "failed")
                    if status not in {"success", "failed", "interrupted"}:
                        logger.warning("Discarding spooled command-finished event with invalid status (record_id=%s)", record.get("id"))
                        processed.add(str(record["id"]))
                        continue
                    activity = self.db.finish_activity(
                        int(activity["id"]), status=status, exit_code=exit_code,
                        ended_at=payload.get("ended_at"), duration_ms=payload.get("duration_ms"),
                    )
                    if activity is None:
                        logger.warning(
                            "Skipping orphaned spooled command-finished event (record_id=%s, activity_id=%s)",
                            record.get("id"), payload.get("activity_id"),
                        )
                        processed.add(str(record["id"]))
                        continue
                    await self._broadcast("activity.updated", activity, str(record["id"]))
                else:
                    logger.warning("Discarding unsupported spooled event (record_id=%s, type=%s)", record.get("id"), message_type)
                    processed.add(str(record["id"]))
                    continue
                processed.add(str(record["id"]))
        finally:
            # Remove only events completed from the initial snapshot. If a
            # later event fails, earlier work is still drained without losing
            # the failing event or records enqueued concurrently.
            removed = self.spool.remove_ids(processed)
        return removed

    async def apply_startup_policy(self) -> dict[str, Any]:
        settings = self.settings()
        mode = settings["recovery_mode"]
        discarded = 0
        recovered = 0
        reset = None
        if mode != "recover_all" or "spool" not in settings["history_import_sources"]:
            discarded = self.discard_spool()
        else:
            recovered = await self.replay_spool()
        if mode == "new_only_clear_db":
            reset = self.db.reset_workspace()
        if discarded or reset is not None:
            await self.broadcast_refresh()
        return {
            "recovery_mode": mode, "spool_discarded": discarded,
            "spool_recovered": recovered, "workspace_reset": reset is not None,
        }

    def _read_history(self, source: str) -> list[dict[str, Any]]:
        path = self.home / (".bash_history" if source == "bash" else ".zsh_history")
        if not path.exists() or not path.is_file():
            return []
        raw = path.read_bytes()
        if source == "bash":
            return self.parse_bash_history(raw.decode("utf-8", errors="replace"))
        return self.parse_zsh_history(raw)

    @staticmethod
    def _started_at(timestamp: str | None) -> str | None:
        if timestamp is None:
            return None
        try:
            return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            return None

    async def _import_history(self, source: str, settings: dict[str, Any]) -> int:
        entries = self._read_history(source)
        if settings["history_import_scope"] in {"count", "last_n"}:
            entries = entries[-settings["history_import_limit"]:]
        ingestion_source = f"{source}_history"
        session_id = f"history-{source}"
        imported = 0
        session_broadcast = False
        for entry in entries:
            command = entry["command"]
            stable_time = entry["timestamp"] or ""
            material = f"{ingestion_source}\0{stable_time}\0{entry['line']}\0{command}"
            key = hashlib.sha256(material.encode("utf-8", errors="replace")).hexdigest()
            classification = self.classifier.classify(command)
            activity = self.db.create_history_activity(
                session_id=session_id, command=command, source=ingestion_source, ingestion_key=key,
                phase=classification.phase, classifier_rule=classification.rule,
                classifier_confidence=classification.confidence, tool_name=classification.tool_name,
                started_at=self._started_at(entry["timestamp"]),
            )
            if activity is None:
                continue
            if not session_broadcast:
                session = self.db.get_session(session_id)
                if session is not None:
                    await self.hub.broadcast({
                        "v": 1, "type": "session.updated", "id": f"{source}-history",
                        "ts": datetime.now(timezone.utc).isoformat(), "payload": session,
                    })
                session_broadcast = True
            await self.hub.broadcast({
                "v": 1, "type": "activity.created", "id": str(activity["id"]),
                "ts": datetime.now(timezone.utc).isoformat(), "payload": activity,
            })
            imported += 1
        return imported

    async def sync(self) -> dict[str, Any]:
        settings = self.settings()
        mode = settings["recovery_mode"]
        imported = {"bash": 0, "zsh": 0}
        discarded = 0
        recovered = 0
        reset = None
        if mode != "recover_all":
            discarded = self.discard_spool()
            if mode == "new_only_clear_db":
                reset = self.db.reset_workspace()
        else:
            if "spool" not in settings["history_import_sources"]:
                discarded = self.discard_spool()
            else:
                recovered = await self.replay_spool()
            if "bash" in settings["history_import_sources"]:
                imported["bash"] = await self._import_history("bash", settings)
            if "zsh" in settings["history_import_sources"]:
                imported["zsh"] = await self._import_history("zsh", settings)
        await self.broadcast_refresh()
        return {
            "recovery_mode": mode, "imported": imported, "spool_discarded": discarded,
            "spool_recovered": recovered, "pending_spool_events": self.pending_spool_count(),
            "workspace_reset": reset,
        }
