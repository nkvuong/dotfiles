# Herdr Launcher (Local or Remote SSH via native herdr --remote)
# Runs in the current terminal and toggles Ghostty's `herdr` key table when inside Ghostty.
_herdr_ghostty_key_table() {
  local action="$1" target="$2"
  if [[ "$action" == "activate" ]]; then
    osascript - "$target" 2>/dev/null <<'APPLESCRIPT'
on run argv
  set targetTty to item 1 of argv
  tell application "Ghostty"
    if not running then return ""
    set matches to (every terminal whose tty is targetTty)
    if (count of matches) = 0 then return ""
    set targetTerm to item 1 of matches
    if (perform action "activate_key_table:herdr" on targetTerm) then
      return id of targetTerm
    end if
    return ""
  end tell
end run
APPLESCRIPT
  else
    osascript - "$target" >/dev/null 2>&1 <<'APPLESCRIPT'
on run argv
  set targetId to item 1 of argv
  tell application "Ghostty"
    if not running then return
    set matches to (every terminal whose id is targetId)
    if (count of matches) > 0 then
      perform action "deactivate_key_table" on (item 1 of matches)
    end if
  end tell
end run
APPLESCRIPT
  fi
}

h() {
  local herdr_bin="${HOME}/.local/bin/herdr"
  if [[ ! -x "$herdr_bin" ]]; then
    herdr_bin="${commands[herdr]:-}"
  fi
  if [[ -z "$herdr_bin" ]]; then
    print -u2 -- "herdr binary not found"
    return 127
  fi

  local -a cmd=("$herdr_bin")
  if [[ -n "${1:-}" && "$1" != -* ]]; then
    cmd+=(--remote "$1" "${@:2}")
  elif (( $# > 0 )); then
    cmd+=("$@")
  fi

  local term_id=""
  if [[ "$OSTYPE" == darwin* && "${TERM_PROGRAM:-}" == "ghostty" && "${HERDR_ENV:-}" != "1" && -t 0 && -t 1 && "${1:-}" != (-h|--help|-V|--version) ]] && (( $+commands[osascript] )); then
    local tty_dev="${TTY:-}"
    if [[ -z "$tty_dev" ]]; then
      tty_dev="$(tty 2>/dev/null || true)"
    fi
    if [[ -n "$tty_dev" && "$tty_dev" == /dev/* ]]; then
      term_id="$(_herdr_ghostty_key_table activate "$tty_dev")"
    fi
  fi

  local rc=0
  {
    "${cmd[@]}"
    rc=$?
  } always {
    if [[ -n "$term_id" ]]; then
      _herdr_ghostty_key_table deactivate "$term_id"
    fi
  }
  return $rc
}

# Word Navigation & Deletion Shortcuts
bindkey '^[b' backward-word
bindkey '^[f' forward-word
bindkey '^[[1;3D' backward-word
bindkey '^[[1;3C' forward-word
bindkey '^[^[[D' backward-word
bindkey '^[^[[C' forward-word
bindkey '^[^?' backward-kill-word
bindkey '^\x17' backward-kill-word
