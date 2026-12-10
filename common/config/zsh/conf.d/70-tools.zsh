# Cached CLI integrations (fzf) & zsh-autosuggestions (framework-free).

_zsh_cache_init() {
  local name="$1"; shift
  local bin="${commands[$1]}"
  [[ -n "$bin" ]] || return 0
  local cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/zsh"
  [[ -d "$cache_dir" ]] || mkdir -p "$cache_dir"
  local cache="${cache_dir}/init-${name}.zsh"
  if [[ ! -s "$cache" || "$bin" -nt "$cache" ]]; then
    "$@" >| "$cache" 2>/dev/null
  fi
  [[ -s "$cache" ]] && source "$cache"
}

if (( $+commands[fzf] )); then
  : "${FZF_DEFAULT_OPTS:=--height=40% --layout=reverse --border}"
  export FZF_DEFAULT_OPTS

  if (( $+commands[fd] )); then
    : "${FZF_DEFAULT_COMMAND:=fd --type f --hidden --follow --exclude .git}"
    : "${FZF_CTRL_T_COMMAND:=$FZF_DEFAULT_COMMAND}"
    : "${FZF_ALT_C_COMMAND:=fd --type d --hidden --follow --exclude .git}"
    export FZF_DEFAULT_COMMAND FZF_CTRL_T_COMMAND FZF_ALT_C_COMMAND

    _fzf_compgen_path() {
      command fd --hidden --follow --exclude .git . "$1" 2>/dev/null
    }
    _fzf_compgen_dir() {
      command fd --type d --hidden --follow --exclude .git . "$1" 2>/dev/null
    }
  elif (( $+commands[rg] )); then
    : "${FZF_DEFAULT_COMMAND:=rg --files --hidden --glob '!.git/*'}"
    : "${FZF_CTRL_T_COMMAND:=$FZF_DEFAULT_COMMAND}"
    export FZF_DEFAULT_COMMAND FZF_CTRL_T_COMMAND
  fi

  _zsh_cache_init fzf fzf --zsh
fi

# zsh-autosuggestions (async; Homebrew on macOS, apt on Linux)
ZSH_AUTOSUGGEST_STRATEGY=(history completion)
ZSH_AUTOSUGGEST_BUFFER_MAX_SIZE=40
ZSH_AUTOSUGGEST_USE_ASYNC=1
ZSH_AUTOSUGGEST_MANUAL_REBIND=1

for _zsh_as in \
  /opt/homebrew/share/zsh-autosuggestions/zsh-autosuggestions.zsh \
  /usr/local/share/zsh-autosuggestions/zsh-autosuggestions.zsh \
  /usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh; do
  if [[ -r "$_zsh_as" ]]; then
    source "$_zsh_as"
    break
  fi
done
unset _zsh_as
