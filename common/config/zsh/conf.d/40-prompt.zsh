# Pure-Zsh <1ms Status Prompt (Git + Venv + Isolated GCP Persona + Exit Code + Duration)
export VIRTUAL_ENV_DISABLE_PROMPT=1

# Extensible hook arrays and profile styling tables for overlays/local overrides
typeset -ga PROMPT_VCS_SKIP_PREFIXES=()
typeset -ga PROMPT_RIGHT_FUNCS=()
typeset -gA GCP_ACCOUNTS=()
typeset -gA GCP_PROFILE_COLORS=(
  superadmin "%B%F{red}"
  admin      "%B%F{yellow}"
)

zmodload zsh/datetime
autoload -Uz add-zsh-hook vcs_info

zstyle ':vcs_info:*' enable git
zstyle ':vcs_info:git:*' check-for-changes true
zstyle ':vcs_info:git:*' unstagedstr '*'
zstyle ':vcs_info:git:*' stagedstr '+'
zstyle ':vcs_info:git:*' formats ' (%F{magenta}%b%f%F{yellow}%u%f%F{green}%c%f)'
zstyle ':vcs_info:git:*' actionformats ' (%F{magenta}%b|%a%f%F{yellow}%u%f%F{green}%c%f)'

# Pure-zsh GCP status parser (zero gcloud subprocesses -> <1ms render)
_prompt_gcp_status() {
  local cfg_dir="${CLOUDSDK_CONFIG:-$HOME/.config/gcloud}"
  local cfg_name="${CLOUDSDK_ACTIVE_CONFIG_NAME:-}"
  if [[ -z "$cfg_name" && -r "$cfg_dir/active_config" ]]; then
    cfg_name="$(< "$cfg_dir/active_config")"
  fi
  cfg_name="${cfg_name:-default}"

  local cfg_file="$cfg_dir/configurations/config_${cfg_name}"
  local project="${CLOUDSDK_CORE_PROJECT:-}"
  local account="${CLOUDSDK_CORE_ACCOUNT:-}"
  local impersonate="${CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT:-}"
  local section="" line="" key="" val=""

  if [[ -r "$cfg_file" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
      line="${line%$'\r'}"
      if [[ "$line" == \[*\] ]]; then
        section="${line#\[}"
        section="${section%\]}"
        continue
      fi
      [[ "$line" == *=* ]] || continue
      key="${line%%=*}"
      val="${line#*=}"
      key="${key//[[:space:]]/}"
      val="${val#"${val%%[^[:space:]]*}"}"
      val="${val%"${val##*[^[:space:]]}"}"
      case "${section}.${key}" in
        core.project)
          [[ -z "$project" ]] && project="$val" ;;
        core.account)
          [[ -z "$account" ]] && account="$val" ;;
        auth.impersonate_service_account)
          [[ -z "$impersonate" ]] && impersonate="$val" ;;
      esac
    done < "$cfg_file"
  fi

  local profile=""
  if [[ -n "${GCLOUD_PROFILE:-}" ]]; then
    profile="$GCLOUD_PROFILE"
  elif [[ -n "${CLOUDSDK_CONFIG:-}" ]]; then
    profile="${CLOUDSDK_CONFIG:t}"
  elif [[ -n "${CLOUDSDK_ACTIVE_CONFIG_NAME:-}" ]]; then
    profile="$CLOUDSDK_ACTIVE_CONFIG_NAME"
  fi

  if [[ -z "$profile" && -z "$project" && -z "$account" ]]; then
    _PROMPT_GCP=""
    return
  fi

  local label=""
  if [[ -n "$profile" ]]; then
    label="gcp:${profile}"
    [[ -n "$project" ]] && label="${label} | ${project}"
  else
    label="gcp:${project:-$account}"
  fi

  if [[ -n "$impersonate" ]]; then
    label="${label} -> ${impersonate%%@*}"
  fi

  local adc_warn=""
  if [[ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" && ! -r "$GOOGLE_APPLICATION_CREDENTIALS" ]]; then
    adc_warn=" !no-adc"
  fi

  local expected_acct="${GCP_ACCOUNTS[$profile]:-}"
  local mismatch_warn=""
  if [[ -n "$expected_acct" && -n "$account" && "${(L)account}" != "${(L)expected_acct}" ]]; then
    mismatch_warn=" !acct:${account}"
  fi

  label="${label//\%/%%}"
  mismatch_warn="${mismatch_warn//\%/%%}"

  local acct_lower="${(L)account}"
  local prof_lower="${(L)profile}"
  local color_key="" _k=""

  if [[ "$prof_lower" == (superadmin|super-admin|super_admin) ]] || \
     [[ -n "$acct_lower" && -n "${GCP_ACCOUNTS[superadmin]:-}" && "$acct_lower" == "${(L)GCP_ACCOUNTS[superadmin]}" ]]; then
    color_key="superadmin"
  elif [[ -n "$prof_lower" && -n "${GCP_PROFILE_COLORS[$prof_lower]:-}" ]]; then
    color_key="$prof_lower"
  elif [[ -n "$acct_lower" ]]; then
    for _k in "${(@k)GCP_PROFILE_COLORS}"; do
      if [[ -n "${GCP_ACCOUNTS[$_k]:-}" && "$acct_lower" == "${(L)GCP_ACCOUNTS[$_k]}" ]]; then
        color_key="$_k"
        break
      fi
    done
  fi

  local badge_prefix=""
  [[ "$color_key" == "superadmin" ]] && badge_prefix="⚠ "

  if [[ -n "$color_key" ]]; then
    local style="${GCP_PROFILE_COLORS[$color_key]}"
    local close="%f"
    [[ "$style" == *%B* ]] && close="%f%b"
    _PROMPT_GCP=" ${style}[${badge_prefix}${label}${mismatch_warn}${adc_warn}]${close}"
  elif [[ -n "$profile" ]]; then
    _PROMPT_GCP=" %F{cyan}[${label}${mismatch_warn}${adc_warn}]%f"
  else
    _PROMPT_GCP=" %F{244}[${label}${mismatch_warn}${adc_warn}]%f"
  fi
}

_prompt_preexec() {
  _PROMPT_CMD_START=$EPOCHSECONDS
}

_prompt_precmd() {
  local last_exit=$?

  local dur_seg=""
  if [[ -n "${_PROMPT_CMD_START:-}" ]]; then
    local elapsed=$(( EPOCHSECONDS - _PROMPT_CMD_START ))
    unset _PROMPT_CMD_START
    if (( elapsed >= 60 )); then
      dur_seg="%F{244}$(( elapsed / 60 ))m$(( elapsed % 60 ))s%f"
    elif (( elapsed >= 3 )); then
      dur_seg="%F{244}${elapsed}s%f"
    fi
  fi

  local exit_seg=""
  if (( last_exit != 0 )); then
    exit_seg="%B%F{red}✗ ${last_exit}%f%b"
  fi

  _PROMPT_VENV=""
  if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    _PROMPT_VENV=" %F{green}(${VIRTUAL_ENV:t})%f"
  fi

  local _skip_vcs=0 _pfx=""
  for _pfx in "${PROMPT_VCS_SKIP_PREFIXES[@]}"; do
    if [[ "$PWD/" == "${_pfx%/}/"* ]]; then
      _skip_vcs=1
      break
    fi
  done
  (( _skip_vcs )) && vcs_info_msg_0_="" || vcs_info

  _prompt_gcp_status

  local -a rparts=()
  [[ -n "$exit_seg" ]] && rparts+=("$exit_seg")
  [[ -n "$dur_seg" ]] && rparts+=("$dur_seg")

  local _fn=""
  for _fn in "${PROMPT_RIGHT_FUNCS[@]}"; do
    if (( $+functions[$_fn] )); then
      REPLY=""
      "$_fn"
      [[ -n "$REPLY" ]] && rparts+=("$REPLY")
    fi
  done

  _PROMPT_RIGHT="${(j: :)rparts}"
}

add-zsh-hook preexec _prompt_preexec
add-zsh-hook precmd _prompt_precmd

setopt PROMPT_SUBST
PROMPT=$'\n%F{blue}%n@%m%f %B%F{cyan}%~%f%b${vcs_info_msg_0_}${_PROMPT_VENV}${_PROMPT_GCP}\n%(?.%F{green}.%F{red})❯%f '
RPROMPT='${_PROMPT_RIGHT}'
