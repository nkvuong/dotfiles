# shellcheck shell=bash
# Reusable direnv layout for isolated per-folder gcloud + ADC personas.
# Usage in any folder's .envrc:
#   use gcloud_profile dev my-gcp-project
#   use gcloud_profile staging my-staging-project
#   use gcloud_profile admin

use_gcloud_profile() {
  local profile="${1:-}"
  local project="${2:-}"
  if [[ -z "$profile" ]]; then
    log_error "use gcloud_profile: missing profile name (e.g. 'use gcloud_profile dev my-gcp-project')"
    return 1
  fi

  local config_dir="${HOME}/.config/gcloud-profiles/${profile}"
  if [[ ! -d "$config_dir" ]]; then
    mkdir -p "$config_dir"
    chmod 700 "$config_dir"
  fi

  export GCLOUD_PROFILE="$profile"
  export CLOUDSDK_CONFIG="$config_dir"
  export GOOGLE_APPLICATION_CREDENTIALS="${config_dir}/application_default_credentials.json"

  if [[ -n "$project" ]]; then
    export CLOUDSDK_CORE_PROJECT="$project"
    export CLOUDSDK_BILLING_QUOTA_PROJECT="$project"
    export GOOGLE_CLOUD_PROJECT="$project"
    export GOOGLE_CLOUD_QUOTA_PROJECT="$project"
  fi
}
