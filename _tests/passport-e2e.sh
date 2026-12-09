#!/usr/bin/env bash
# Passport component E2E orchestrator (kind).
#
# Usage:
#   _tests/passport-e2e.sh --list
#   _tests/passport-e2e.sh [--only <scenario>]
#
# Environment:
#   PROFILE=core|extended  scenario profile (default: core)
#   E2E_REUSE=1            reuse a fixed kind cluster for development
#   E2E_KEEP=1             keep the cluster and artifacts when the run fails
#   E2E_ONLY=<scenario>    run one scenario
#   CODENAME, DEV_REGISTRY, VERSION
#                          image build coordinates (see _tests/README.md)
#
# Scenario names use hyphens everywhere the user sees them; they map to
# scenario_<underscored> shell functions below.
set -Eeuo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
# shellcheck source=/dev/null
source "$SCRIPT_DIR/e2e_lib.sh"

PROFILE=${PROFILE:-core}
E2E_REUSE=${E2E_REUSE:-0}
E2E_KEEP=${E2E_KEEP:-0}
E2E_ONLY=${E2E_ONLY:-}
: "${DEV_REGISTRY:?DEV_REGISTRY must be set by Woodpecker; no default is allowed}"
: "${CODENAME:?CODENAME must be set by Woodpecker; no default is allowed}"
VERSION=${VERSION:-git-$(git -C "$REPO_ROOT" rev-parse --short HEAD 2> /dev/null || echo local)}
export DEV_REGISTRY CODENAME VERSION
export PROFILE E2E_REUSE E2E_KEEP E2E_ONLY

CLUSTER=${CLUSTER:-$(e2e_cluster_name)}
if [ "$E2E_REUSE" = "1" ]; then
  mkdir -p "$HOME/.cache/drycc-passport-e2e"
  export KUBECONFIG=${KUBECONFIG:-$HOME/.cache/drycc-passport-e2e/kubeconfig-$CLUSTER}
else
  export KUBECONFIG=${KUBECONFIG:-$E2E_TMP/kubeconfig}
fi
export CLUSTER KUBECONFIG
export PATH="$E2E_TMP/bin:$PATH"
if ! command -v docker > /dev/null 2>&1 && command -v podman > /dev/null 2>&1; then
  export KIND_EXPERIMENTAL_PROVIDER=podman
fi

# Scenario registry. Scenario names map to scenario_<name> functions below;
# the bodies own helm lifecycle steps and call e2e_client.py for assertions.
CORE_SCENARIOS=(install-migrate service-token login-pkce oidc refresh-rotation
                token-redaction)
EXTENDED_SCENARIOS=(rerender-idempotent upgrade-content-change admin-credential
                    celery-messages registration-activation frontend-served)

scenario_install_migrate() {
  python3 "$SCRIPT_DIR/e2e_client.py" install-migrate
}

scenario_service_token() {
  python3 "$SCRIPT_DIR/e2e_client.py" service-token
}

scenario_login_pkce() {
  python3 "$SCRIPT_DIR/e2e_client.py" login-pkce
}

scenario_oidc() {
  python3 "$SCRIPT_DIR/e2e_client.py" oidc
}

scenario_refresh_rotation() {
  python3 "$SCRIPT_DIR/e2e_client.py" refresh-rotation
}

scenario_token_redaction() {
  python3 "$SCRIPT_DIR/e2e_client.py" token-redaction
}

scenario_rerender_idempotent() {
  rerender_diff
  helm_upgrade
  wait_for_revision "$(helm_release_revision)"
  restart_port_forward
  python3 "$SCRIPT_DIR/e2e_client.py" rerender-idempotent
}

scenario_upgrade_content_change() {
  local install_job
  install_job=$(latest_upgrade_job)
  [ -n "$install_job" ] || fail "no install upgrade Job found"
  helm_upgrade -f "$SCRIPT_DIR/values-upgrade.yaml"
  wait_for_revision "$(helm_release_revision)"
  restart_port_forward
  E2E_INSTALL_JOB="$install_job" \
    python3 "$SCRIPT_DIR/e2e_client.py" upgrade-content-change
}

scenario_admin_credential() {
  local before after
  before=$(secret_value admin-password)
  [ -n "$before" ] || fail "admin-password missing before upgrade"
  helm_upgrade -f "$SCRIPT_DIR/values-upgrade.yaml"
  wait_for_revision "$(helm_release_revision)"
  restart_port_forward
  after=$(secret_value admin-password)
  if [ "$before" != "$after" ]; then
    fail "admin-password changed across the upgrade"
  fi
  log "admin-password unchanged across upgrade (length=${#after})"
  PASSPORT_ADMIN_PASSWORD="$after" \
    python3 "$SCRIPT_DIR/e2e_client.py" admin-credential
}

scenario_celery_messages() {
  start_mailpit_port_forward
  python3 "$SCRIPT_DIR/e2e_client.py" celery-messages
}

scenario_registration_activation() {
  start_mailpit_port_forward
  python3 "$SCRIPT_DIR/e2e_client.py" registration-activation
}

scenario_frontend_served() {
  python3 "$SCRIPT_DIR/e2e_client.py" frontend-served
}

selected_scenarios() {
  local all=("${CORE_SCENARIOS[@]+"${CORE_SCENARIOS[@]}"}")
  if [ "$PROFILE" = "extended" ]; then
    all+=("${EXTENDED_SCENARIOS[@]+"${EXTENDED_SCENARIOS[@]}"}")
  fi
  if [ -n "$E2E_ONLY" ]; then
    printf '%s\n' "$E2E_ONLY"
    return
  fi
  printf '%s\n' "${all[@]+"${all[@]}"}"
}

run_scenario() {
  local name=$1
  local function_name="scenario_${name//-/_}"
  if ! declare -F "$function_name" > /dev/null; then
    fail "unknown scenario: $name"
  fi
  log "scenario $name"
  "$function_name"
  log "PASS $name"
}

main() {
  if [ "${1:-}" = "--list" ]; then
    selected_scenarios
    return
  fi
  if [ "${1:-}" = "--only" ]; then
    E2E_ONLY=${2:?scenario name required}
    export E2E_ONLY
  fi

  trap cleanup EXIT
  # dump_diagnostics disables errexit while collecting; exit immediately so
  # a failing command cannot let the run continue past the first failure.
  trap 'dump_diagnostics; exit 1' ERR

  local scenario
  while IFS= read -r scenario; do
    [ -n "$scenario" ] || continue
    if ! declare -F "scenario_${scenario//-/_}" > /dev/null; then
      fail "unknown scenario: $scenario"
    fi
  done < <(selected_scenarios)

  prepare_environment
  prepare_test_access

  while IFS= read -r scenario; do
    [ -n "$scenario" ] || continue
    run_scenario "$scenario"
  done < <(selected_scenarios)
}

main "$@"
