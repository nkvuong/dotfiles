# Isolated per-folder gcloud + ADC workflow helpers (generic, overlay-extensible).
typeset -g  GCP_DEFAULT_DOMAIN="${GCP_DEFAULT_DOMAIN:-}"
typeset -ga GCP_SEPARATE_ADC_PATTERNS=()
typeset -ga GCP_SEPARATE_ADC_PROFILES=()
typeset -g  GCP_SEPARATE_ADC_HINT="${GCP_SEPARATE_ADC_HINT:-}"
(( ${+GCP_ACCOUNTS} )) || typeset -gA GCP_ACCOUNTS=()

# Initialize a folder with an isolated gcloud + ADC direnv profile.
# Usage: gcp-init <profile> [dir] [project]
gcp-init() {
  local profile="${1:-}"
  local target_dir="${2:-.}"
  local project="${3:-}"
  if [[ -z "$profile" ]]; then
    echo "Usage: gcp-init <profile> [dir] [project]"
    if (( ${#GCP_ACCOUNTS} > 0 )); then
      echo "Profiles: ${(k)GCP_ACCOUNTS}"
    fi
    echo "Example: gcp-init dev ~/Projects/my-app my-gcp-project"
    return 1
  fi
  mkdir -p "$target_dir"
  local envrc="${target_dir%/}/.envrc"
  if [[ -e "$envrc" ]]; then
    echo "Refusing to overwrite existing ${envrc}. Add manually:"
    echo "  use gcloud_profile ${profile}${project:+ ${project}}"
    return 1
  fi
  if [[ -n "$project" ]]; then
    printf 'use gcloud_profile %s %s\n' "$profile" "$project" > "$envrc"
  else
    printf 'use gcloud_profile %s\n' "$profile" > "$envrc"
  fi
  if (( $+commands[direnv] )); then
    direnv allow "$target_dir"
  fi
  local mapped="${GCP_ACCOUNTS[$profile]:-}"
  if [[ -z "$mapped" && -n "${GCP_DEFAULT_DOMAIN:-}" ]]; then
    mapped="${profile}@${GCP_DEFAULT_DOMAIN}"
  fi
  echo "Configured ${envrc} -> profile '${profile}'${mapped:+ (${mapped})}${project:+, project '${project}'}."
  echo "Next: cd ${target_dir} && gcp-login"
}

# Login both gcloud CLI and ADC for the active profile.
# Usage: gcp-login [profile_or_email]
#   - No args: uses GCP_ACCOUNTS[$GCLOUD_PROFILE] if mapped
#   - Profile key: expands via GCP_ACCOUNTS or GCP_DEFAULT_DOMAIN
#   - Full email: passed verbatim
gcp-login() {
  local target="${1:-}"
  if [[ -z "$target" && -n "${GCLOUD_PROFILE:-}" ]]; then
    target="${GCP_ACCOUNTS[$GCLOUD_PROFILE]:-}"
  elif [[ -n "$target" && "$target" != *@* ]]; then
    if [[ -n "${GCP_ACCOUNTS[$target]:-}" ]]; then
      target="${GCP_ACCOUNTS[$target]}"
    elif [[ -n "${GCP_DEFAULT_DOMAIN:-}" ]]; then
      target="${target}@${GCP_DEFAULT_DOMAIN}"
    fi
  fi

  if [[ -z "${CLOUDSDK_CONFIG:-}" ]]; then
    echo "NOTE: No folder profile active — authenticating default ~/.config/gcloud"
  else
    echo "Authenticating profile '${GCLOUD_PROFILE:-${CLOUDSDK_CONFIG:t}}' (${CLOUDSDK_CONFIG})"
  fi
  [[ -n "$target" ]] && echo "Account: ${target}"

  local -a browser_args=()
  if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" || ( "$OSTYPE" == linux* && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ) ]]; then
    browser_args=(--no-launch-browser)
  fi

  local separate_adc=0
  local target_lower="${(L)target}"
  local prof_lower="${(L)GCLOUD_PROFILE:-}"
  local _pat="" _pat_lower="" _p=""

  for _pat in "${GCP_SEPARATE_ADC_PATTERNS[@]}"; do
    _pat_lower="${(L)_pat}"
    if [[ -n "$target_lower" && "$target_lower" == ${~_pat_lower} ]]; then
      separate_adc=1
      break
    fi
  done

  if (( ! separate_adc )) && [[ -n "$prof_lower" ]]; then
    for _p in "${GCP_SEPARATE_ADC_PROFILES[@]}"; do
      if [[ "$prof_lower" == "${(L)_p}" ]]; then
        separate_adc=1
        break
      fi
    done
  fi

  if (( separate_adc )); then
    gcloud auth login ${target:+"$target"} "${browser_args[@]}" || return $?
    local hint="${GCP_SEPARATE_ADC_HINT:-Minting Application Default Credentials separately}"
    echo "${hint}${target:+ — select ${target} in your browser}:"
    env -u GOOGLE_APPLICATION_CREDENTIALS gcloud auth application-default login "${browser_args[@]}"
  else
    env -u GOOGLE_APPLICATION_CREDENTIALS gcloud auth login ${target:+"$target"} --update-adc --add-quota-project-to-adc "${browser_args[@]}"
  fi
}

# Print active gcloud/ADC isolation state without echoing secrets.
gcp-whoami() {
  local adc_state="unset"
  local default_adc="${CLOUDSDK_CONFIG:-$HOME/.config/gcloud}/application_default_credentials.json"
  if [[ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]]; then
    if [[ -r "$GOOGLE_APPLICATION_CREDENTIALS" ]]; then
      adc_state="OK (${GOOGLE_APPLICATION_CREDENTIALS})"
    else
      adc_state="MISSING (${GOOGLE_APPLICATION_CREDENTIALS})"
    fi
  elif [[ -r "$default_adc" ]]; then
    adc_state="default (${default_adc})"
  fi
  echo "Profile:  ${GCLOUD_PROFILE:-<default>}"
  echo "Config:   ${CLOUDSDK_CONFIG:-$HOME/.config/gcloud}"
  echo "Project:  ${CLOUDSDK_CORE_PROJECT:-<from config>}${GOOGLE_CLOUD_PROJECT:+ (GOOGLE_CLOUD_PROJECT=${GOOGLE_CLOUD_PROJECT})}"
  echo "ADC:      ${adc_state}"
  gcloud config list --format='table[box](core.account,core.project,auth.impersonate_service_account)'
}
