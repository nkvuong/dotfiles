# Completion initialization and CLI completions (Linux & macOS).
if ! (( $+functions[compdef] )); then
  autoload -Uz compinit && compinit
fi

# Case-insensitive & menu-driven completion
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'
zstyle ':completion:*' menu select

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
