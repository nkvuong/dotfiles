# Herdr GUI Launcher (Local or Remote SSH via native herdr --remote)
h() {
  if [ -n "${1:-}" ]; then
    open -na Ghostty.app --args --config-file="$HOME/.config/herdr/ghostty.config" --initial-command="/bin/sh -c 'exec \"\$HOME/.local/bin/herdr\" --remote \"\$1\"' _ ${(q)1}"
  else
    open -na Ghostty.app --args --config-file="$HOME/.config/herdr/ghostty.config"
  fi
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
