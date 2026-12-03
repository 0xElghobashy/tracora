# Architecture

Tracora runs as a loopback-only FastAPI service. A local shell agent connects over `/ws/agent`; the browser dashboard connects over `/ws/dashboard`. SQLite stores sessions, activities, original output chunks, settings, and audit events. Output is retained unmodified in the database and redacted only at the API/dashboard boundary.

The backend is divided into WebSocket handlers, REST routers, a YAML classifier, persistence helpers, and retention/redaction services. The dashboard is a separate Vite/React client. A local agent daemon multiplexes multiple monitored PTY sessions over `/ws/agent`; shell events are durably spooled until acknowledged. Bash and zsh hooks emit private OSC boundaries that the PTY proxy strips from user-visible output.

## Local data

`TRACORA_DATA_DIR` overrides the default `~/.local/share/tracora` directory. The server creates independent random token files for the agent and dashboard. Do not expose this directory or forward the service port beyond localhost.
