# Passport Component E2E Design

**Date:** 2026-12-05
**Status:** Implemented

## 1. Purpose

Add a Passport-owned end-to-end suite that runs the real Passport image and Helm
chart against a disposable kind cluster, real PostgreSQL, real Valkey, and a real
mail sink. It verifies the contracts that the in-process Django tests cannot:
chart install and upgrade behavior, the migration Job, OAuth/OIDC protocol
behavior against a production settings module, admin and application seeding,
Celery execution, and frontend asset serving.

It intentionally does not test the full Drycc user journey through Controller,
Dashboard, or Grafana. The cross-component PKCE acceptance that RFC 9700
requires is a separate Workflow-owned suite (§ 8.10).

## 2. Why this suite exists

`rootfs/api/tests` and `rootfs/web/tests` already cover a lot: PKCE helpers,
refresh replay, token storage, OIDC claims, security headers, the OAuth
application command, and the admin credential command. That coverage is broad
and should not be duplicated.

The remaining risk is runtime drift that unit tests cannot see:

- The chart's revision-suffixed `drycc-passport-job-upgrade-<revision>` Job
  runs `migrate`, `createadminuser`, and `create_oauth2_application`; no test
  proves the Job succeeds under `helm install --wait` or after an upgrade.
- The RFC 9700 migration design (§ 7) explicitly requires fresh install,
  unchanged re-render, and changed-content upgrade verification, and states that
  static template inspection is not sufficient.
- Production settings enable `OIDC_ENABLED` only when the mounted
  `oidc-rsa-private-key` exists, require PKCE, rotate refresh tokens, and allow
  HTTPS redirect URIs only. Unit tests run under a testing settings module and
  do not prove the mounted-secret path.
- Celery workers, the mail path, and frontend static serving only exist in a
  deployed release.
- `Makefile`'s `test-functional` target is still a placeholder, and its
  `test-integration` target points at the removed `drycc/workflow-e2e`
  repository.

## 3. Goals

- One command (`make test-e2e`) installs Passport into a disposable kind cluster
  and runs the core scenarios.
- A PR-sized smoke profile finishes quickly enough to gate Passport changes.
- Every assertion is made through a real boundary: public HTTP, the real
  Kubernetes API, the real upgrade Job, real PostgreSQL/Valkey, or a real Celery
  worker.
- Failures leave enough diagnostics to debug without reproducing locally.
- The suite is self-contained in this repository and does not require a full
  Drycc install.

## 4. Non-goals

- Replacing or duplicating the existing Django unit tests.
- Real Controller, Dashboard, or Grafana PKCE clients (Workflow-owned).
- Browser automation or Playwright. The suite speaks HTTP and asserts protocol
  and asset responses, not DOM behavior.
- LDAP, external social providers, real SMTP delivery, or production HA.
- The Workflow umbrella chart, Controller, Builder, or the Drycc CLI.

## 5. Anti-goals

- A suite that mocks Kubernetes, PostgreSQL, Valkey, or the mail sink.
- Offline template rendering presented as end-to-end coverage.
- A slow, flaky suite on every Passport PR.
- Asserting raw token material, secrets, or internal Django objects.
- Coupling Passport's release gate to another component's pipeline.

## 6. Constraints

- The chart depends only on the `common` library chart. It has no database or
  Valkey subcharts, so external-dependency mode is mandatory: set `databaseUrl`,
  `databaseReplicaUrl`, and `valkeyUrl`, and install single-instance fixtures.
- The upgrade Job, API, and Celery deployments use a `python-dev:latest` init
  container to wait for PostgreSQL and Valkey, so that image must be present in
  the kind node.
- The chart creates the `passport-creds` Secret, including the generated
  `oidc-rsa-private-key`, admin credentials, per-application key/secret/scope
  entries, and the external dependency URLs.
- `initApplications` defaults create `controller` and `grafana` internal
  applications and `builder` and `manager` client-credentials applications. The
  e2e uses those generated credentials; it does not seed applications by hand.
- Production settings are used (`DJANGO_SETTINGS_MODULE=api.settings.production`).
  Do not use `api.settings.testing`.
- `ALLOWED_REDIRECT_URI_SCHEMES` is `["https"]`, so the test application's
  redirect URI must be HTTPS even though the test never follows the redirect.
- The suite runs on the Woodpecker exec pool labeled `type: e2e`, which provides
  podman, kind, kubectl, helm, and Python. The suite does not provision runners.
- Follow the existing functional-test conventions from Controller and Storage:
  `_tests/`, bash orchestration, podman, kind, bounded waits, unique names, and
  explicit cleanup.

## 7. Approaches considered

| Approach | What it covers | Trade-offs | Decision |
|---|---|---|---|
| **A. Passport component E2E** | Real image, chart, PostgreSQL, Valkey, migrations, OAuth/OIDC, Celery | Medium cost; owned by Passport; can gate PRs and releases | **Chosen** |
| B. Extend Controller's extended profile | Reuse Controller's kind harness and replace its Passport stub | Couples Passport's gate to Controller's pipeline; cross-repo debugging; Controller's suite is already large | Rejected |
| C. Django integration tests only | Real database and Valkey inside pytest/unittest | Cannot prove the chart, upgrade Job, mounted OIDC key, or real image | Rejected |

A is chosen because the chart and the migration Job are Passport-owned runtime
paths, and because Passport is the identity dependency every other component
relies on. B improves Controller's coverage but does not give Passport its own
release gate. C is not end-to-end.

## 8. Design

### 8.1 Topology

- One kind cluster per run, named `drycc-passport-e2e-<suffix>`; `E2E_REUSE=1`
  keeps a fixed development cluster.
- Passport and its fixtures run in the `drycc` namespace.
- Images are built from the current tree, saved with podman, and loaded into
  kind. Every external image the chart references is preloaded so the kind node
  needs no registry access.
- No cluster-scoped CRDs or operators are required.

### 8.2 Test harness layout

```text
_tests/
  passport-e2e.sh       # orchestrator: cluster, fixtures, chart, scenarios, cleanup
  e2e_lib.sh            # logging, wait helpers, kind/image helpers, install helpers, diagnostics
  e2e_client.py         # HTTP client, PKCE, OIDC, and Kubernetes assertions (stdlib only)
  deps.yaml             # PostgreSQL, Valkey, and Mailpit fixtures
  values.yaml           # external-dependency chart values
  test_e2e_client.py    # unit tests for PKCE/URL/parsing helpers
  test_e2e_lib.sh       # fake-binary tests for preflight, names, cleanup ownership
  README.md             # how to run, environment variables, failure artifacts
```

`passport-e2e.sh` orchestrates install, fixtures, and scenario order, mirroring
Controller's `controller-e2e.sh`. HTTP-heavy assertions live as subcommands in
`e2e_client.py` so cookies, CSRF, JSON, and token handling stay in one place.
The client uses Python's standard library only (`urllib`, `http.cookiejar`,
`hashlib`, `base64`, `secrets`) and talks to Kubernetes through
`kubectl -o json` subprocesses.

### 8.3 Install profile

The chart runs in external-dependencies mode:

- PostgreSQL and Valkey are single-instance fixtures in `deps.yaml`; their URLs
  are passed as `databaseUrl`, `databaseReplicaUrl`, and `valkeyUrl`.
- Mailpit is a single-instance fixture used only by the extended mail and
  registration scenarios; its host and port are passed through `environment` as
  `EMAIL_HOST` and `EMAIL_PORT`.
- `imagePullPolicy=IfNotPresent` and a unique `imageTag` per run so reloaded
  images actually roll.
- A test OAuth application with an HTTPS redirect URI is added through
  `initApplications`; its client ID and secret are read back from
  `passport-creds`.
- The suite asserts each required image is present in the kind node before
  installing.

### 8.4 Identity and application seed

The chart's own upgrade Job is the seed path. The suite does not run
`manage.py` to create users or applications:

1. Wait for the upgrade Job to complete. The Job is named
   `drycc-passport-job-upgrade-<release revision>`, so every install or
   upgrade creates a fresh Job; the suite discovers the latest one by its
   stable `component=drycc-passport-job-upgrade` label and the numeric
   revision suffix.
2. Read `passport-creds` for `admin-username`, `admin-password`, the test
   application key/secret, and the `oidc-rsa-private-key` presence.
3. Use those credentials for the HTTP scenarios.

### 8.5 Scenario matrix

**Core profile (PR gate)**

1. `install-migrate`
   - Create kind, load images, install fixtures and chart.
   - Wait for the upgrade Job, API, and Celery Deployments.
   - Assert migration completion, admin creation, and the expected
     `initApplications` rows with their allowed scopes.
   - Assert `passport-creds` contains a non-empty `oidc-rsa-private-key`.
   - Assert `/healthz` and `/readiness`.
2. `service-token`
   - Request a `client_credentials` token for the generated `builder` and
     `manager` applications.
   - Assert the token works on a scope-protected endpoint and that a missing
     scope is rejected.
3. `login-pkce`
   - Register a test application with `https://e2e.invalid/callback`.
   - Build an authorization request with `S256`, state, and a random verifier.
   - Log in through `/user/login/` with cookies and CSRF.
   - Follow `/oauth/authorize/`, capture the code from `Location`, and exchange
     it at `/oauth/token/` with the verifier.
   - Assert a wrong or absent verifier is rejected and a replayed code is
     rejected.
4. `oidc`
   - Assert `/oauth/.well-known/openid-configuration` and the JWKS endpoint.
   - Verify the ID token signature and claims.
   - Call the userinfo endpoint with the bearer token.
5. `refresh-rotation`
   - Refresh once and assert rotated access/refresh tokens.
   - Replay the old refresh token and assert rejection.
   - Revoke the token and assert the refresh path fails.
6. `token-redaction`
   - Assert `/user/tokens` does not return raw token material.

**Extended profile (main/tag/cron)**

7. `rerender-idempotent`
   - Render the same values twice and compare only the non-Secret resources:
     the `passport-creds` Secret regenerates the OIDC RSA key and its random
     values on every render, so its document is stripped before the diff and
     the remaining manifests must be byte-identical.
   - Run `helm upgrade` with unchanged content and assert the new revision's
     Job completes and the release stays healthy.
8. `upgrade-content-change`
   - Change an `initApplications` entry and an environment value, then
     `helm upgrade --wait`.
   - Assert a new revision-suffixed Job (`drycc-passport-job-upgrade-<revision>`,
     distinct from the install Job) runs the migration and application seed,
     and that old Pods serve until new Pods are Ready.
9. `admin-credential`
   - Assert a blank `adminPassword` produces a random secret on first install.
   - Upgrade and assert the existing admin password is unchanged.
   - Log in with the stored admin credentials.
10. `celery-messages`
    - POST a service message (create-only contract) and assert the Celery worker
      processes it.
    - Trigger a notification and assert Mailpit receives it.
11. `registration-activation`
    - With registration enabled, register a user, read the activation link from
      Mailpit, activate, and log in. Activation now succeeds: the registration
      view previously re-saved the form after mailing the token, re-salting the
      password and invalidating the emailed activation token; the view now
      redirects without re-saving, so the mailed link activates the user.
12. `frontend-served`
    - Assert `/` returns the built frontend shell and that a hashed static asset
      returns 200.

### 8.6 Assertion rules

- Assert public HTTP responses, real Kubernetes objects, and database rows
  (`kubectl exec ... psql`); never internal Python state.
- Use condition-based waits with bounded timeouts; no fixed sleeps.
- Isolate each scenario in its own users and applications; clean up after it.
- Prefer `/healthz`, `/readiness`, Job status, and API responses over reading
  logs for pass/fail.
- Never print secret values; print only presence and length.

### 8.7 Diagnostics and cleanup

- `E2E_KEEP=1` preserves the cluster and artifacts for debugging.
- On failure, dump Pods and events, upgrade Job description and logs, API and
  Celery logs, Secret key names (not values), and `kubectl get all -A`.
- Cleanup deletes only the kind cluster created by this run, its archive, its
  values files, and its temporary directory. Never use a blanket
  `kind delete clusters`.
- Unique cluster and image names allow concurrent runs.

### 8.8 CI and local entry points

- New `.woodpecker/e2e-linux.yml` with `labels: type: e2e`.
  - `e2e-smoke` on `pull_request`, `push`, `tag`, `cron`.
  - `e2e-extended` on `push`, `tag`, `cron`.
  - `depends_on: test-linux`.
- Add `pull_request` to `.woodpecker/test-linux.yml`. It currently runs only on
  `push`, `tag`, and `cron`, so the PR gate would otherwise have no unit
  prerequisite.
- Make `publish-linux` depend on `e2e-linux` in addition to `test-linux`, as
  database and storage already do.
- `Makefile`:
  - Add `test-e2e` (core) and `test-e2e-extended`.
  - Make `test-functional` delegate to `test-e2e`.
  - Remove the stale `test-integration` pointer to `drycc/workflow-e2e`.
- Local development uses the same script with `E2E_REUSE=1` and optionally
  `E2E_KEEP=1`.

### 8.9 Cross-component boundary

RFC 9700 § 5 requires genuine Controller, Dashboard, and Grafana begin/callback
flows against an actual Passport process before mandatory PKCE is enabled, and
a post-rollout live acceptance. That gate crosses repository ownership and is
not implemented here. It belongs to a Workflow-owned cross-component acceptance
suite, planned separately. Passport's e2e proves its own protocol behavior; it
does not stand in for the real-client gate.

## 9. Decisions made in this design

These are my calls, open to correction:

- Component-owned kind suite rather than extending Controller's profile.
- External-dependency chart mode with single-instance PostgreSQL and Valkey.
- Use the chart's own migration Job as the only seed path; no manual user or
  application creation.
- Stdlib-only Python client; no pytest, requests, or browser dependency on the
  runner.
- The authorization-code flow never follows the HTTPS redirect; it reads the
  `code` from the response `Location`.
- Mailpit is the mail sink, used only by extended scenarios.
- Core is the PR gate; extended runs on main, tags, and nightly.
- Real Controller/Dashboard/Grafana PKCE acceptance stays out of this suite.

## 10. Left to the builder

- Pin the fixture images and the kind version used only when `kind` is absent;
  the host kind is authoritative and its version is recorded.
- Decide the exact test application scopes and redirect URI.
- Decide whether the core profile runs on every PR or only a subset, given the
  shared `type: e2e` agent capacity.
- Decide runner resource limits and timeouts, and artifact retention.
- Decide the precise CSRF/form-parsing approach inside the stdlib client.

## 11. Risks

- **Upgrade Job and `--wait` timing:** Passport readiness waits for migrations,
  so the Job must be a normal release resource, not a post-install hook. The
  suite must wait on Job completion and Deployment readiness, not on
  `helm install` alone.
- **Mounted OIDC key:** `OIDC_ENABLED` depends on the Secret file. A missing or
  empty key silently disables OIDC; the install scenario asserts its presence.
- **Kind flakiness:** image loading and node readiness are the common failure
  points. Use bounded retries, as Controller and Storage do.
- **Login-form coupling:** CSRF and form field names couple the client to the
  current Django forms. Keep assertions protocol-level where possible and fail
  loudly with the response body on form mismatch.
- **Secret rotation on upgrade:** the chart regenerates the OIDC key on every
  render. The suite uses fresh logins and must not assume old ID tokens remain
  valid across upgrades.
- **Shared agent capacity:** the suite shares the `type: e2e` pool. Long
  extended scenarios run on main/tag/cron, not every PR.

## 12. Rollout

1. Harness, fixtures, image build/load, install, migration, and the PR workflow.
2. HTTP client plus service-token and login-PKCE scenarios.
3. OIDC, refresh rotation, and token redaction.
4. Upgrade, re-render, and admin credential scenarios.
5. Celery, mail, registration, and frontend scenarios.
6. Wire publication gating and finish the Runbook README.