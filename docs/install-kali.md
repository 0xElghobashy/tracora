# Ubuntu and Kali Linux installation

Tracora supports Ubuntu and Kali Linux with Python 3.11+, Bash or Zsh, and Node.js/npm for building the dashboard. Ubuntu 24.04+ and Kali rolling provide suitable Python versions. Use a Node.js release supported by Vite 6 (Node.js 22 LTS is recommended).

Install system prerequisites using your package manager:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip git nodejs npm
python3 --version
node --version
```

From your Tracora checkout, run:

```bash
./install.sh
```

The installer creates `.venv`, installs the backend, agent, CLI, and test dependencies in editable mode, and runs `npm install` followed by `npm run build` when npm is available. It can be run again to update the installation. It works from any working directory and does not require sudo. If you need a different Python interpreter, use `TRACORA_PYTHON=python3.12 ./install.sh`.

Without npm, installation succeeds for the backend and agent and prints that the dashboard build was skipped. Install Node.js/npm and rerun the installer to build it. Keep the checkout in place: the editable Python installation and the served `dashboard/dist` assets use it.

## Enable terminal hooks

The installer prints exact snippets containing the absolute path to your checkout. Copy only the snippet for your shell into `~/.bashrc` or `~/.zshrc`, once. It does not modify either file. For a checkout at `/absolute/path/to/tracora`, they are:

```bash
# ~/.bashrc
export PATH="/absolute/path/to/tracora/.venv/bin:$PATH"
[ -r "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.bash" ] && source "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.bash"
```

```zsh
# ~/.zshrc
export PATH="/absolute/path/to/tracora/.venv/bin:$PATH"
[ -r "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.zsh" ] && source "/absolute/path/to/tracora/agent/src/tracora_agent/shell_integration/tracora.zsh"
```

Open a new terminal after adding the snippet. When the agent is connected, the hook automatically attaches new interactive shells to the monitored PTY. `tracora attach` attaches your current shell explicitly.

## Start the workspace

```bash
source .venv/bin/activate
tracora serve
```

The server binds only to `127.0.0.1` and prints a clickable URL:

```text
Dashboard: http://127.0.0.1:8765/?token=<your-dashboard-token>
```

Open the printed link. The same server serves the built React dashboard, API, and WebSocket connections; no separate Vite process is needed. SPA routes fall back to the dashboard entry point, while `/api/*`, `/ws/*`, and `/health` retain their backend behavior. Use `TRACORA_PORT=9000 tracora serve` if you need another local port; the printed link uses that port.

In another terminal:

```bash
source .venv/bin/activate
tracora connect
tracora attach  # Or open a new terminal with the hook enabled.
```

Run commands in the monitored shell to see sessions, phases, and terminal output in the dashboard. Use `tracora disconnect` to stop the agent.

The backend creates the private `~/.local/share/tracora` directory, database, and separate agent/dashboard tokens on first startup. Set `TRACORA_DATA_DIR` to a user-owned private directory to relocate them; use the same value for the server, agent, and hooked shells.

## Development and verification

```bash
.venv/bin/pytest
cd dashboard
npm run dev
```

For frontend development, open `http://127.0.0.1:5173/?token=<your-dashboard-token>` using the dashboard token from the server. Vite proxies the API and WebSocket routes to the backend on port 8765; adjust `dashboard/vite.config.js` if necessary. Rebuild with `npm run build` and restart `tracora serve` to serve updated production assets.
