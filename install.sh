#!/usr/bin/env bash
set -euo pipefail

tracora_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
tracora_python="${TRACORA_PYTHON:-python3}"

if ! command -v "$tracora_python" >/dev/null 2>&1; then
  printf 'Python 3.11+ is required. Install python3 and python3-venv first.\n' >&2
  exit 1
fi
"$tracora_python" - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11+ is required. Set TRACORA_PYTHON to a compatible interpreter.")
PY

printf 'Installing Tracora for Ubuntu / Kali Linux in %s\n' "$tracora_root"
if [[ ! -x "$tracora_root/.venv/bin/python" ]]; then
  if ! "$tracora_python" -m venv "$tracora_root/.venv"; then
    printf 'Could not create .venv. Install the matching python3-venv package and retry.\n' >&2
    exit 1
  fi
fi
"$tracora_root/.venv/bin/python" -m pip install -e "${tracora_root}[dev]"

if command -v npm >/dev/null 2>&1; then
  printf '\nBuilding the dashboard…\n'
  (
    cd -- "$tracora_root/dashboard"
    npm install
    npm run build
  )
else
  printf '\nnpm is not installed; dashboard build skipped.\n'
  printf 'The backend and agent are installed. Install Node.js/npm and rerun ./install.sh to add the dashboard.\n'
fi

# Print shell-safe absolute paths, including when the checkout contains spaces.
printf -v tracora_venv_bin '%q' "$tracora_root/.venv/bin"
printf -v tracora_bash_hook '%q' "$tracora_root/agent/src/tracora_agent/shell_integration/tracora.bash"
printf -v tracora_zsh_hook '%q' "$tracora_root/agent/src/tracora_agent/shell_integration/tracora.zsh"

printf '\nInstallation complete. Add the matching snippet once (shell files are not modified):\n'
printf '\n# ~/.bashrc\n'
printf 'export PATH=%s:"$PATH"\n' "$tracora_venv_bin"
printf '[ -r %s ] && source %s\n' "$tracora_bash_hook" "$tracora_bash_hook"
printf '\n# ~/.zshrc\n'
printf 'export PATH=%s:"$PATH"\n' "$tracora_venv_bin"
printf '[ -r %s ] && source %s\n' "$tracora_zsh_hook" "$tracora_zsh_hook"
printf '\nStart the server:\n  %s/tracora serve\n' "$tracora_venv_bin"
printf 'Open its printed dashboard URL. In another terminal, run:\n  %s/tracora connect\n' "$tracora_venv_bin"
printf 'Open a new terminal after adding the hook, or run tracora attach to monitor the current shell.\n'
