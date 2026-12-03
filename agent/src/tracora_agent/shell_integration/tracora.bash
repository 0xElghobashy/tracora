# Source from an interactive bash shell. Private OSC markers are removed by
# tracora-pty before bytes reach the user's terminal.
TRACORA_SOCKET="${TRACORA_SOCKET:-${TRACORA_DATA_DIR:-$HOME/.local/share/tracora}/agent.sock}"
export TRACORA_SOCKET
export TRACORA_SHELL="${TRACORA_SHELL:-${BASH:-/bin/bash}}"
export TRACORA_SESSION_ID="${TRACORA_SESSION_ID:-}"

__tracora_socket_active() {
  [[ -S "$TRACORA_SOCKET" ]] || return 1
  python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(.2); s.connect(sys.argv[1]); s.close()' "$TRACORA_SOCKET" >/dev/null 2>&1
}

if [[ -z "$TRACORA_SESSION_ID" && $- == *i* ]] && __tracora_socket_active; then
  exec tracora attach
fi

tracora_note() { command tracora note "$@"; }

__tracora_active=0
__tracora_hook=0
__tracora_emit_start() {
  local command_text="$1" cwd="$PWD" json
  json=$(python3 -c 'import json,sys; print(json.dumps({"event":"start","command":sys.argv[1],"cwd":sys.argv[2]},ensure_ascii=True,separators=(",",":")))' "$command_text" "$cwd") || return
  printf '\033]777;TRACORA;%s\007' "$json"
}
__tracora_emit_end() {
  local code="$1" json
  json=$(python3 -c 'import json,sys; print(json.dumps({"event":"end","exit_code":int(sys.argv[1])},separators=(",",":")))' "$code") || return
  printf '\033]777;TRACORA;%s\007' "$json"
}
__tracora_debug() {
  case $BASH_COMMAND in __tracora_*|builtin\ history\ *|history\ *|__tracora_in_prompt=*) return ;; esac
  [[ $__tracora_hook == 1 || $__tracora_active == 1 || ${__tracora_in_prompt:-0} == 1 ]] && return
  __tracora_hook=1
  local line command_text
  line=$(HISTTIMEFORMAT= builtin history 1)
  if [[ $line =~ ^[[:space:]]*[0-9]+[[:space:]]+(.*)$ ]]; then
    command_text=${BASH_REMATCH[1]}
  else
    command_text=$BASH_COMMAND
  fi
  if [[ -z "$command_text" ]]; then command_text=$BASH_COMMAND; fi
  __tracora_active=1
  __tracora_emit_start "$command_text"
  __tracora_hook=0
}
__tracora_precmd() {
  local status_code=$?
  __tracora_in_prompt=1
  [[ $__tracora_active == 1 ]] || return "$status_code"
  __tracora_hook=1
  __tracora_emit_end "$status_code"
  __tracora_active=0
  __tracora_hook=0
  return "$status_code"
}

if [[ -n "$TRACORA_SESSION_ID" && ${__TRACORA_BASH_HOOKS:-0} != 1 && $- == *i* ]]; then
  __TRACORA_BASH_HOOKS=1
  shopt -s cmdhist lithist
  if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == 'declare -a'* ]]; then
    PROMPT_COMMAND=(__tracora_precmd __tracora_in_prompt=1 "${PROMPT_COMMAND[@]}" __tracora_in_prompt=0)
  elif [[ -n ${PROMPT_COMMAND:-} ]]; then
    PROMPT_COMMAND="__tracora_precmd; ${PROMPT_COMMAND}; __tracora_in_prompt=0"
  else
    PROMPT_COMMAND='__tracora_precmd; __tracora_in_prompt=0'
  fi
  trap '__tracora_debug' DEBUG
fi
