# Source from an interactive zsh. Tracora markers are private OSC controls
# consumed by the local PTY proxy and never forwarded to the terminal.
(( $+TRACORA_SESSION_ID )) || TRACORA_SESSION_ID=""
TRACORA_SOCKET="${TRACORA_SOCKET:-${TRACORA_DATA_DIR:-$HOME/.local/share/tracora}/agent.sock}"
typeset -gx TRACORA_SOCKET
typeset -gx TRACORA_SHELL="${TRACORA_SHELL:-$SHELL}"
typeset -gx TRACORA_SESSION_ID

__tracora_socket_active() {
  [[ -S "$TRACORA_SOCKET" ]] || return 1
  python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(.2); s.connect(sys.argv[1]); s.close()' "$TRACORA_SOCKET" >/dev/null 2>&1
}

if [[ -z "$TRACORA_SESSION_ID" && -o interactive ]] && __tracora_socket_active; then
  exec tracora attach
fi

tracora_note() { command tracora note "$@"; }

__tracora_zsh_preexec() {
  emulate -L zsh
  local command_text="$1" cwd="$PWD" json
  json=$(python3 -c 'import json,sys; print(json.dumps({"event":"start","command":sys.argv[1],"cwd":sys.argv[2]},ensure_ascii=True,separators=(",",":")))' "$command_text" "$cwd") || return
  print -rn -- $'\e]777;TRACORA;'"${json}"$'\a'
}

__tracora_zsh_precmd() {
  local code=$?
  emulate -L zsh
  local json
  json=$(python3 -c 'import json,sys; print(json.dumps({"event":"end","exit_code":int(sys.argv[1])},separators=(",",":")))' "$code") || return
  print -rn -- $'\e]777;TRACORA;'${json}$'\a'
}

if [[ -n "$TRACORA_SESSION_ID" ]]; then
  autoload -Uz add-zsh-hook
  add-zsh-hook -d preexec __tracora_zsh_preexec 2>/dev/null
  add-zsh-hook -d precmd __tracora_zsh_precmd 2>/dev/null
  add-zsh-hook preexec __tracora_zsh_preexec
  add-zsh-hook precmd __tracora_zsh_precmd
fi
