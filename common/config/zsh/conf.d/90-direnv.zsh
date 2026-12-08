# direnv hook (load late so _direnv_hook prepends ahead of _prompt_precmd)
if (( $+commands[direnv] )); then
  eval "$(direnv hook zsh)"
fi
