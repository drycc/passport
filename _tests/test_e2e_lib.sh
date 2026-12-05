#!/usr/bin/env bash
# Unit tests for _tests/e2e_lib.sh.
#
# Runs with host bash only. It must not create a kind cluster or call real
# cluster tools: fake executables live in a temporary PATH directory and
# record their arguments for assertions.
#
# Asserts:
#   - require_cmd fails (non-zero, clear message) for a missing tool and
#     succeeds for present tools.
#   - e2e_cluster_name honors E2E_REUSE: prints the fixed dev name when
#     E2E_REUSE=1, otherwise drycc-passport-e2e-<pid>-<epoch>.
#   - cleanup deletes only the named cluster (never a blanket
#     `kind delete clusters`) and only $E2E_TMP; a KUBECONFIG inherited
#     from outside $E2E_TMP is never deleted; E2E_KEEP/E2E_REUSE
#     suppress the deletions they must suppress; the Mailpit port-forward
#     process is killed too.
#   - passport-e2e.sh --list matches the scenario registry for both
#     PROFILE=core and PROFILE=extended, and unknown scenarios fail.
#   - latest_upgrade_job picks the highest numeric revision suffix from
#     the component-labeled Job listing (fake kubectl, no cluster).
set -u

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LIB="$SCRIPT_DIR/e2e_lib.sh"

PASS=0
FAILED=0

check() {
  local desc=$1
  shift
  if "$@"; then
    printf 'ok - %s\n' "$desc"
    PASS=$((PASS + 1))
  else
    printf 'not ok - %s\n' "$desc" >&2
    FAILED=$((FAILED + 1))
  fi
}

TEST_TMP=$(mktemp -d "${TMPDIR:-/tmp}/passport-e2e-lib-test.XXXXXX")
cleanup_test_tmp() { rm -rf "$TEST_TMP"; }
trap cleanup_test_tmp EXIT

# Fake `kind` records every invocation so we can prove cleanup is surgical.
FAKE_BIN="$TEST_TMP/fakebin"
KIND_LOG="$TEST_TMP/kind.log"
mkdir -p "$FAKE_BIN"
cat > "$FAKE_BIN/kind" << EOF
#!/usr/bin/env bash
printf 'kind %s\n' "\$*" >> "$KIND_LOG"
EOF
chmod +x "$FAKE_BIN/kind"
export PATH="$FAKE_BIN:$PATH"

# Pin E2E_TMP so sourcing the library does not allocate its own directory.
export E2E_TMP="$TEST_TMP/e2e"
mkdir -p "$E2E_TMP/bin"

if [ ! -f "$LIB" ]; then
  printf 'not ok - %s exists\n' "$LIB" >&2
  exit 1
fi

# shellcheck source=/dev/null
source "$LIB"

# ---------------------------------------------------------------- require_cmd

require_cmd_present_ok() {
  require_cmd sh bash
}

require_cmd_missing_fails() {
  local out status
  out=$(
    E2E_TMP="$TEST_TMP/require-cmd" \
      bash -c "source '$LIB'; require_cmd no-such-tool-e2e-xyz" 2>&1
  )
  status=$?
  [ "$status" -ne 0 ] || return 1
  printf '%s' "$out" | grep -q 'no-such-tool-e2e-xyz' || return 1
}

check "require_cmd succeeds for present commands" require_cmd_present_ok
check "require_cmd exits non-zero naming the missing tool" require_cmd_missing_fails

# ------------------------------------------------------------ e2e_cluster_name

cluster_name_reuse() {
  local name
  name=$(E2E_REUSE=1 e2e_cluster_name)
  [ "$name" = "drycc-passport-e2e-dev" ]
}

cluster_name_fresh() {
  local name
  name=$(E2E_REUSE=0 e2e_cluster_name)
  case "$name" in
    drycc-passport-e2e-[0-9]*-[0-9]*) return 0 ;;
    *) return 1 ;;
  esac
}

check "e2e_cluster_name prints the fixed dev name when E2E_REUSE=1" cluster_name_reuse
check "e2e_cluster_name prints drycc-passport-e2e-<pid>-<epoch> otherwise" cluster_name_fresh

# -------------------------------------------------------------------- wait_for

wait_for_true_ok() {
  wait_for 0 true
}

wait_for_false_times_out() {
  ! wait_for 0 false
}

check "wait_for returns 0 when the command succeeds" wait_for_true_ok
check "wait_for returns 1 when the deadline passes" wait_for_false_times_out

# --------------------------------------------------------------------- cleanup

# cleanup must delete exactly one kind cluster, by name, and remove only
# $E2E_TMP. A decoy outside $E2E_TMP must survive.
cleanup_deletes_named_cluster_and_tmp_only() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-delete"
  mkdir -p "$dir/sub"
  local kc="$dir/kubeconfig"
  touch "$kc"
  local decoy="$TEST_TMP/decoy"
  mkdir -p "$decoy"
  touch "$decoy/keep"

  (
    CLUSTER=drycc-passport-e2e-4242-1700000000
    KUBECONFIG="$kc"
    E2E_TMP="$dir"
    E2E_REUSE=0
    E2E_KEEP=0
    cleanup
  )

  # Exactly one kind invocation, `delete cluster` with the explicit name.
  [ "$(wc -l < "$KIND_LOG")" -eq 1 ] || return 1
  grep -q '^kind delete cluster --name drycc-passport-e2e-4242-1700000000 --kubeconfig '"$dir"'/kubeconfig$' "$KIND_LOG" || return 1
  # Never the blanket multi-cluster form.
  grep -q 'delete clusters' "$KIND_LOG" && return 1
  grep -q -- '--all' "$KIND_LOG" && return 1
  # Only $E2E_TMP (including the kubeconfig inside it) was removed.
  [ ! -e "$dir" ] || return 1
  [ -e "$decoy/keep" ] || return 1
}

cleanup_keeps_cluster_and_tmp_when_e2e_keep() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-keep"
  mkdir -p "$dir"

  (
    CLUSTER=drycc-passport-e2e-keep
    KUBECONFIG=""
    E2E_TMP="$dir"
    E2E_REUSE=0
    E2E_KEEP=1
    cleanup
  )

  [ ! -s "$KIND_LOG" ] || return 1
  [ -d "$dir" ]
}

cleanup_reuse_keeps_cluster_deletes_tmp() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-reuse"
  mkdir -p "$dir"

  (
    # shellcheck disable=SC2034  # CLUSTER/KUBECONFIG/E2E_* are read by cleanup()
    CLUSTER=drycc-passport-e2e-dev
    # shellcheck disable=SC2034
    KUBECONFIG="$HOME/.cache/drycc-passport-e2e/kubeconfig-drycc-passport-e2e-dev"
    E2E_TMP="$dir"
    # shellcheck disable=SC2034
    E2E_REUSE=1
    # shellcheck disable=SC2034
    E2E_KEEP=0
    cleanup
  )

  [ ! -s "$KIND_LOG" ] || return 1
  [ ! -e "$dir" ]
}

check "cleanup deletes only the named cluster and \$E2E_TMP" \
  cleanup_deletes_named_cluster_and_tmp_only
check "cleanup keeps cluster and artifacts when E2E_KEEP=1" \
  cleanup_keeps_cluster_and_tmp_when_e2e_keep
check "cleanup keeps the cluster when E2E_REUSE=1" \
  cleanup_reuse_keeps_cluster_deletes_tmp

# cleanup must also kill the Mailpit port-forward. The fake forward is a
# child of the subshell so `wait` can reap it: SIGTERM gives exit 143.
cleanup_kills_mailpit_port_forward() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-mailpit"
  mkdir -p "$dir"
  (
    # shellcheck disable=SC2034  # CLUSTER/KUBECONFIG/E2E_* are read by cleanup()
    CLUSTER=drycc-passport-e2e-mailpit
    # shellcheck disable=SC2034
    KUBECONFIG=""
    E2E_TMP="$dir"
    # shellcheck disable=SC2034
    E2E_REUSE=0
    # shellcheck disable=SC2034
    E2E_KEEP=0
    sleep 5 &
    local pid=$!
    # shellcheck disable=SC2034  # read by cleanup()
    MAILPIT_PORT_FORWARD_PID=$pid
    cleanup
    wait "$pid" 2> /dev/null
    [ "$?" -eq 143 ]
  )
}

check "cleanup kills the Mailpit port-forward" \
  cleanup_kills_mailpit_port_forward

# cleanup must never delete an inherited KUBECONFIG: only a kubeconfig the
# harness created under $E2E_TMP may be removed. The fake kind binary keeps
# the cluster deletion observable without a real cluster.
cleanup_preserves_inherited_kubeconfig() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-inherited-tmp"
  local inherited_dir="$TEST_TMP/inherited"
  mkdir -p "$dir" "$inherited_dir"
  local kc="$inherited_dir/kubeconfig"
  printf 'inherited user kubeconfig\n' > "$kc"

  (
    # shellcheck disable=SC2034  # CLUSTER/KUBECONFIG/E2E_* are read by cleanup()
    CLUSTER=drycc-passport-e2e-inherited
    # shellcheck disable=SC2034
    KUBECONFIG="$kc"
    E2E_TMP="$dir"
    # shellcheck disable=SC2034
    E2E_REUSE=0
    # shellcheck disable=SC2034
    E2E_KEEP=0
    cleanup
  )

  # The inherited file survives with its content; only $E2E_TMP is removed.
  [ -f "$kc" ] || return 1
  grep -q 'inherited user kubeconfig' "$kc" || return 1
  [ ! -e "$dir" ] || return 1
  # The cluster deletion still targets exactly the named cluster.
  grep -q '^kind delete cluster --name drycc-passport-e2e-inherited ' "$KIND_LOG" || return 1
}

cleanup_removes_harness_kubeconfig_under_tmp() {
  : > "$KIND_LOG"
  local dir="$TEST_TMP/cleanup-harness-kc"
  mkdir -p "$dir"
  local kc="$dir/kubeconfig"
  touch "$kc"

  (
    # shellcheck disable=SC2034  # CLUSTER/KUBECONFIG/E2E_* are read by cleanup()
    CLUSTER=drycc-passport-e2e-harness-kc
    # shellcheck disable=SC2034
    KUBECONFIG="$kc"
    E2E_TMP="$dir"
    # shellcheck disable=SC2034
    E2E_REUSE=0
    # shellcheck disable=SC2034
    E2E_KEEP=0
    cleanup
  )

  # The harness-created kubeconfig (and its $E2E_TMP) is gone.
  [ ! -e "$kc" ] || return 1
  [ ! -e "$dir" ]
}

check "cleanup preserves an inherited KUBECONFIG outside \$E2E_TMP" \
  cleanup_preserves_inherited_kubeconfig
check "cleanup removes a harness kubeconfig under \$E2E_TMP" \
  cleanup_removes_harness_kubeconfig_under_tmp

# ------------------------------------------------------------- orchestrator

# The orchestrator must list the registered core scenarios, and must
# reject unknown scenario names with a non-zero exit. E2E_KEEP=1 avoids any
# cluster/artifact deletion while the traps run.
orchestrator_list_ok() {
  local out status
  out=$(E2E_KEEP=1 bash "$SCRIPT_DIR/passport-e2e.sh" --list 2> /dev/null)
  status=$?
  [ "$status" -eq 0 ] || return 1
  [ "$out" = $'install-migrate\nservice-token\nlogin-pkce\noidc\nrefresh-rotation\ntoken-redaction' ]
}

orchestrator_extended_list_ok() {
  local out status
  out=$(E2E_KEEP=1 PROFILE=extended bash "$SCRIPT_DIR/passport-e2e.sh" --list \
    2> /dev/null)
  status=$?
  [ "$status" -eq 0 ] || return 1
  [ "$out" = $'install-migrate\nservice-token\nlogin-pkce\noidc\nrefresh-rotation\ntoken-redaction\nrerender-idempotent\nupgrade-content-change\nadmin-credential\ncelery-messages\nregistration-activation\nfrontend-served' ]
}

orchestrator_unknown_scenario_fails() {
  local status
  E2E_KEEP=1 bash "$SCRIPT_DIR/passport-e2e.sh" --only does-not-exist \
    > /dev/null 2>&1
  status=$?
  [ "$status" -ne 0 ]
}

check "passport-e2e.sh --list exits 0 listing the core scenarios" \
  orchestrator_list_ok
check "passport-e2e.sh --list with PROFILE=extended appends the extended scenarios" \
  orchestrator_extended_list_ok
check "passport-e2e.sh fails for an unknown scenario" \
  orchestrator_unknown_scenario_fails

# ---------------------------------------------------------- latest_upgrade_job

# A fake kubectl serves the upgrade-Job listing; latest_upgrade_job must
# pick the highest numeric revision (10 > 9 > 2, never lexicographic) and
# print nothing when no Jobs exist.
make_fake_kubectl() {
  local dir=$1
  mkdir -p "$dir"
  cat > "$dir/kubectl" << 'EOF'
#!/usr/bin/env bash
if [ "$1" = "-n" ] && [ "$3" = "get" ] && [ "$4" = "jobs" ]; then
  if [ "${FAKE_NO_JOBS:-0}" != "1" ]; then
    printf 'drycc-passport-job-upgrade-9\ndrycc-passport-job-upgrade-10\ndrycc-passport-job-upgrade-2\n'
  fi
  exit 0
fi
exit 1
EOF
  chmod +x "$dir/kubectl"
}

latest_upgrade_job_picks_highest_revision() {
  local dir="$TEST_TMP/fake-kubectl-jobs" out
  make_fake_kubectl "$dir"
  out=$(PATH="$dir:$PATH" latest_upgrade_job)
  [ "$out" = "drycc-passport-job-upgrade-10" ]
}

latest_upgrade_job_empty_when_no_jobs() {
  local dir="$TEST_TMP/fake-kubectl-empty" out
  make_fake_kubectl "$dir"
  out=$(PATH="$dir:$PATH" FAKE_NO_JOBS=1 latest_upgrade_job)
  [ -z "$out" ]
}

check "latest_upgrade_job picks the highest numeric revision" \
  latest_upgrade_job_picks_highest_revision
check "latest_upgrade_job prints nothing when no Jobs exist" \
  latest_upgrade_job_empty_when_no_jobs

# ------------------------------------------------------------------- summary

printf '\n%d passed, %d failed\n' "$PASS" "$FAILED"
[ "$FAILED" -eq 0 ]
