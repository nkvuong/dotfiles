# PATH, fpath, and cross-OS CLI normalizations.
typeset -U path PATH fpath FPATH

if [[ "$OSTYPE" == darwin* && -d /opt/homebrew ]]; then
  export HOMEBREW_PREFIX="/opt/homebrew"
  export HOMEBREW_CELLAR="/opt/homebrew/Cellar"
  export HOMEBREW_REPOSITORY="/opt/homebrew"
  [[ -d /opt/homebrew/share/zsh/site-functions ]] && fpath=(/opt/homebrew/share/zsh/site-functions $fpath)
  local -a _want=("$HOME/.local/bin" "$HOME/bin" /usr/local/bin /usr/local/sbin /opt/homebrew/bin /opt/homebrew/sbin)
  local -a _existing=()
  local _d=""
  for _d in "${_want[@]}"; do [[ -d "$_d" ]] && _existing+=("$_d"); done
  path=("${_existing[@]}" $path)
  unset _want _existing _d
else
  local -a _existing=()
  local _d=""
  for _d in "$HOME/.local/bin" "$HOME/bin"; do [[ -d "$_d" ]] && _existing+=("$_d"); done
  path=("${_existing[@]}" $path)
  unset _existing _d
  (( $+commands[fdfind] && ! $+commands[fd] )) && alias fd='fdfind'
  (( $+commands[batcat] && ! $+commands[bat] )) && alias bat='batcat'
fi
