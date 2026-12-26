# Passport E2E suite

Kind-based end-to-end tests for the Passport component. The orchestrator
creates a kind cluster, installs the chart from this repository, and runs
scenarios against the deployed service.

## Layout

| File | Purpose |
| --- | --- |
| `passport-e2e.sh` | Orchestrator: cluster lifecycle, scenario registry and selection |
| `e2e_lib.sh` | Shared helpers: logging, `require_cmd`, `wait_for`, cluster naming, kind/image/install helpers, diagnostics, cleanup |
| `test_e2e_lib.sh` | Host-bash unit test for the harness itself (fake binaries, no cluster) |
| `e2e_client.py` | Stdlib-only Python client driving scenario assertions |
| `deps.yaml` | PostgreSQL, Valkey, and Mailpit fixtures (namespace `drycc`) |
| `values.yaml` | External-dependency chart values, the full `initApplications` seed, and the install-time `environment` (Mailpit SMTP, registration enabled) |
| `values-upgrade.yaml` | Upgrade values: explicit `DRYCC_DEBUG=False` plus the `e2e-upgrade` application; dependency URLs unchanged |

## Prerequisites

- Linux host with bash 4.4+
- `podman` (or `docker`) and `kind`; `kind` is downloaded into the run's
  temporary `PATH` directory if not already installed
- `kubectl`, `helm`, `git`, `curl`, `python3`
- Enough CPU/memory/disk on the runner for one kind control-plane node
- Network access to `$DEV_REGISTRY` for base images; `DEV_REGISTRY` and
  `CODENAME` are required and injected by Woodpecker secrets (no defaults)

Tool versions:

- kind: the host-provided version is authoritative and recorded;
  `KIND_VERSION` (default `v0.32.0`) is installed only when `kind` is absent
- helm v3 or v4 (asserted at preflight)
- PostgreSQL `docker.io/library/postgres:17-alpine`, Valkey
  `docker.io/valkey/valkey:8-alpine`, and Mailpit
  `docker.io/axllent/mailpit:v1.34.1` (`deps.yaml`, preloaded into the node)
- `python-dev:latest` and the built `passport:$VERSION` image are preloaded;
  after loading, every required `repository:tag` is asserted with `crictl
  images` inside the run's control-plane container

Run the harness unit test any time; it never creates a cluster:

```bash
bash _tests/test_e2e_lib.sh
```

## Running

```bash
make test-e2e            # core profile
make test-e2e-extended   # core + extended profiles
_tests/passport-e2e.sh --list              # list scenarios for the selected PROFILE
_tests/passport-e2e.sh --only install-migrate
```

## CI

`.woodpecker/e2e-linux.yml` runs the suite on a dedicated `type: e2e` agent
pool (nested kind needs its own runner; do not share it with
`build-linux`/`chart`). The pipeline `depends_on: test-linux`, so the unit
matrix is the prerequisite.

| Step | Command | Events |
| --- | --- | --- |
| `e2e-smoke` | `PROFILE=core _tests/passport-e2e.sh` | `pull_request`, `push`, `tag`, `cron` |
| `e2e-extended` | `PROFILE=extended _tests/passport-e2e.sh` | `push`, `tag`, `cron` |

The pipeline only consumes the existing `codename` and `dev_registry`
secrets (`CODENAME`, `DEV_REGISTRY`); it holds no publish credentials.
Publication is gated on the suite: `build-linux.yml` declares
`depends_on: [test-linux, e2e-linux]`, so an image is only published after
the e2e run passes. `test-linux.yml` also runs on `pull_request` to give the
PR gate its unit prerequisite.

Every CI run gets a fresh kind cluster, so `install-migrate` always performs
a clean install. When developing with `E2E_REUSE=1`, changing the image tag
or the chart values requires reinstalling the chart so the upgrade Job is
re-created and re-run — see "Reinstalling after an image tag or values
change" below. Never apply tag or values changes to a reused cluster by any
other means.

## Environment switches

| Variable | Meaning |
| --- | --- |
| `PROFILE` | `core` (default) or `extended`; `extended` also runs the extended scenarios |
| `E2E_REUSE=1` | Reuse the fixed cluster `drycc-passport-e2e-dev` across runs (development only; its kubeconfig lives in `~/.cache/drycc-passport-e2e/`). Never combine with CI. |
| `E2E_KEEP=1` | On failure, keep the kind cluster and all artifacts for inspection; otherwise `cleanup` deletes exactly the one cluster this run created (never other clusters) and the temporary directory. |
| `E2E_ONLY` | Run a single scenario, e.g. `E2E_ONLY=install-migrate`. Scenario names use hyphens on the command line and in `E2E_ONLY`; the orchestrator maps them to `scenario_*` shell functions. |
| `DEV_REGISTRY` | Image registry for built/pulled images (required, Woodpecker-injected; no default) |
| `CODENAME` | Debian codename for the dev images (required, Woodpecker-injected; no default) |
| `VERSION` | Image tag (default `git-<short-sha>`) |
| `KIND_VERSION` | Version to install when `kind` is absent (default `v0.32.0`); the host kind is used as-is and recorded. |
| `E2E_IMAGE_TAG` | Overrides the chart `imageTag` at install time (defaults to `VERSION`). Point it at a tag that was never loaded to exercise the install failure path. |

## Scenarios

Core profile: `install-migrate`, `service-token`, `login-pkce`, `oidc`,
`refresh-rotation`, `token-redaction`. `install-migrate` builds and loads
images, installs the fixtures and the chart, waits for the upgrade Job and
the API/Celery Deployments, then asserts health endpoints, the
`passport-creds` OIDC key (length only), the seeded admin user, and the
exact `initApplications` rows in PostgreSQL.

Extended profile (adds to core):

- `rerender-idempotent` — renders the chart twice with the install values,
  strips the `passport-creds` Secret document (its random values and the
  OIDC RSA key regenerate on every render), and requires the rest to be
  byte-identical; then runs `helm upgrade` with unchanged values and
  asserts the new revision's Job completes and the Deployments stay
  healthy.
- `upgrade-content-change` — applies `values-upgrade.yaml` (explicit
  `DRYCC_DEBUG=False`, added `e2e-upgrade` application, same dependency
  URLs) and asserts the new revision's Job name differs from the install
  Job and completes, the API rolls with no failed Pods, and the added
  application exists in PostgreSQL.
- `admin-credential` — reads `admin-password` from `passport-creds` before
  and after a `values-upgrade.yaml` upgrade, asserts equality, and logs in
  with it (an authenticated `GET /user/tokens` proves the session).
- `celery-messages` — requests a `passport:message` client-credentials
  token for the `e2e-service` application, `POST /messages/` (201), and
  asserts `GET /messages/` is 405 (POST-only service contract). The
  `Message` post_save signal enqueues `send_notification`; the admin user
  has no `MessagePreference`, so the Celery worker sends email through
  `EMAIL_HOST` (Mailpit). The scenario polls Mailpit's
  `GET /api/v1/messages` with a bounded timeout and asserts the
  notification arrives addressed to the message user.
- `registration-activation` — `POST /user/registration/` with `username`,
  `email`, `password1`, `password2`, and the scraped CSRF token. The user
  is created inactive and an activation email is sent; the scenario polls
  Mailpit, extracts the activation URL from the text body, and replays
  its path against the API port-forward with the platform `Host` header
  (the email host does not carry the forward's port). It then asserts the
  user is active and logs in with the new credentials.
- `frontend-served` — `GET /` returns the built HTML shell (200); a
  referenced hashed `/assets/...` file is fetched with the same `Host`
  header and must return 200 with a non-empty body.

Scenarios share one cluster per orchestrator run; the cluster is only
reinstalled when the image tag changes.

The client talks to the API through `kubectl port-forward` on
`http://127.0.0.1:18080` and sends `Host: drycc.example.test`, because the
chart's `PLATFORM_DOMAIN=example.test` restricts Django's `ALLOWED_HOSTS`.
The forward binds to a single API Pod, so the upgrade scenarios re-establish
it (`restart_port_forward`) after each rollout.

The mail scenarios (`celery-messages`, `registration-activation`) also
start a Mailpit port-forward on `http://127.0.0.1:18025`
(`start_mailpit_port_forward`, reused if already live); `cleanup` kills it
at exit. Mailpit's SMTP listener (`mailpit.drycc.svc:1025`) is wired
through the base `values.yaml` `environment` (`EMAIL_HOST`, `EMAIL_PORT`,
`EMAIL_USE_TLS=false`, `DEFAULT_FROM_EMAIL`), so both the API (activation
emails) and the Celery worker (message notifications) deliver into it.
`REGISTRATION_ENABLED=true` enables the registration flow. Mail contents
are never printed wholesale; the client logs only message IDs, subjects,
and lengths.

## Failure artifacts

When a scenario fails, diagnostics are collected under `$E2E_TMP/diagnostics`
(`E2E_TMP` is a fresh `mktemp -d` per run; its path is printed by the
harness): cluster-wide objects, pods, events, the upgrade Job description
and logs, API, Celery, and Mailpit logs, and `passport-creds` key names
with base64 lengths — never secret values. The directory is removed at
exit unless `E2E_KEEP=1`; only a kubeconfig under `$E2E_TMP` is removed
with it, and a `KUBECONFIG` inherited from the environment is never
deleted. Authorize redirect Locations in failure messages are printed
with credential parameters (`code`, `access_token`, `refresh_token`,
`id_token`) redacted. With `E2E_KEEP=1` the cluster, kubeconfig, and
artifacts remain for manual inspection — delete the cluster afterwards
with `kind delete cluster --name <cluster>`.

## Reinstalling after an image tag or values change

The Passport chart's upgrade Job is named
`drycc-passport-job-upgrade-<release revision>` and carries the stable
label `component=drycc-passport-job-upgrade`. Every `helm upgrade` bumps
the release revision, so each upgrade creates a fresh Job that re-runs
migrations; no manual Job deletion is needed (a fixed-name completed Job
could never re-run, and its Pod template is immutable). The harness
discovers the latest Job by label and numeric revision suffix. To inspect
the Jobs on a reused cluster (`E2E_REUSE=1`):

```bash
kubectl -n drycc get jobs -l component=drycc-passport-job-upgrade
```

## Verification record

Full local verification on 2026-12-06 at commit `994db99`
(branch `feat/passport-e2e`), on a 16-CPU / ~61 GiB Linux runner:

- kind `v0.32.0`, node image `kindest/node:v1.36.1` (Kubernetes v1.36.1)
- helm `v4.2.0`, kubectl client `v1.36.1`, podman `5.8.1`
- Images preloaded into the node: `passport:git-994db99` (built from the
  tree), `python-dev:latest`, `docker.io/library/postgres:17-alpine`,
  `docker.io/valkey/valkey:8-alpine`, `docker.io/axllent/mailpit:v1.34.1`

Exact commands (each e2e run created and deleted its own fresh kind cluster):

```bash
export PATH=/tmp/opencode/bin:$PATH
export KIND_EXPERIMENTAL_PROVIDER=podman
export DEV_REGISTRY=registry.drycc.dev
export CODENAME=trixie
PROFILE=core _tests/passport-e2e.sh       # 6/6 PASS, exit 0
PROFILE=extended _tests/passport-e2e.sh   # 12/12 PASS, exit 0
DEV_REGISTRY=registry.drycc.dev CODENAME=trixie make test   # PASS, exit 0
```

`make test` runs only `test-style` (flake8 + shellcheck, both clean) and
`test-unit` (197 Django tests, `OK (skipped=1)`); e2e is not part of it.

Scenario durations (seconds, measured from the run logs; the shared setup —
cluster creation, image build/load, fixture and chart install — runs before
the scenario loop and took ~294 s in the core run and ~97 s in the extended
run, whose image build was cached):

| Scenario | Core run | Extended run |
| --- | --- | --- |
| `install-migrate` | 0.3 | 0.3 |
| `service-token` | 0.5 | 0.5 |
| `login-pkce` | 1.8 | 1.8 |
| `oidc` | 0.9 | 0.8 |
| `refresh-rotation` | 1.7 | 1.8 |
| `token-redaction` | 0.6 | 0.6 |
| `rerender-idempotent` | — | 9.2 |
| `upgrade-content-change` | — | 35.5 |
| `admin-credential` | — | 9.7 |
| `celery-messages` | — | 4.4 |
| `registration-activation` | — | 0.6 |
| `frontend-served` | — | <0.1 |

Total wall time: core ~300 s, extended ~163 s, `make test` ~212 s.
