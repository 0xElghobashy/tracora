# WebSocket protocol

Each JSON frame uses the versioned envelope `{"v":1,"type":"...","id":"...","ts":"ISO-8601","payload":{}}`. Incoming envelopes are validated before handling; output chunks are limited to 64 KiB. Agent message types are `hello`, `session.open`, `session.close`, `command.start`, `command.interactive`, `output.chunk`, `command.end`, and `heartbeat`. Server responses include `hello.ack`, `ack`, `config.update`, and `error`. The local daemon keeps outbound envelopes in a private JSONL spool and removes each one only after its matching backend `ack`.

Commands are identified by their session ID and command sequence in SQLite. After an agent reconnect or backend restart, queued output, interactive-state updates, and command completion can resume without replaying an already acknowledged `command.start` event.

The dashboard receives `session.updated`, `activity.created`, `activity.updated`, `activity.phase_changed`, and redacted `output.chunk` events. It may send `activity.reassign_phase` with an activity ID and phase. Dashboard messages cannot request command execution.

The agent daemon accepts multiple PTY proxy connections over a mode-`0600` Unix domain socket. Each proxy opens one session and submits command-boundary events and bounded output chunks. Shell integrations emit private OSC controls that the proxy removes before rendering terminal output.

Agent authentication uses its dedicated token. Dashboard authentication uses a different token and requires a loopback Origin. Timestamps should be UTC ISO-8601 strings.
