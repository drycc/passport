# Passport E2E suite

Kind-based end-to-end tests for the Passport component. The orchestrator
creates a kind cluster, installs the chart from this repository, and runs
scenarios against the deployed service.

## Layout

| File | Purpose |
| --- | --- |
| `passport-e2e.sh` | Orchestrator: cluster lifecycle, scenario registry and selection |
| `e2e_lib.sh` | Shared helpers: logging, `require_cmd`, `wait_for`, cluster naming, cleanup |
| `test_e2e_lib.sh` | Host-bash unit test for the harness itself (fake binaries, no cluster) |
| `e2e_client.py` | Python client driving scenarios (added by a later task) |

## Prerequisites

- Linux host with bash 4.4+
- `podman` (or `docker`) and `kind`; `kind` is downloaded into the run's
  temporary `PATH` directory if not already installed
- `kubectl`, `helm`, `git`, `curl`, `python3`
- Enough CPU/memory/disk on the runner for one kind control-plane node
- Network access to `$DEV_REGISTRY` (default `registry.drycc.cc`) for base
  images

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

## Environment switches

| Variable | Meaning |
| --- | --- |
| `PROFILE` | `core` (default) or `extended`; `extended` also runs the extended scenarios |
| `E2E_REUSE=1` | Reuse the fixed cluster `drycc-passport-e2e-dev` across runs (development only; its kubeconfig lives in `~/.cache/drycc-passport-e2e/`). Never combine with CI. |
| `E2E_KEEP=1` | On failure, keep the kind cluster and all artifacts for inspection; otherwise `cleanup` deletes exactly the one cluster this run created (never other clusters) and the temporary directory. |
| `E2E_ONLY` | Run a single scenario, e.g. `E2E_ONLY=install-migrate`. Scenario names use hyphens on the command line and in `E2E_ONLY`; the orchestrator maps them to `scenario_*` shell functions. |
| `DEV_REGISTRY` | Image registry for built/pulled images (default `registry.drycc.cc`) |
| `CODENAME` | Debian codename for the dev images (default `trixie`) |
| `VERSION` | Image tag (default `git-<short-sha>`) |

## Failure artifacts

When a scenario fails, diagnostics are collected under `$E2E_TMP/diagnostics`
(`E2E_TMP` is a fresh `mktemp -d` per run; its path is printed by the
harness). The directory is removed at exit unless `E2E_KEEP=1`. With
`E2E_KEEP=1` the cluster, kubeconfig, and artifacts remain for manual
inspection — delete the cluster afterwards with
`kind delete cluster --name <cluster>`.

## Reinstalling after an image tag or values change

The Passport chart's upgrade Job (`drycc-passport-job-upgrade`) embeds the
image tag in its Pod template, and Job templates are immutable. Changing
`VERSION` or chart values therefore requires deleting the Job (or Helm
recreating the release) before the upgrade runs again — the harness does
this on reinstall. If you re-run `helm upgrade` manually against a reused
cluster (`E2E_REUSE=1`) and the Job does not rerun, delete it first:

```bash
kubectl -n drycc delete job drycc-passport-job-upgrade
```
