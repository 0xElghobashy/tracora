# Tracora — New Features

This guide covers the latest recovery, history import, classification, activity management, and dashboard improvements. For installation, shell integration, and the full CLI reference, see the [main README](README.md). Frontend development notes are in the [dashboard README](dashboard/README.md).

## Feature overview

| Feature | What it adds |
| --- | --- |
| Recovery policies | Recover queued activity, capture only new commands while keeping saved history, or start a fresh workspace. |
| History imports | Import saved Bash and Zsh commands with source selection, limits, classification, and duplicate detection. |
| Activity source badges | Identify Live, Spool, Bash History, and Zsh History activities on cards and output panels. |
| Manual activities | Add commands, findings, notes, and optional evidence directly from the dashboard. |
| Activity deletion | Delete an activity and its saved output from a card or output panel. |
| Classification rule editor | Add, edit, delete, validate, and reorder rules without restarting the backend. |
| Responsive Phase Board | Display four, two, or one phase columns according to the screen width. |
| Recovery resilience | Recreate missing sessions and safely drain queues containing orphaned events. |
| Note viewing | Read and copy saved `tracora note` text from its activity card. |

## Run the updated version

For an existing installation, stop the running backend with **Ctrl+C**, then run these commands from the repository root:

```bash
source .venv/bin/activate
npm run build --prefix dashboard
tracora serve
```

Open the dashboard URL printed by `tracora serve`. The backend serves the production dashboard at `http://127.0.0.1:8765` by default. Rebuild the dashboard after frontend changes and restart the backend after Python changes.

If the agent was running older code, restart it from another terminal:

```bash
source .venv/bin/activate
tracora disconnect
tracora connect
tracora status
```

After restarting the agent, open a new terminal with the Tracora shell hook enabled. To monitor an existing unmonitored shell, run `tracora attach`. Existing PTY proxies do not automatically attach to a restarted agent.

Use the same `TRACORA_DATA_DIR` and backend port for the backend, agent, and monitored shells. The default shared data directory is `~/.local/share/tracora`.

## Session recovery and history import

Open **Workspace Settings** using the gear icon, then find **Session Recovery & History Import**. This section provides recovery modes, import sources, history limits, a pending spool count, and **Sync / Import Now**.

The spool is the agent's durable queue of events awaiting acknowledgement. Its count represents events, so one command can account for several pending items: command start, output chunks, and command completion.

### Recovery modes

| Dashboard option | Setting value | Behavior |
| --- | --- | --- |
| Recover offline commands | `recover_all` | Keep saved workspace data, replay the spool when selected, and allow selected shell-history imports during sync. This is the default. |
| Capture new commands only | `new_only_keep_db` | Discard queued offline events, skip shell-history imports, and keep existing sessions, activities, and output. |
| Capture new commands only · Start fresh | `new_only_clear_db` | Discard queued offline events and delete saved sessions, activities, and output on startup or sync. Continue accepting new live commands. |

**Start fresh remains active until you change the mode.** Every subsequent backend startup or sync clears saved workspace activity again. To reset once and retain future work across restarts, sync in Start fresh mode, then select another mode and save it.

A workspace reset keeps workspace settings, including redaction and recovery settings. It also keeps classifier rules, token files, shell history files, and agent logs. It records the reset in the audit log.

### When recovery runs

| Action | What happens |
| --- | --- |
| Save Settings | Persist the selected settings. Saving alone does not import history or clear the workspace. |
| Start the backend | Replay or discard queued events according to the saved policy; clear workspace data if Start fresh is selected. Shell history is not imported at startup. |
| Agent reconnect | Apply the current policy to queued events marked as Spool. Excluded backlog is acknowledged and dropped. |
| Sync / Import Now | Save changed recovery controls first, then immediately apply the selected mode. In recovery mode, replay selected spool events and import selected shell history. Connected dashboards refresh afterward. |

If **Agent Spool** is unchecked, startup and sync discard pending spool events even in `recover_all` mode. A reconnect also drops events marked as Spool when that source is excluded.

The pending count is read when settings open and refreshed after sync; it is not a continuously updating queue monitor.

### Import sources and limits

| Source | Location | Imported information |
| --- | --- | --- |
| Agent Spool | `$TRACORA_DATA_DIR/agent-spool.jsonl` | Available session events, command text, output, status, and timing. |
| Bash History | `~/.bash_history` | Saved command text and Bash `#<epoch>` timestamp lines when present. |
| Zsh History | `~/.zsh_history` | Saved command text, including extended history entries such as `: <epoch>:<duration>;<command>`. |

Shell history is read from the home directory of the user running the backend. Custom `$HISTFILE` paths are not used. Missing history files contribute no entries.

Choose **Last N** to read the most recent N parsed commands from **each selected shell history file**, or **All commands** to import every parsed entry. The default is 50 per file. The limit must be a positive integer and does not limit spool replay.

Zsh parsing supports UTF-8 and metafied byte sequences. Both parsers process history line by line; they do not reconstruct multiline shell commands.

### Import workflow

1. Select **Recover offline commands**.
2. Enable the desired sources: Agent Spool, Bash History, and/or Zsh History.
3. Choose **Last N** and a count, or **All commands**.
4. Click **Sync / Import Now**.
5. Select **Bash History** or **Zsh History** in the session list, or view all sessions. Clear search, phase, and status filters if needed.

Only history already written to disk can be imported. To flush the current shell's recent history before syncing, use `history -a` in Bash or `fc -AI` in Zsh, then sync again.

### Imported activity behavior

- Imported commands are recorded without being executed. They are classified using the current rule order.
- Bash and Zsh imports use dedicated `history-bash` and `history-zsh` sessions.
- History entries have no captured output or working directory. They are stored as completed activities with an unknown exit code and zero recorded duration; completion does not establish whether the original command succeeded.
- Saved timestamps are used when available; otherwise, the import time is used.
- Duplicate detection uses the source, saved timestamp, line number, and command text. Repeated syncs of unchanged entries do not create duplicates. Rewriting or rotating a history file can change those keys, and imports are not deduplicated against live capture or the other shell's history.
- The dashboard loads up to 1,000 recent activities and 500 recent sessions. Older imported commands may fall outside this view.

## Activity sources

Cards and expanded output panels show a source badge:

| Badge | API value | Meaning |
| --- | --- | --- |
| Live | `live` | Activity received through live capture, or the default source for manually added activities. |
| Spool | `spool` | Activity recovered from the durable agent queue. |
| Bash History | `bash_history` | Command imported from Bash history. |
| Zsh History | `zsh_history` | Command imported from Zsh history. |

Activity responses expose both `source` and `ingestion_source`. Existing databases gain the source fields automatically; older records default to `live` because their original ingestion source was not stored.

Manual entries also show **Manually classified**. Source describes ingestion, while `phase_source` records whether a phase was selected manually or assigned automatically.

## Add activities manually

Click **Add Activity** above the board or the **+** button in a phase column. The column button preselects that phase; the main button uses the active phase filter, or Uncategorized when all phases are shown.

The dialog accepts:

| Field | Behavior |
| --- | --- |
| Command or note | Required, nonblank text, up to 4,096 characters. Records a command, finding, or observation without executing it. |
| Target phase | Recon, Testing, Reporting, or Uncategorized. |
| Session | Use an existing session, including a closed session, or choose **Manual / Dashboard**. |
| Working directory | Optional context, defaulting to `dashboard`, up to 4,096 characters. |
| Command output or evidence | Optional pasted text, limited to 64 KiB of UTF-8 data. |

Manual entries are stored immediately as completed activities with a manually selected phase. Their exit code of 0 and duration of 0 are record defaults, not measurements from an executed process. Without a selected terminal session, entries share the `manual-dashboard` session.

Manual activity creation and evidence storage happen together in one database transaction. Entries use negative sequence numbers so they do not consume sequence numbers used by live terminal capture. Connected dashboards receive the new activity immediately.

Pasted evidence uses the existing redacted output viewer and copy controls.

## Delete activities

Use the **×** delete button on an activity card or in its expanded output toolbar, then confirm the deletion.

Deletion removes the activity and its stored output, keeps the parent session, records an audit event, and updates connected dashboards. The initiating dashboard removes the card immediately and restores it if the request fails for a reason other than the activity already being absent.

Deleting an imported history activity does not edit the original history file. A later import can recreate the entry because its stored duplicate-detection key was deleted with the activity.

## Manage classification rules

Click **Classification Rules** in the top bar. On narrow screens, this control appears as a layers icon.

The editor lists each rule's priority, name, phase, tool label, regex, and confidence. You can:

- Add rules with a tool name, unique rule name, phase, Python regular expression, and confidence from 0 to 1.
- Use the suggested rule name and escaped command-matching pattern generated from the tool field, or edit them.
- Validate regex syntax through the backend while typing. Invalid patterns cannot be saved.
- Edit or delete existing rules, and move rules up or down in priority.
- Select **Apply to existing uncategorized activities** when adding or editing a rule.

Rules are case insensitive and evaluated in order. The **first matching rule wins**; unmatched commands remain Uncategorized. Rule targets are Recon, Testing, and Reporting. Put specific patterns before broader matches.

For example, a rule for a local inventory command could use:

```json
{
  "name": "custom-lab-inventory",
  "phase": "recon",
  "pattern": "(?:^|\\s)lab-inventory(?:\\s|$)",
  "tool": "lab-inventory",
  "confidence": 0.9
}
```

Rule edits made through the dashboard or API take effect immediately for subsequent classification and are saved atomically to [default.yaml](backend/app/classifier/rules/default.yaml). The backend needs write access to that file and its directory. Direct file edits still require a backend restart.

Optional reclassification evaluates the updated complete rule set against saved activities whose phase is Uncategorized and whose phase was not selected manually. Already categorized activities and manual phase choices are preserved. Reordering or deleting a rule alone does not reclassify saved activities.

The bundled rules include reconnaissance tools such as `nmap`, `masscan`, `subfinder`, `dig`, and `httpx`; testing tools such as `sqlmap`, `nuclei`, `ffuf`, `hydra`, and `wpscan`; and reporting commands such as `tracora note`, Markdown editors, `pandoc`, and `cherrytree`. The YAML file contains the complete current rule list, including saved custom rules.

## Read saved terminal notes

Notes created with `tracora note "text"` appear as Reporting activities. Their cards now provide **View note** and **Hide note**, with a copy button in the note panel.

The backend reads note text from the activity's saved arguments, so previously stored notes can also be viewed. Displayed note text uses the configured output redaction patterns and wraps long lines.

## Responsive Phase Board

The board keeps Recon, Testing, Reporting, and Uncategorized visible in a grid that adapts to the viewport:

| Viewport width | Columns |
| --- | --- |
| Above 1,199 px | Four flexible columns. |
| 768–1,199 px | Two columns. |
| Below 768 px | One column. |

Cards use tighter spacing, long commands wrap within their columns, and tool names and working directory paths truncate with their full values available on hover. Source badges and output toolbar controls wrap when space is limited. Filtering to one phase displays a single column.

Expanded terminal transcripts retain their own scrolling area for long output. These layout changes preserve phase reassignment, source badges, activity deletion, board/timeline switching, and existing filters.

## Recovery reliability

Recovery now handles the queue and workspace-reset cases that previously interrupted startup:

- **Missing sessions:** A `command.start` event can recreate its missing session before the command is saved, both during spool replay and live ingestion. Live connections reuse cached session metadata when available, including after Start fresh. Existing session rows are preserved.
- **Orphaned events:** During spool replay, output, command completion, interactive-command, and session-close events whose parent record no longer exists are logged, skipped, and removed. Other queued events continue processing.
- **Partial failures:** Events processed before a later replay failure are drained. The failing event, remaining unprocessed events, and events queued concurrently remain available for a later attempt.
- **Shared queue access:** The backend and agent use file locks and atomic queue updates. Replay removes processed event IDs from its snapshot while preserving newly queued records.
- **Repeat delivery:** Commands use session/sequence identity, and output chunks use activity/chunk sequence identity, to avoid duplicate inserts when events are replayed.
- **Corrupt queue entries:** Malformed JSON and incomplete envelope records are removed during replay cleanup. Unsupported event types and certain invalid payloads are logged and discarded; other validation failures remain queued for investigation.

Spool replay also accepts the legacy `output` and `command.finished` event names. The live agent protocol uses `command.start`, `output.chunk`, and `command.end`.

Recreated sessions are announced through `session.updated`. Recovery and reset operations send `workspace.refresh`, which makes connected dashboards reload workspace data. Activity creation, updates, deletion, and redacted output continue to use their corresponding live events.

## API reference for the new features

The default API base is `http://127.0.0.1:8765`. Full request schemas are available at `/docs` and `/openapi.json` while the backend is running.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/settings` | Read redaction and recovery configuration. |
| `PUT` | `/api/settings` | Update one or more recovery settings, preserving other settings. |
| `PUT` | `/api/settings/redaction_patterns` | Update output redaction using a string `value`. |
| `GET` | `/api/recovery/status` | Read recovery settings and the pending spool event count. |
| `POST` | `/api/recovery/sync` | Apply the current mode and import selected sources when enabled. |
| `POST` | `/api/recovery/discard-spool` | Permanently discard pending spool events without resetting saved activities. |
| `POST` | `/api/activities` | Create a manual activity with optional evidence. |
| `DELETE` | `/api/activities/{activity_id}` | Delete an activity and its stored output. |
| `GET` | `/api/activities/{activity_id}/output` | Read redacted terminal output, pasted evidence, or saved note text. |
| `GET` | `/api/classifier/rules` | List rules in priority order. |
| `POST` | `/api/classifier/rules` | Add a rule; optionally specify `position` and `reclassify_existing`. |
| `POST` | `/api/classifier/rules/validate` | Validate a Python regex supplied as `pattern`. |
| `PUT` | `/api/classifier/rules/{rule_name}` | Edit a rule or its zero-based `position`; optionally reclassify eligible activities. |
| `DELETE` | `/api/classifier/rules/{rule_name}` | Delete a rule. |

Recovery settings default to:

```json
{
  "recovery_mode": "recover_all",
  "history_import_sources": ["spool", "bash", "zsh"],
  "history_import_scope": "count",
  "history_import_limit": 50
}
```

`history_import_scope` accepts `count`, `last_n` (equivalent to `count`), or `all`. Source selections must be unique. Invalid settings, regex syntax, and activity payloads return validation errors rather than being saved.

For example, configure recovery with the latest 100 Bash commands, then run a sync:

```bash
curl -sS -X PUT http://127.0.0.1:8765/api/settings \
  -H 'Content-Type: application/json' \
  -d '{"recovery_mode":"recover_all","history_import_sources":["spool","bash"],"history_import_scope":"count","history_import_limit":100}'

curl -sS -X POST http://127.0.0.1:8765/api/recovery/sync
```

The sync response includes `recovery_mode`, per-shell `imported` counts, `spool_discarded`, `spool_recovered`, `pending_spool_events`, and `workspace_reset`. Spool counts refer to events, not commands; recovered counts can include orphaned events removed during replay.

The dashboard sends a Bearer token on REST requests, but current REST handlers do not validate it. WebSocket routes validate their dedicated tokens, and the dashboard WebSocket also checks the browser Origin. Tracora continues to bind to loopback.

## Redaction and saved data

Recovery controls coexist with the existing output redaction controls. Updating recovery settings does not change redaction patterns. Built-in patterns remain available; custom patterns replace them, and an empty array disables redaction.

Recovered output, manual evidence, and displayed notes pass through the configured redaction patterns. Raw SQLite records, the spool, shell history, command text, arguments, and paths remain unredacted at rest. Settings changes refresh open output panels in the dashboard that saves them.

Database initialization automatically migrates existing activity tables with ingestion source and history duplicate-detection fields. Existing retention behavior remains in effect: cleanup runs at startup and hourly with a 30-day cutoff. History imports do not bypass retention.

## Verification

From the repository root:

```bash
.venv/bin/python -m pytest -q
npm run build --prefix dashboard
git diff --check
```

Regression coverage includes history parsing and duplicate detection, recovery modes, settings validation, source persistence and database migration, session recreation after reset, orphaned queue events during direct replay and startup, preservation of pending events after replay failure, manual evidence redaction, deletion broadcasts, and classifier rule editing and reclassification.
