#!/usr/bin/env bash
# Shared helpers for the Passport E2E suite.
#
# This file is sourced by passport-e2e.sh. It intentionally does not enable
# `set -e`; the orchestrator owns shell options.

if [ -z "${E2E_TMP:-}" ]; then
  E2E_TMP=$(mktemp -d "${TMPDIR:-/tmp}/drycc-passport-e2e.XXXXXX")
fi
mkdir -p "$E2E_TMP/bin"

log() { printf '\033[32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33mWARN: %s\033[0m\n' "$*" >&2; }
fail() {
  printf '\033[31mFAIL: %s\033[0m\n' "$*" >&2
  dump_diagnostics
  exit 1
}

require_cmd() {
  local name
  for name in "$@"; do
    if ! command -v "$name" > /dev/null 2>&1; then
      fail "required command not found: $name"
    fi
  done
}

# wait_for <timeout-seconds> <command...>
wait_for() {
  local timeout=$1
  shift
  local deadline=$((SECONDS + timeout))
  until "$@"; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      return 1
    fi
    sleep 2
  done
}

# e2e_cluster_name: fixed name for reuse runs, unique per-invocation otherwise.
e2e_cluster_name() {
  if [ "${E2E_REUSE:-0}" = "1" ]; then
    printf 'drycc-passport-e2e-dev\n'
  else
    printf 'drycc-passport-e2e-%s-%s\n' "$$" "$(date +%s)"
  fi
}

# Tool and fixture versions. KIND_VERSION is used only when kind is absent;
# the host kind is authoritative (Controller/Database convention). Keep the
# fixture images in sync with _tests/deps.yaml.
KIND_VERSION=${KIND_VERSION:-v0.32.0}
E2E_POSTGRES_IMAGE="docker.io/library/postgres:17-alpine"
E2E_VALKEY_IMAGE="docker.io/valkey/valkey:8-alpine"
E2E_MAILPIT_IMAGE="docker.io/axllent/mailpit:v1.34.1"

# Container runtime kind talks to; mirrors the orchestrator's provider choice.
container_runtime() {
  if [ -n "${KIND_EXPERIMENTAL_PROVIDER:-}" ]; then
    printf '%s\n' "$KIND_EXPERIMENTAL_PROVIDER"
  elif command -v docker > /dev/null 2>&1; then
    printf 'docker\n'
  else
    printf 'podman\n'
  fi
}

# kind_load_retry <archive>: bounded retries; image loading is a common
# kind flake point.
kind_load_retry() {
  local archive=$1
  local attempt
  for attempt in 1 2 3; do
    if kind load image-archive "$archive" --name "$CLUSTER"; then
      return 0
    fi
    warn "kind load failed, retry $attempt/3"
    sleep 3
  done
  return 1
}

setup_kind() {
  if ! command -v kind > /dev/null 2>&1; then
    log "install kind $KIND_VERSION"
    curl -fsSL --retry 3 -o "$E2E_TMP/bin/kind" \
      "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-amd64"
    chmod +x "$E2E_TMP/bin/kind"
  fi
  # Preflight: record the tools. Install KIND_VERSION only when kind is
  # absent; otherwise use the host kind and record its version. Helm v3 and
  # v4 both run the suite.
  local kind_actual helm_actual
  kind_actual=$(kind version 2> /dev/null | awk '{print $2}')
  helm_actual=$(helm version --short 2> /dev/null)
  log "preflight: kind=${kind_actual:-unknown} helm=${helm_actual:-unknown}"
  case "$helm_actual" in
    v3.* | v4.*) ;;
    *) fail "helm v3 or v4 required, found ${helm_actual:-unknown}" ;;
  esac
  if [ "${E2E_REUSE:-0}" = "1" ] && kind get clusters 2> /dev/null | grep -qx "$CLUSTER"; then
    log "reuse kind cluster $CLUSTER"
    return
  fi
  log "create kind cluster $CLUSTER"
  log "runner: cpus=$(nproc 2>/dev/null || echo unknown) mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo unknown)"
  local config="$E2E_TMP/kind-$CLUSTER.yaml"
  cat > "$config" << EOF
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
- role: control-plane
EOF
  kind create cluster --name "$CLUSTER" --config "$config" --kubeconfig "$KUBECONFIG" \
    || fail "kind cluster creation failed; check the runner CPU/memory/disk"
  kubectl wait --for=condition=Ready nodes --all --timeout=180s
}

preload_images() {
  local images=(
    "$DEV_REGISTRY/drycc/python-dev:latest"
    "$E2E_POSTGRES_IMAGE"
    "$E2E_VALKEY_IMAGE"
    "$E2E_MAILPIT_IMAGE"
  )
  local image archive
  for image in "${images[@]}"; do
    podman image exists "$image" || podman pull "$image"
    archive="$E2E_TMP/$(echo "$image" | tr '/:' '__').tar"
    podman save --format docker-archive -o "$archive" "$image" > /dev/null
    kind_load_retry "$archive" || fail "kind load failed for $image"
    rm -f "$archive"
  done
}

# assert_node_images: every required repository:tag must be visible to the
# node's container runtime before installing, so pods never need registry
# access.
assert_node_images() {
  local runtime node listing
  runtime=$(container_runtime)
  node=$(kind get nodes --name "$CLUSTER" | head -n 1)
  [ -n "$node" ] || fail "no kind node found for cluster $CLUSTER"
  listing=$("$runtime" exec "$node" crictl images 2> /dev/null) \
    || fail "crictl images failed on $node"
  local images=(
    "$DEV_REGISTRY/drycc/passport:$VERSION"
    "$DEV_REGISTRY/drycc/python-dev:latest"
    "$E2E_POSTGRES_IMAGE"
    "$E2E_VALKEY_IMAGE"
    "$E2E_MAILPIT_IMAGE"
  )
  local image repo tag
  for image in "${images[@]}"; do
    repo=${image%:*}
    tag=${image##*:}
    if ! printf '%s\n' "$listing" \
      | awk -v r="$repo" -v t="$tag" '$1==r && $2==t {found=1} END {exit !found}'; then
      fail "required image not present in kind node: $image"
    fi
    log "node image present: $image"
  done
}

build_and_load() {
  # shellcheck disable=SC2153  # VERSION/DEV_REGISTRY are exported by passport-e2e.sh
  local image="$DEV_REGISTRY/drycc/passport:$VERSION"
  local archive="$E2E_TMP/passport-image-$CLUSTER.tar"
  log "build passport image $image"
  DRYCC_REGISTRY="$DEV_REGISTRY" VERSION="$VERSION" make -C "$REPO_ROOT" podman-build
  podman save --format docker-archive -o "$archive" "$image" > /dev/null
  kind_load_retry "$archive" || fail "kind load failed for $image"
  rm -f "$archive"
  preload_images
  assert_node_images
}

install_deps() {
  log "install PostgreSQL, Valkey, and Mailpit fixtures"
  kubectl create namespace drycc --dry-run=client -o yaml | kubectl apply -f -
  kubectl apply -f "$SCRIPT_DIR/deps.yaml"
  kubectl -n drycc rollout status deployment/postgres --timeout=180s
  kubectl -n drycc rollout status deployment/valkey --timeout=180s
  kubectl -n drycc rollout status deployment/mailpit --timeout=180s
}

install_passport() {
  # E2E_IMAGE_TAG defaults to VERSION; overriding it with a tag that was
  # never loaded exercises the install failure path.
  local tag=${E2E_IMAGE_TAG:-$VERSION}
  log "install Passport chart (imageTag=$tag)"
  helm dependency build "$REPO_ROOT/charts/passport" > /dev/null
  # The upgrade Job name carries .Release.Revision, so every install or
  # upgrade creates a fresh Job; no immutable-template cleanup is needed.
  helm upgrade --install passport "$REPO_ROOT/charts/passport" \
    --namespace drycc --create-namespace \
    -f "$SCRIPT_DIR/values.yaml" \
    --set imageRegistry="$DEV_REGISTRY" --set imageOrg=drycc \
    --set imageTag="$tag" \
    --wait --timeout 600s
}

# secret_value <key>: decode one passport-creds key; never print the value.
secret_value() {
  kubectl -n drycc get secret passport-creds \
    -o "jsonpath={.data.$1}" | base64 -d
}

# latest_upgrade_job: name of the newest upgrade Job, discovered by its
# stable component label and the numeric release-revision suffix (never
# lexicographic: revision 10 is newer than revision 9).
latest_upgrade_job() {
  local names name best="" best_rev=-1 rev
  names=$(kubectl -n drycc get jobs -l component=drycc-passport-job-upgrade \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}')
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    rev=${name##*-}
    case "$rev" in '' | *[!0-9]*) continue ;; esac
    if [ "$rev" -gt "$best_rev" ]; then
      best=$name
      best_rev=$rev
    fi
  done <<< "$names"
  printf '%s\n' "$best"
}

# helm_release_revision: current revision of the passport release.
helm_release_revision() {
  helm history passport --namespace drycc -o json \
    | python3 -c 'import json, sys; print(max(r["revision"] for r in json.load(sys.stdin)))'
}

# helm_upgrade [extra helm args...]: upgrade with the install values plus
# any extra args (e.g. -f values-upgrade.yaml), same image coordinates.
helm_upgrade() {
  log "upgrade Passport chart (extra args: $*)"
  helm upgrade passport "$REPO_ROOT/charts/passport" \
    --namespace drycc \
    -f "$SCRIPT_DIR/values.yaml" \
    --set imageRegistry="$DEV_REGISTRY" --set imageOrg=drycc \
    --set imageTag="${E2E_IMAGE_TAG:-$VERSION}" \
    --wait --timeout 10m "$@"
}

wait_for_job_and_deployments() {
  local job=$1
  log "wait for upgrade Job $job and Passport deployments"
  kubectl -n drycc wait --for=condition=complete "job/$job" --timeout=300s
  kubectl -n drycc rollout status deployment/drycc-passport-api --timeout=300s
  kubectl -n drycc rollout status deployment/drycc-passport-celery --timeout=300s
}

wait_for_install() {
  local job
  job=$(latest_upgrade_job)
  [ -n "$job" ] || fail "no upgrade Job found after install"
  wait_for_job_and_deployments "$job"
}

# wait_for_revision <revision>: wait for that release revision's upgrade
# Job to complete and both Passport deployments to roll out.
wait_for_revision() {
  wait_for_job_and_deployments "drycc-passport-job-upgrade-$1"
}

# render_passport <output-file>: helm template with the install values.
render_passport() {
  helm template passport "$REPO_ROOT/charts/passport" \
    --namespace drycc \
    -f "$SCRIPT_DIR/values.yaml" \
    --set imageRegistry="$DEV_REGISTRY" --set imageOrg=drycc \
    --set imageTag="${E2E_IMAGE_TAG:-$VERSION}" > "$1"
}

# rerender_diff: render twice, strip the passport-creds Secret (the chart
# regenerates its random values and the OIDC RSA key on every render), and
# require the remaining manifests to be byte-identical.
rerender_diff() {
  log "render the chart twice and diff (passport-creds Secret excluded)"
  local a="$E2E_TMP/render-a.yaml" b="$E2E_TMP/render-b.yaml"
  render_passport "$a"
  render_passport "$b"
  python3 "$SCRIPT_DIR/e2e_client.py" strip-secret passport-creds \
    < "$a" > "$a.stripped"
  python3 "$SCRIPT_DIR/e2e_client.py" strip-secret passport-creds \
    < "$b" > "$b.stripped"
  if ! diff -u "$a.stripped" "$b.stripped" > "$E2E_TMP/render.diff"; then
    cat "$E2E_TMP/render.diff" >&2
    fail "chart re-render is not idempotent outside passport-creds"
  fi
  log "re-render identical outside passport-creds"
}

start_port_forward() {
  log "port-forward Passport API"
  kubectl -n drycc port-forward service/drycc-passport 18080:80 > /dev/null 2>&1 &
  PORT_FORWARD_PID=$!
  export PASSPORT_URL=${PASSPORT_URL:-http://127.0.0.1:18080}
  export PASSPORT_INTERNAL_URL=${PASSPORT_INTERNAL_URL:-http://drycc-passport.drycc.svc}
  # PLATFORM_DOMAIN=example.test makes Django accept only *.example.test
  # hosts, so port-forward requests must carry this Host header.
  export PASSPORT_HOST_HEADER=${PASSPORT_HOST_HEADER:-drycc.example.test}
  if ! wait_for 60 curl -fsS -H "Host: $PASSPORT_HOST_HEADER" \
    "$PASSPORT_URL/healthz" > /dev/null; then
    fail "Passport API did not become reachable at $PASSPORT_URL"
  fi
}

# restart_port_forward: re-establish the API port-forward after a rollout.
# `kubectl port-forward service/...` binds to one backend Pod chosen at
# startup; when a rollout terminates that Pod the forward dies, so scenarios
# that upgrade the chart must reconnect before asserting against the API.
restart_port_forward() {
  if [ -n "${PORT_FORWARD_PID:-}" ]; then
    kill "$PORT_FORWARD_PID" 2> /dev/null
    wait "$PORT_FORWARD_PID" 2> /dev/null || true
    PORT_FORWARD_PID=
  fi
  start_port_forward
}

# start_mailpit_port_forward: expose the Mailpit HTTP API for the mail
# scenarios only. Idempotent: a live forward from an earlier scenario is
# reused; cleanup kills it at exit.
start_mailpit_port_forward() {
  if [ -n "${MAILPIT_PORT_FORWARD_PID:-}" ] \
    && kill -0 "$MAILPIT_PORT_FORWARD_PID" 2> /dev/null; then
    return 0
  fi
  log "port-forward Mailpit API"
  kubectl -n drycc port-forward service/mailpit 18025:8025 > /dev/null 2>&1 &
  MAILPIT_PORT_FORWARD_PID=$!
  export MAILPIT_URL=${MAILPIT_URL:-http://127.0.0.1:18025}
  if ! wait_for 60 curl -fsS "$MAILPIT_URL/api/v1/messages" > /dev/null; then
    fail "Mailpit API did not become reachable at $MAILPIT_URL"
  fi
}

prepare_environment() {
  require_cmd podman kubectl helm git curl python3
  setup_kind
  build_and_load
  install_deps
  install_passport
  wait_for_install
}

prepare_test_access() {
  start_port_forward
  PASSPORT_ADMIN_USER=$(secret_value admin-username)
  PASSPORT_ADMIN_PASSWORD=$(secret_value admin-password)
  export PASSPORT_ADMIN_USER PASSPORT_ADMIN_PASSWORD
  if [ -z "$PASSPORT_ADMIN_USER" ] || [ -z "$PASSPORT_ADMIN_PASSWORD" ]; then
    fail "passport-creds is missing admin credentials"
  fi
  # Presence and lengths only; never print secret values.
  log "admin credentials loaded (user length=${#PASSPORT_ADMIN_USER}, password length=${#PASSPORT_ADMIN_PASSWORD})"
}

dump_diagnostics() {
  trap - ERR
  set +e
  local dir="$E2E_TMP/diagnostics"
  mkdir -p "$dir"
  printf '\n===== diagnostics (%s) =====\n' "$dir" >&2
  if [ -n "${CLUSTER:-}" ] && command -v kubectl > /dev/null 2>&1 \
    && [ -f "${KUBECONFIG:-}" ]; then
    kubectl get all -A > "$dir/all.txt" 2>&1
    kubectl -n drycc get pods -o wide > "$dir/pods.txt" 2>&1
    kubectl -n drycc get events --sort-by=.lastTimestamp > "$dir/events.txt" 2>&1
    local job
    job=$(latest_upgrade_job)
    if [ -n "$job" ]; then
      kubectl -n drycc describe job "$job" > "$dir/upgrade-job.txt" 2>&1
      kubectl -n drycc logs "job/$job" \
        --all-containers --tail=300 > "$dir/upgrade-job.log" 2>&1
    fi
    kubectl -n drycc logs deployment/drycc-passport-api \
      --all-containers --tail=300 > "$dir/api.log" 2>&1
    kubectl -n drycc logs deployment/drycc-passport-celery \
      --all-containers --tail=300 > "$dir/celery.log" 2>&1
    kubectl -n drycc logs deployment/mailpit \
      --tail=100 > "$dir/mailpit.log" 2>&1
    # Secret key names and base64 lengths only; never values.
    # shellcheck disable=SC2016  # go-template expressions must not expand in the shell
    kubectl -n drycc get secret passport-creds \
      -o go-template='{{range $k, $v := .data}}{{$k}} base64-length={{len $v}}{{"\n"}}{{end}}' \
      > "$dir/secret-keys.txt" 2>&1
    tail -n 20 "$dir/all.txt" >&2
    tail -n 20 "$dir/api.log" >&2
    cat "$dir/secret-keys.txt" >&2
  fi
}

cleanup() {
  set +e
  if [ -n "${PORT_FORWARD_PID:-}" ]; then
    kill "$PORT_FORWARD_PID" 2> /dev/null
    PORT_FORWARD_PID=
  fi
  if [ -n "${MAILPIT_PORT_FORWARD_PID:-}" ]; then
    kill "$MAILPIT_PORT_FORWARD_PID" 2> /dev/null
    MAILPIT_PORT_FORWARD_PID=
  fi
  if [ "${E2E_KEEP:-0}" != "1" ] && [ "${E2E_REUSE:-0}" != "1" ] && [ -n "${CLUSTER:-}" ]; then
    # Delete only the cluster this run created; never `kind delete clusters`.
    kind delete cluster --name "$CLUSTER" --kubeconfig "${KUBECONFIG:-}" 2> /dev/null
    # Remove only a kubeconfig this harness created under $E2E_TMP; an
    # inherited KUBECONFIG belongs to the developer and must survive.
    case "${KUBECONFIG:-}" in
      "$E2E_TMP"/*) rm -f "$KUBECONFIG" ;;
    esac
  fi
  if [ "${E2E_KEEP:-0}" != "1" ] && [ -n "${E2E_TMP:-}" ]; then
    rm -rf "$E2E_TMP"
  fi
}
