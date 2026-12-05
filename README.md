# Tracora — Local-First Penetration Testing Management Platform

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Vite 6](https://img.shields.io/badge/Vite-6-646CFF?logo=vite&logoColor=white)](https://vite.dev/)
[![Platform](https://img.shields.io/badge/Platform-Ubuntu%20%7C%20Kali-557C94)](#requirements)
[![Local only](https://img.shields.io/badge/Bind-127.0.0.1-success)](#security-and-privacy)

**Tracora records terminal activity and organizes it into a live, local web dashboard.** It helps penetration testers keep commands, output, execution status, and reporting notes together while working across multiple terminals.

Developed under the **Digital Egypt Pioneers Initiative (DEPI) — Penetration Testing Track**.

The current version is **0.1.0**, an early local development release. Classification uses YAML rules and regular expressions. AI integrations and automatic report generation are not implemented.

## Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Technology stack](#technology-stack)
- [Project structure](#project-structure)
- [Requirements](#requirements)
- [Installation](#installation)
- [Running Tracora](#running-tracora)
- [CLI reference](#cli-reference)
- [Using the dashboard](#using-the-dashboard)
- [Configuration](#configuration)
- [Classification rules](#classification-rules)
- [Output redaction](#output-redaction)
- [Storage and retention](#storage-and-retention)
- [API and WebSocket reference](#api-and-websocket-reference)
- [Development and testing](#development-and-testing)
- [Troubleshooting](#troubleshooting)
- [Security and privacy](#security-and-privacy)
- [Current limitations](#current-limitations)
- [Contributing](#contributing)
- [Further documentation](#further-documentation)

## Overview

Terminal history records commands, but usually leaves out output, duration, completion status, and the context needed to review an engagement. Tracora captures those details from monitored Bash or Zsh sessions and groups activities into four phases:

| Phase | Purpose | Examples recognized by the default rules |
| --- | --- | --- |
| Recon | Discovery and information gathering | `nmap`, `dig`, `whois`, `subfinder`, `amass` |
| Testing | Security testing and validation | `nikto`, `nuclei`, `sqlmap`, `gobuster`, `ffuf` |
| Reporting | Notes and documentation | `tracora note`, `pandoc`, Markdown editing |
| Uncategorized | Commands without a matching rule | General shell commands such as `pwd` |

Tracora observes tools you run yourself. It does not install those tools, launch scans from the browser, or provide a browser terminal.

## Features

- **Command and output capture:** Records command text, working directory, output chunks, duration, exit code, and execution status through shell hooks and a pseudo-terminal (PTY) proxy.
- **Multiple terminal sessions:** Gives each attached terminal its own session, with labels such as `term-1 · bash · pts/5`.
- **Live dashboard:** Provides a phase board, timeline, session navigation, search, status filters, and activity statistics.
- **Automatic classification:** Applies ordered YAML regex rules and allows manual phase reassignment from the dashboard.
- **Reporting notes:** Records explicit notes with `tracora note "your note"` from a monitored shell.
- **Durable event delivery:** Spools events locally and removes them only after the backend acknowledges them. Command references are resolved from SQLite when delivery resumes after a reconnect or backend restart.
- **Recovery and history import:** Choose whether to recover offline spool events, keep or clear the existing workspace, and import a bounded or complete Bash/Zsh history. Imported activities retain their `live`, `spool`, `bash_history`, or `zsh_history` source.
- **Output redaction:** Masks common secrets and email addresses in served output, with configurable Python regex patterns.
- **ANSI-aware output display:** Renders supported colors and text styles as React elements while discarding terminal controls and links.
- **Local storage:** Uses SQLite and local files; the core workflow requires no cloud account or external AI service.

## Architecture

```mermaid
flowchart TD
    Shell["Interactive Bash / Zsh"]
    Hooks["Shell hooks: command start and end markers"]
    Proxy["PTY proxy: parse markers and capture output"]
    Agent["Local agent daemon: multiplex terminal sessions"]
    Spool["Private JSONL event spool"]
    Backend["FastAPI backend on 127.0.0.1:8765"]
    Classifier["YAML regex classifier"]
    DB[("SQLite: sessions, activities, raw output, settings, audit log")]
    Redaction["Output redaction"]
    Dashboard["React dashboard: board, timeline, output viewer"]

    Shell --> Hooks --> Proxy
    Proxy -->|Unix domain socket| Agent
    Agent <--> Spool
    Agent -->|Authenticated /ws/agent| Backend
    Backend --> Classifier
    Backend <--> DB
    Backend --> Redaction
    Redaction -->|REST output and live output events| Dashboard
    Backend -->|Session and activity events| Dashboard
    Dashboard -->|Phase reassignment and settings| Backend
```

1. Shell hooks emit private OSC markers around commands. Bash uses a `DEBUG` trap and `PROMPT_COMMAND`; Zsh uses `preexec` and `precmd` hooks.
2. The PTY proxy removes these markers before displaying terminal output and sends structured events to the agent over a private Unix socket.
3. The agent multiplexes terminal sessions, persists outbound events, and sends them to the backend over a WebSocket.
4. The backend validates events, classifies commands, stores evidence, and acknowledges delivery.
5. The dashboard loads recent records through REST and receives live updates over its own WebSocket. Output redaction happens when output is served; stored raw evidence is unchanged.

The backend also serves the built dashboard from `dashboard/dist`, so normal use requires one backend server and one agent daemon. A separate Vite server is only needed for frontend development.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Agent and CLI | Python 3.11+, `argparse`, `asyncio`, Unix sockets, PTY support, `websockets` |
| Backend | FastAPI, Uvicorn, Pydantic 2 |
| Persistence | SQLite through Python's `sqlite3` module |
| Classification | PyYAML and Python regular expressions |
| Dashboard | React 18, Vite 6, Tailwind CSS 3 |
| Python packaging | `pyproject.toml`, Hatchling, editable installation |
| Tests | pytest, pytest-asyncio, HTTPX, FastAPI TestClient |

## Project structure

The tree below shows source files and the main generated directories. Python package marker files and caches are omitted for readability.

```text
tracora/
├── README.md                         # Project overview and setup guide
├── pyproject.toml                    # Python dependencies, CLI entry points, pytest config
├── install.sh                        # Creates .venv, installs Python packages, builds dashboard
├── .gitignore                        # Excludes environments, caches, and frontend build files
├── agent/
│   └── src/tracora_agent/
│       ├── cli.py                    # serve/connect/disconnect/attach/note/status commands
│       ├── config.py                 # Agent environment settings and token location
│       ├── daemon.py                 # Local socket server and terminal multiplexing
│       ├── ipc.py                    # JSON-line messaging over Unix sockets
│       ├── models.py                 # Agent protocol envelope construction
│       ├── pty_proxy.py              # Interactive shell relay and capture events
│       ├── segmenter.py              # OSC marker parsing and output segmentation
│       ├── session_manager.py        # Session identities and sequence counters
│       ├── ws_client.py              # Backend connection, durable spool, acknowledgements
│       └── shell_integration/
│           ├── tracora.bash          # Bash attachment and command-boundary hooks
│           └── tracora.zsh           # Zsh attachment and command-boundary hooks
├── backend/
│   └── app/
│       ├── main.py                   # App creation, lifespan, routes, dashboard serving
│       ├── server.py                 # Loopback-only Uvicorn entry point
│       ├── auth.py                   # Agent/dashboard token file creation and loading
│       ├── models.py                 # Protocol and settings validation models
│       ├── redaction.py              # Built-in and custom output redaction patterns
│       ├── retention.py              # Retention cleanup entry point
│       ├── api/
│       │   ├── sessions.py           # Session list and detail endpoints
│       │   ├── activities.py         # Activity list, detail, and redacted output endpoints
│       │   └── settings.py           # Redaction settings endpoints
│       ├── ws/
│       │   ├── agent.py              # Agent ingestion and acknowledgement protocol
│       │   └── dashboard.py          # Live browser events and phase reassignment
│       ├── classifier/
│       │   ├── base.py               # Classification result model
│       │   ├── engine.py             # Ordered regex rule matching
│       │   └── rules/default.yaml    # Default recon/testing/reporting rules
│       └── db/
│           └── database.py           # SQLite schema, queries, updates, and cleanup
├── dashboard/
│   ├── README.md                     # Frontend-specific behavior and development notes
│   ├── package.json                  # JavaScript dependencies and Vite scripts
│   ├── package-lock.json             # Locked JavaScript dependency versions
│   ├── index.html                    # Vite HTML entry point
│   ├── vite.config.js                # React plugin, local host, API/WebSocket proxies
│   ├── tailwind.config.js            # Tailwind content and theme settings
│   ├── postcss.config.js             # CSS processing configuration
│   ├── public/favicon.svg            # Dashboard icon
│   ├── src/
│   │   ├── main.jsx                  # React startup and token initialization
│   │   ├── App.jsx                   # Workspace layout, filters, metrics, and navigation
│   │   ├── styles.css                # Dashboard styles
│   │   ├── components/              # Activity cards, sessions, board, timeline, settings
│   │   ├── hooks/                   # useDashboard.js and useOutput.js
│   │   └── lib/                     # API/token helpers, ANSI parser, formatting
│   ├── dist/                         # Generated dashboard build; ignored by Git
│   └── node_modules/                 # Installed frontend dependencies; ignored by Git
├── docs/
│   ├── architecture.md               # Service boundaries and local data overview
│   ├── install-kali.md               # Ubuntu/Kali installation and shell setup
│   ├── limitations.md                # Current operational limits
│   └── protocol.md                   # WebSocket envelopes and supported events
├── tests/
│   ├── conftest.py                    # Source import paths for tests
│   ├── test_agent_milestone2.py       # Marker parsing, spool delivery, terminal sequences
│   ├── test_api_websockets.py         # WebSocket flows, auth checks, restart recovery
│   ├── test_auth_classifier_redaction.py
│   ├── test_dashboard_serving.py      # Built assets and SPA/backend route behavior
│   ├── test_db.py                     # Persistence lifecycle and retention
│   ├── test_install.py                # Repeatable installer and shell snippet checks
│   └── test_protocol.py               # Envelope validation and output size limits
└── .venv/                            # Generated Python environment; ignored by Git
```

## Requirements

- **Operating system:** Ubuntu or Kali Linux. The capture agent uses Unix sockets, PTYs, and POSIX signals.
- **Python:** 3.11 or newer, with `venv` and `pip` available.
- **Shell:** Interactive Bash or Zsh with the matching Tracora hook enabled.
- **Node.js/npm:** Required to build or develop the dashboard. Node.js 22 LTS is a suitable choice for Vite 6; check your distribution's package version.
- **Git** and a modern local browser.

Penetration testing tools are optional and must be installed separately. You can verify capture with ordinary shell commands.

## Installation

### 1. Install prerequisites

On Ubuntu or Kali:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip git nodejs npm

python3 --version
node --version
npm --version
```

### 2. Clone and install

```bash
git clone https://github.com/0xElghobashy/tracora.git
cd tracora
bash install.sh
```

The installer creates `.venv`, installs the Python project with development dependencies, and runs `npm install` and `npm run build` in `dashboard/`. It can be run again to update the installation. Run it as your normal user.

If npm is unavailable, the installer skips the dashboard build while installing the backend and agent. Install a compatible Node.js/npm version and rerun it to add the dashboard.

To choose another Python interpreter when creating the environment:

```bash
TRACORA_PYTHON=python3.12 bash install.sh
```

### 3. Enable shell integration

The installer prints snippets with the exact absolute path to your checkout. Add the matching snippet once to your shell configuration. It does not edit your shell files automatically.

For Bash, add to `~/.bashrc`:

```bash
export PATH="/absolute/path/to/tracora/.venv/bin:$PATH"
[ -r "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.bash" ] && source "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.bash"
```

For Zsh, add to `~/.zshrc`:

```zsh
export PATH="/absolute/path/to/tracora/.venv/bin:$PATH"
[ -r "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.zsh" ] && source "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.zsh"
```

Replace `/absolute/path/to/tracora` with your checkout path, or use the installer output directly. Keep the checkout in place: the editable Python installation, shell snippets, and built dashboard refer to it.

## Running Tracora

### Terminal 1: start the backend

From the repository root:

```bash
source .venv/bin/activate
tracora serve
```

Keep this process running. It prints a link like:

```text
Dashboard: http://127.0.0.1:8765/?token=YOUR_DASHBOARD_TOKEN
```

Open the actual printed link in your browser. The backend serves the dashboard, REST API, and WebSockets on the same port.

### Terminal 2: connect the agent and attach

Open another terminal after adding the shell snippet, then run from the repository root:

```bash
source .venv/bin/activate
tracora connect
tracora status
tracora attach
```

`tracora attach` starts a monitored interactive shell inside a PTY. It requires the shell integration above to emit command events. Once the agent is running, newly opened interactive terminals with the hook enabled attach automatically; avoid attaching again inside an already monitored terminal.

### Verify capture

In the monitored shell:

```bash
echo "Hello from Tracora"
pwd
tracora note "Verified local terminal capture"
```

The dashboard should show the session and commands. Expand a command to inspect its captured output. The note is recorded as a Reporting activity, with its text in the activity arguments.

### Stop the workspace

Run `tracora disconnect` to stop the agent. It attempts to flush queued events; unacknowledged events remain in the local spool. Stop the backend with **Ctrl+C** in its terminal. Exit monitored shells normally when finished.

After disconnecting and reconnecting the agent, open a new monitored terminal. Existing PTY proxies do not automatically reattach to a restarted daemon.

## CLI reference

| Command | Purpose |
| --- | --- |
| `tracora serve` | Start the backend and serve the built dashboard on loopback. |
| `tracora connect` | Start the background agent; requires the backend to be healthy. |
| `tracora disconnect` | Stop the agent and attempt to flush its event queue. |
| `tracora attach` | Start a monitored PTY shell connected to the local agent. |
| `tracora note "text"` | Add a Reporting note from an active monitored terminal. |
| `tracora status` | Show backend health and whether the local agent socket responds. |
| `tracora --help` | Show available commands. |

The `tracora_note "text"` shell helper is also available when the hook is loaded. Lower-level package entry points include `tracora-server`, `tracora-agent`, `tracora-agent-daemon`, and `tracora-pty`; use the `tracora` CLI for the normal workflow.

## Using the dashboard

1. **Choose a session** from the sidebar or view activity across all sessions.
2. **Switch views** between the phase board and the chronological timeline.
3. **Search and filter** by command text, tool, path, session label, status, or phase.
4. **Inspect activities** for execution status, duration, and expandable captured output.
5. **Change a phase** with an activity's phase selector. The backend records the change as manual and sends confirmation to connected dashboards.
6. **Open workspace settings** to configure output redaction.
7. **Refresh or reconnect** using the dashboard control if the connection is interrupted.

The dashboard initially loads up to **500 recent sessions** and **1,000 recent activities**, then applies live updates. Each output panel displays up to **200,000 trailing characters**; this display limit does not delete stored output.

The dashboard token is read from the opening URL, saved in that tab's `sessionStorage`, and removed from the address bar. A new tab may require opening the token link again.

## Configuration

Configuration uses environment variables. There is no automatic `.env` loader; export variables in the shells that start the relevant processes.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRACORA_DATA_DIR` | `~/.local/share/tracora` | Shared directory for the database, tokens, agent socket, and spool. Use the same value for backend, agent, and monitored shells. |
| `TRACORA_DB_PATH` | `$TRACORA_DATA_DIR/tracora.sqlite3` | Override the backend database file only. |
| `TRACORA_PORT` | `8765` | Backend port; also supplies the default CLI health URL and agent endpoint port. |
| `TRACORA_SERVER_URL` | `http://127.0.0.1:$TRACORA_PORT` | Override the CLI health-check URL; must use HTTP on `127.0.0.1` or `localhost`. |
| `TRACORA_AGENT_ENDPOINT` | `ws://127.0.0.1:$TRACORA_PORT/ws/agent` | Override the agent WebSocket endpoint; remote operation is unsupported. |
| `TRACORA_AGENT_TOKEN_FILE` | `$TRACORA_DATA_DIR/agent.token` | Override the agent token file. |
| `TRACORA_SOCKET` | `$TRACORA_DATA_DIR/agent.sock` | Override the daemon's Unix socket path; use the same path for the agent and attached shells. |
| `TRACORA_HEARTBEAT_SECONDS` | `30` | Agent heartbeat interval, with a minimum of 5 seconds. This is not a saving interval. |
| `TRACORA_SHELL` | Current shell / `$SHELL`, falling back to Bash | Shell executable used by `tracora attach`. |
| `TRACORA_PYTHON` | `python3` | Interpreter used by `install.sh`. |

`TRACORA_SESSION_ID` is managed by the PTY/session workflow; do not assign it manually.

For example, to use port 9000, set this in both backend and agent terminals before starting them:

```bash
export TRACORA_PORT=9000
```

For a different data directory, create a private directory and export its path in every participating shell:

```bash
mkdir -p "$HOME/.local/share/tracora-lab"
chmod 700 "$HOME/.local/share/tracora-lab"
export TRACORA_DATA_DIR="$HOME/.local/share/tracora-lab"
```

Set shared configuration before loading the shell hook. If you use the frontend development server with a custom backend port, also update the proxy targets in `dashboard/vite.config.js`.

## Classification rules

Default rules live in [`backend/app/classifier/rules/default.yaml`](backend/app/classifier/rules/default.yaml). The classifier evaluates them in order, uses case-insensitive regex matching, and returns the first match. If nothing matches, the phase is `uncategorized`.

Example rule to add under the existing `rules` list:

```yaml
  - name: custom-recon-tool
    phase: recon
    pattern: '(?:^|\s)my-recon-tool(?:\s|$)'
    tool: my-recon-tool
    confidence: 0.90
```

Rules may assign `recon`, `testing`, or `reporting`. Put specific rules before broad rules. Restart the backend after changing the YAML file; existing stored activities are not automatically reclassified. Use the dashboard to correct their phases manually.

## Output redaction

Built-in patterns mask common `password=...`, `token=...`, `secret=...`, and API-key assignments, plus email addresses. For example:

```text
Raw output:       password=example-secret
Dashboard output: password=[REDACTED]
```

In workspace settings, keep **Use built-in patterns** enabled or disable it and enter a JSON array of Python regular expressions:

```json
[
  "internal-[A-Za-z0-9]+",
  "client_id=\\S+"
]
```

Custom patterns **replace** the defaults. An empty array `[]` disables redaction. The backend stores an empty string to select the built-in patterns and a JSON-encoded array string for custom settings.

Redaction applies to captured output returned through REST and live output events. Command text, arguments, notes, paths, the raw SQLite database, and the spool are not covered by output redaction. Patterns run per output chunk, so values split between chunks may not match.

## Storage and retention

Runtime data lives outside the repository by default:

```text
~/.local/share/tracora/
├── tracora.sqlite3        # Sessions, activities, raw output, settings, audit records
├── agent.token           # Agent WebSocket credential
├── dashboard.token       # Dashboard WebSocket credential
├── agent.sock            # Local IPC socket while the agent runs
├── agent.pid             # Running daemon process ID
├── agent.log             # Daemon stdout/stderr
└── agent-spool.jsonl      # Outbound events awaiting backend acknowledgement
```

The data directory must have mode `0700`. Token files, the database, socket, and spool use private permissions (`0600`). Local raw evidence is not encrypted by the application.

SQLite tables:

| Table | Stores |
| --- | --- |
| `sessions` | Terminal identity, shell, TTY, process information, and lifecycle. |
| `activities` | Commands, arguments, phase, status, timing, and classification metadata. |
| `output_chunks` | Ordered raw output linked to each activity. |
| `settings` | Workspace configuration such as redaction patterns. |
| `audit_log` | Events such as settings updates and manual phase reassignment. |

**Saving is event-driven:** the agent persists events as they arrive and the backend commits accepted updates to SQLite. There is no periodic save timer to configure.

**Retention defaults to 30 days.** Cleanup runs on backend startup and every hour. It removes sessions whose end time—or start time when no end time exists—is older than the cutoff, along with their activities and output. It also removes old output chunks and audit records. This cleanup does not rotate the agent log or prune the outbound spool.

To change retention, update both `days=30` calls in [`backend/app/main.py`](backend/app/main.py): the startup cleanup and the periodic cleanup. Restart the backend afterward. The hourly interval is set by `asyncio.sleep(60 * 60)` in the same file. Back up evidence before shortening retention.

## API and WebSocket reference

Default base URL: `http://127.0.0.1:8765`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Return backend health: `{"status":"ok"}`. |
| `GET` | `/api/sessions?limit=100` | List recent sessions; maximum limit 500. |
| `GET` | `/api/sessions/{session_id}` | Get one session. |
| `GET` | `/api/activities?limit=200` | List recent activities; maximum limit 1,000. Accepts `session_id`. |
| `GET` | `/api/activities/{activity_id}` | Get one activity. |
| `GET` | `/api/activities/{activity_id}/output` | Read ordered, redacted output chunks. |
| `GET` | `/api/settings` | Read redaction and recovery configuration. |
| `PUT` | `/api/settings/redaction_patterns` | Update patterns with a JSON body containing a string `value`. |
| `PUT` | `/api/settings` | Update recovery settings (`recovery_mode`, `history_import_sources`, `history_import_scope`, and `history_import_limit`). |
| `GET` | `/api/recovery/status` | Read the active recovery policy and pending spool count. |
| `POST` | `/api/recovery/sync` | Replay eligible spool events and import selected shell history. |
| `POST` | `/api/recovery/discard-spool` | Permanently discard pending spool events. |
| `GET` | `/docs` | FastAPI interactive API documentation. |
| `GET` | `/openapi.json` | OpenAPI schema. |

The frontend sends a Bearer token on REST requests, but the current REST handlers do **not** validate it. Token validation currently applies to the WebSocket routes. Treat the loopback HTTP API as accessible to local clients.

| WebSocket | Authentication | Purpose |
| --- | --- | --- |
| `/ws/agent?token=AGENT_TOKEN` | Dedicated agent token | Ingest sessions, commands, output, and heartbeats. |
| `/ws/dashboard?token=DASHBOARD_TOKEN` | Dedicated dashboard token and a local browser Origin | Send live events and accept phase reassignment requests. |

Frames use a versioned JSON envelope:

```json
{
  "v": 1,
  "type": "command.start",
  "id": "unique-event-id",
  "ts": "2026-12-04T12:00:00+00:00",
  "payload": {
    "session_id": "session-uuid",
    "seq": 1,
    "command": "pwd",
    "cwd": "/home/operator/lab"
  }
}
```

Agent events include `hello`, `session.open`, `session.close`, `command.start`, `command.interactive`, `output.chunk`, `command.end`, and `heartbeat`. The backend sends acknowledgements and configuration updates. Output chunks are limited to 64 KiB.

Dashboard events include `session.updated`, `activity.created`, `activity.updated`, `activity.phase_changed`, and `output.chunk`. The dashboard may submit `activity.reassign_phase`; it cannot request shell command execution. See [the protocol guide](docs/protocol.md) for more detail.

## Development and testing

### Python development

The installer uses an editable installation. You can also install the Python project manually from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
```

The test suite covers persistence, retention, token creation, classifier rules, redaction, protocol validation, WebSocket behavior, restart recovery, spool acknowledgements, marker parsing, dashboard serving, and the installer.

### Frontend development

Keep the backend running, then use another terminal:

```bash
cd dashboard
npm ci
npm run dev
```

Open `http://127.0.0.1:5173/?token=YOUR_DASHBOARD_TOKEN`, using the dashboard token printed by the backend. Vite proxies `/api` and `/ws` to port 8765. Check Vite's printed URL if port 5173 is already occupied.

To build the dashboard for normal backend serving:

```bash
cd dashboard
npm run build
```

Restart the backend after building, especially if it started before `dashboard/dist/index.html` existed. There is currently no separate frontend test script configured in `package.json`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `tracora: command not found` | Activate `.venv` or use `.venv/bin/tracora` from the repository root. Check the PATH snippet in your shell configuration. |
| Backend runs but the dashboard returns 404 | Build `dashboard/dist` with `npm run build` in `dashboard/`, then restart the backend. |
| Commands do not appear | Run `tracora status`, confirm the hook is installed, then use a new terminal or attach an unmonitored shell. Clear dashboard filters and select all sessions. |
| Status says connected but delivery is stalled | Status checks the local daemon socket, not successful event delivery. Inspect `agent.log` and the spool; keep a backup and do not delete pending evidence to clear the queue. |
| Agent will not connect | Start `tracora serve` first. Check matching data directory, port, endpoint, socket, and token configuration. |
| Token required or connection rejected | Reopen the printed dashboard link. Use `dashboard.token`, not `agent.token`, and browse through `127.0.0.1` or `localhost`. |
| Capture stops after agent reconnect | Open a new hooked terminal. Existing proxies do not automatically reattach after the daemon stops. |
| Port 8765 is occupied | Reuse the existing Tracora server or choose another `TRACORA_PORT` consistently for backend and agent. Update Vite's proxies when developing. |
| Private-directory permission error | Ensure the configured data directory belongs to your user and has mode `0700`. |
| An interactive program has no output transcript | Alternate-screen programs are marked interactive and their screen output is suppressed from capture. |

Useful diagnostics with the default data directory:

```bash
tracora status
curl http://127.0.0.1:8765/health
tail -n 50 "$HOME/.local/share/tracora/agent.log"
wc -l "$HOME/.local/share/tracora/agent-spool.jsonl"
```

Logs and spool records can contain sensitive evidence. Redact them before sharing an issue.

## Security and privacy

Tracora is intended for a trusted local workstation and authorized testing. The official server entry point binds to **127.0.0.1** and accepts no host override.

- Agent and dashboard WebSockets use separate randomly generated credentials. Dashboard connections also require an HTTP/HTTPS Origin whose hostname is `127.0.0.1` or `localhost`.
- The dashboard renders terminal text through React elements and a restricted ANSI parser rather than inserting raw terminal output as HTML.
- Browser actions can update phases and settings; there is no browser command-execution endpoint.
- Raw captures, command arguments, notes, and spool data can contain secrets. Output redaction does not encrypt or sanitize stored evidence.
- REST routes currently have no enforced token authentication. This is an early development release, not a security-audited deployment.

Keep the service local and protect the runtime data directory. Do not publish token URLs, databases, captures, or event spools in GitHub. The default runtime directory is outside the checkout; if you relocate it inside the repository, add that directory to your local ignore rules before staging files.

## Current limitations

- Remote agents, public hosting, reverse-proxy deployment, Windows capture, and multi-user access control are unsupported.
- Capture is best-effort and depends on shell hooks. Custom prompts, shell plugins, and changes to Bash traps or prompt commands can affect it.
- Attaching starts a monitored shell; it does not import commands or output from before attachment.
- Alternate-screen terminal applications are marked interactive; their screen output is suppressed rather than reconstructed as a transcript.
- A rejected event remains in the outbound queue until resolved and can block subsequent delivery. Reconnect recovery requires the corresponding parent records to remain in SQLite.
- Classification is based on command text and rule order; it does not analyze tool results or prove a vulnerability exists.
- Redaction is regex-based, applies per output chunk, and cannot guarantee that every secret is masked.
- There is no built-in AI provider, automatic report generator, or report-export workflow in the current version.

## Contributing

Open an issue describing the problem or proposed improvement. For code changes, use a focused branch, follow the existing Python/React conventions, and include relevant documentation updates. Run the Python tests and, for frontend changes, verify `npm run build` before opening a pull request. Never include runtime credentials or captured evidence in commits or issue attachments.

## Further documentation

- [Ubuntu and Kali installation](docs/install-kali.md)
- [Architecture](docs/architecture.md)
- [WebSocket protocol](docs/protocol.md)
- [Operational limitations](docs/limitations.md)
- [Dashboard implementation and development](dashboard/README.md)
