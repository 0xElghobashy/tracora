from __future__ import annotations

import json
import re
from dataclasses import dataclass

OSC_PREFIX = b"\x1b]777;TRACORA;"
OSC_TERMINATORS = (b"\x07", b"\x1b\\")
ALT_SCREEN_ON = b"\x1b[?1049h"


@dataclass(frozen=True)
class CompletedCommand:
    command: str
    output: bytes
    exit_code: int | None


class OSCMarkerParser:
    """Incremental private OSC parser; marker bytes never reach the terminal."""

    def __init__(self):
        self._pending = bytearray()
        self._in_marker = False
        self._alternate = False
        self._scan_tail = b""

    def feed(self, data: bytes) -> tuple[bytes, list[dict], bool]:
        combined = self._scan_tail + data
        saw_alternate = ALT_SCREEN_ON in combined
        self._scan_tail = combined[-(len(ALT_SCREEN_ON) - 1):]
        self._pending.extend(data)
        output = bytearray()
        markers: list[dict] = []
        i = 0
        while i < len(self._pending):
            if not self._in_marker:
                start = self._pending.find(OSC_PREFIX, i)
                if start < 0:
                    # Keep only a suffix that could be the beginning of the private prefix.
                    keep = 0
                    maximum = min(len(OSC_PREFIX) - 1, len(self._pending) - i)
                    for length in range(maximum, 0, -1):
                        if self._pending[-length:] == OSC_PREFIX[:length]:
                            keep = length
                            break
                    end = len(self._pending) - keep
                    plain = bytes(self._pending[i:end])
                    output.extend(plain)
                    i = end
                    break
                plain = bytes(self._pending[i:start])
                output.extend(plain)
                i = start + len(OSC_PREFIX)
                self._in_marker = True
            else:
                term_positions = [(self._pending.find(term, i), term) for term in OSC_TERMINATORS]
                term_positions = [(pos, term) for pos, term in term_positions if pos >= 0]
                if not term_positions:
                    break
                pos, term = min(term_positions, key=lambda item: item[0])
                raw = bytes(self._pending[i:pos])
                try:
                    item = json.loads(raw.decode("utf-8"))
                    if isinstance(item, dict):
                        item["_offset"] = len(output)
                        markers.append(item)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    # Malformed private markers remain stripped rather than leaked.
                    pass
                i = pos + len(term)
                self._in_marker = False
        del self._pending[:i]
        if saw_alternate:
            self._alternate = True
        return bytes(output), markers, saw_alternate

    def flush(self) -> tuple[bytes, list[dict]]:
        # Any unfinished marker is private control material; discard it.
        if self._in_marker:
            result = b""
        else:
            keep = 0
            for length in range(min(len(OSC_PREFIX) - 1, len(self._pending)), 0, -1):
                if self._pending[-length:] == OSC_PREFIX[:length]:
                    keep = length
                    break
            result = bytes(self._pending[:-keep] if keep else self._pending)
        self._pending.clear()
        self._in_marker = False
        return result, []


class OutputSegmenter:
    """Accumulates bounded output chunks; can suppress payload for interactive TUI."""

    def __init__(self, max_chunk_size: int = 64 * 1024):
        if not 1 <= max_chunk_size <= 64 * 1024:
            raise ValueError("max_chunk_size must be between 1 and 64 KiB")
        self.max_chunk_size = max_chunk_size
        self._buffer = bytearray()
        self.interactive = False
        self.alternate_screen = False

    def feed(self, data: bytes) -> list[bytes]:
        if ALT_SCREEN_ON in data:
            self.alternate_screen = True
            self.interactive = True
        if self.interactive:
            return []
        self._buffer.extend(data)
        chunks = []
        while len(self._buffer) >= self.max_chunk_size:
            chunks.append(bytes(self._buffer[: self.max_chunk_size]))
            del self._buffer[: self.max_chunk_size]
        return chunks

    def flush(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return b"" if self.interactive else data
