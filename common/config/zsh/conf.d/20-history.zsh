# History & shell ergonomics
HISTFILE="${HOME}/.zsh_history"
HISTSIZE=50000
SAVEHIST=50000
setopt APPEND_HISTORY
setopt SHARE_HISTORY
setopt EXTENDED_HISTORY
setopt HIST_IGNORE_DUPS
setopt HIST_IGNORE_ALL_DUPS
setopt HIST_IGNORE_SPACE
setopt HIST_REDUCE_BLANKS
setopt HIST_VERIFY
setopt AUTO_CD
setopt AUTO_PUSHD
setopt PUSHD_IGNORE_DUPS
setopt PUSHD_SILENT
setopt INTERACTIVE_COMMENTS
setopt COMPLETE_IN_WORD
setopt ALWAYS_TO_END
setopt NO_BEEP

# Keep Emacs line-editing active even when $EDITOR is vim/nvim
bindkey -e

# Cross-terminal navigation & deletion shortcuts
bindkey '^[[1;5D' backward-word     # Ctrl-Left
bindkey '^[[1;5C' forward-word      # Ctrl-Right
bindkey '^[[H'    beginning-of-line # Home (xterm)
bindkey '^[[F'    end-of-line       # End (xterm)
bindkey '^[OH'    beginning-of-line # Home (application mode)
bindkey '^[OF'    end-of-line       # End (application mode)
bindkey '^[[1~'   beginning-of-line # Home (tmux)
bindkey '^[[4~'   end-of-line       # End (tmux)
bindkey '^[[3~'   delete-char       # Delete
bindkey '^U'      backward-kill-line

# Shift-Tab reverses through the completion menu
if [[ -n "${terminfo[kcbt]:-}" ]]; then
  bindkey "${terminfo[kcbt]}" reverse-menu-complete
else
  bindkey '^[[Z' reverse-menu-complete
fi

# Prefix-based history search on Up/Down arrows
autoload -Uz up-line-or-beginning-search down-line-or-beginning-search
zle -N up-line-or-beginning-search
zle -N down-line-or-beginning-search
bindkey '^[[A' up-line-or-beginning-search
bindkey '^[OA' up-line-or-beginning-search
bindkey '^[[B' down-line-or-beginning-search
bindkey '^[OB' down-line-or-beginning-search
if [[ -n "${terminfo[kcuu1]:-}" ]]; then
  bindkey "${terminfo[kcuu1]}" up-line-or-beginning-search
fi
if [[ -n "${terminfo[kcud1]:-}" ]]; then
  bindkey "${terminfo[kcud1]}" down-line-or-beginning-search
fi

# Ctrl-X Ctrl-E: edit the current command line in $EDITOR
autoload -Uz edit-command-line
zle -N edit-command-line
bindkey '^X^E' edit-command-line
