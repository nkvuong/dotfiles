# Completion initialization and CLI completions (Linux & macOS).
if ! (( $+functions[compdef] )); then
  autoload -Uz compinit
  _zcomp_dir="${XDG_CACHE_HOME:-$HOME/.cache}/zsh"
  [[ -d "$_zcomp_dir" ]] || mkdir -p "$_zcomp_dir"
  _zcomp_dump="${_zcomp_dir}/zcompdump-${HOST%%.*}-${ZSH_VERSION}"
  _zcomp_stale=( "$_zcomp_dump"(N.mh+24) )
  if (( ${#_zcomp_stale} )) || [[ ! -s "$_zcomp_dump" ]]; then
    compinit -i -d "$_zcomp_dump"
    touch "$_zcomp_dump"
  else
    compinit -C -i -d "$_zcomp_dump"
  fi
  if [[ -s "$_zcomp_dump" && ( ! -s "${_zcomp_dump}.zwc" || "$_zcomp_dump" -nt "${_zcomp_dump}.zwc" ) ]]; then
    zcompile "$_zcomp_dump" 2>/dev/null
  fi
  unset _zcomp_dir _zcomp_dump _zcomp_stale
fi

# Case-insensitive, partial-word/hyphen-insensitive & menu-driven completion
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}' 'r:|[._-]=* r:|=*' 'l:|=* r:|=*'
zstyle ':completion:*' menu select
zstyle ':completion:*' use-cache on
zstyle ':completion:*' cache-path "${XDG_CACHE_HOME:-$HOME/.cache}/zsh/compcache"
zstyle ':completion:*' group-name ''
zstyle ':completion:*:descriptions' format '%F{yellow}-- %d --%f'

# Google Cloud SDK PATH and tab completion across standard install locations
for _gcloud_dir in \
  /usr/share/google-cloud-sdk \
  /usr/local/google-cloud-sdk \
  /opt/google-cloud-sdk \
  /Library/Google/google-cloud-sdk \
  /opt/homebrew/share/google-cloud-sdk \
  "${HOME}/google-cloud-sdk"; do
  if [[ -r "${_gcloud_dir}/path.zsh.inc" || -r "${_gcloud_dir}/completion.zsh.inc" ]]; then
    [[ -r "${_gcloud_dir}/path.zsh.inc" ]] && source "${_gcloud_dir}/path.zsh.inc"
    [[ -r "${_gcloud_dir}/completion.zsh.inc" ]] && source "${_gcloud_dir}/completion.zsh.inc"
    break
  fi
done
unset _gcloud_dir
