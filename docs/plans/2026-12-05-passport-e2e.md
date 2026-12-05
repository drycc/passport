# Passport Component E2E Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Passport-owned kind E2E suite that installs the real image and chart against real PostgreSQL, Valkey, and Mailpit and verifies migrations, OAuth/OIDC, upgrades, Celery, and static serving.

**Architecture:** Bash orchestrator plus a stdlib-only Python HTTP client, mirroring the Controller and Storage E2E conventions. External-dependency Helm mode with single-instance fixtures. Core profile gates PRs; extended profile runs on main, tags, and nightly.

**Tech Stack:** Bash, Python 3 standard library (`urllib`, `http.cookiejar`, `hashlib`, `base64`, `secrets`), podman, kind, kubectl, Helm, PostgreSQL, Valkey, Mailpit, Woodpecker.

**Spec:** `docs/specs/2026-12-05-passport-e2e-design.md`

## Global Constraints

- Repository: `../passport`. Build images with the existing `make podman-build` interface and a unique immutable tag.
- Production settings only: `DJANGO_SETTINGS_MODULE=api.settings.production`.
- External dependencies only: set `databaseUrl`, `databaseReplicaUrl`, `valkeyUrl`; do not enable chart subcharts that do not exist.
- Every scenario asserts through public HTTP, real Kubernetes objects, or real database rows. Never assert internal Python objects.
- MySQL is not used. PostgreSQL is the only database.
- Redirect URIs are HTTPS-only under production settings; the test never follows the redirect.
- Unique kind cluster, image tag, and temporary directory per run. Cleanup deletes only resources created by the run.
- No secret values in logs or diagnostics; print key names and presence only.
- No browser, Playwright, pytest, requests, or extra Python packages on the runner.
- English only in tracked files.

## Review Focus

- **OIDC silently disabled:** an empty or missing `oidc-rsa-private-key` makes `OIDC_ENABLED=False`; the client must assert discovery, JWKS, and userinfo succeed, not merely that the Secret key exists.
- **PKCE downgrade accepted:** absent, `plain`, or lowercase methods must be rejected; tests assert exact `S256` and rejection of a wrong verifier and a replayed code.
- **Refresh replay succeeds:** after rotation, the old refresh token must fail; tests assert the second exchange returns `invalid_grant`.
- **Upgrade does not re-run the migration Job:** tests assert the Job name changes with the Helm revision and the new Pods become Ready before the old ones leave.
- **`initApplications` override drops built-in applications:** the e2e values file replaces the chart default list, so the install scenario asserts all built-in applications and scope rows exist.

---

### Task 1: Harness foundation, preflight, and cleanup ownership

**Files:**
- Create: `_tests/e2e_lib.sh`
- Create: `_tests/passport-e2e.sh`
- Create: `_tests/test_e2e_lib.sh`
- Create: `_tests/README.md`
- Modify: `Makefile` (add `test-e2e`, `test-e2e-extended`; remove `test-functional` from `test`; delegate `test-functional`)

**Interfaces:**
- `require_cmd <name...>`: exits non-zero with a clear message when a tool is missing.
- `e2e_cluster_name`: prints `drycc-passport-e2e-dev` when `E2E_REUSE=1`, otherwise `drycc-passport-e2e-<pid>-<epoch>`.
- `cleanup`: deletes only `$CLUSTER` and `$E2E_TMP`.
- Orchestrator env: `PROFILE` (`core`/`extended`), `E2E_REUSE`, `E2E_KEEP`, `E2E_ONLY`, `CODENAME`, `DEV_REGISTRY`, `VERSION`.
- Scenario names use hyphens everywhere the user sees them (`E2E_ONLY=install-migrate`, `e2e_client.py install-migrate`). The orchestrator maps hyphens to underscores for `scenario_*` shell functions.

- [ ] **Step 1: Write the failing harness test**

```bash
# _tests/test_e2e_lib.sh
# Asserts require_cmd fails for a missing tool, e2e_cluster_name honors E2E_REUSE,
# and cleanup never invokes `kind delete clusters` without a name.
```

Run: `bash _tests/test_e2e_lib.sh`
Expected: FAIL because `e2e_lib.sh` does not exist.

- [ ] **Step 2: Implement the shared library and skeleton**

`_tests/e2e_lib.sh` provides `log`, `warn`, `fail`, `require_cmd`, `wait_for`, `e2e_cluster_name`, `cleanup`, and `dump_diagnostics` stubs. `_tests/passport-e2e.sh` supports `--list`, `--only <scenario>`, sources the library, installs EXIT/ERR traps, and runs an empty scenario list. In `Makefile`, add `test-e2e` and `test-e2e-extended`, remove `test-functional` from the `test` target so `make test` stays style plus unit, and make `test-functional` delegate to `test-e2e`.

- [ ] **Step 3: Run the harness test to verify it passes**

Run: `bash _tests/test_e2e_lib.sh`
Expected: PASS.

- [ ] **Step 4: Verify syntax and quoting**

Run: `bash -n _tests/e2e_lib.sh _tests/passport-e2e.sh _tests/test_e2e_lib.sh`
Run: `podman run -v "$PWD":/workdir -w /workdir "${DEV_REGISTRY:-registry.drycc.cc}/drycc/go-dev" shellcheck _tests/*.sh`
Expected: no syntax or ShellCheck errors.

- [ ] **Step 5: Write `_tests/README.md`**

Document: prerequisites, `PROFILE`, `E2E_REUSE=1`, `E2E_KEEP=1`, `E2E_ONLY`, failure artifacts, and the fact that a changed image tag or values requires reinstall of the upgrade Job.

- [ ] **Step 6: Commit**

```bash
git add _tests/e2e_lib.sh _tests/passport-e2e.sh _tests/test_e2e_lib.sh _tests/README.md Makefile
git commit -m "test(e2e): add passport kind harness skeleton"
```

---

### Task 2: Fixtures, image load, and install-migrate

**Files:**
- Create: `_tests/deps.yaml`
- Create: `_tests/values.yaml`
- Modify: `_tests/e2e_lib.sh` (`setup_kind`, `install_deps`, `build_and_load`, `install_passport`, `wait_for_install`, `start_port_forward`)
- Modify: `_tests/passport-e2e.sh` (register `install-migrate`)
- Create: `_tests/e2e_client.py` (`install-migrate` subcommand)

**Interfaces:**
- `setup_kind`: creates the named kind cluster with the podman provider when Docker is absent.
- `install_deps`: applies `deps.yaml` and waits for PostgreSQL and Valkey readiness.
- `build_and_load`: builds `passport:${VERSION}`, saves an archive, loads it with bounded retries, and asserts the image in the node.
- `install_passport`: `helm upgrade --install passport charts/passport -n drycc -f _tests/values.yaml --set imageTag=$VERSION --wait`.
- Exported for the client: `PASSPORT_URL=http://127.0.0.1:18080`, `PASSPORT_ADMIN_USER`, `PASSPORT_ADMIN_PASSWORD`, `PASSPORT_INTERNAL_URL=http://drycc-passport.drycc.svc`.
- `deps.yaml` objects: `postgres` Deployment/Service (port 5432, `POSTGRES_DB=passport`, `POSTGRES_USER=postgres`, readiness via `pg_isready -d passport`), `valkey` Deployment/Service (port 6379), both in the `drycc` namespace.
- `values.yaml`: `databaseUrl=postgres://postgres:postgres@postgres.drycc.svc:5432/passport`, `databaseReplicaUrl` the same, `valkeyUrl=redis://valkey.drycc.svc:6379/1`, `imagePullPolicy: IfNotPresent`, `global.platformDomain: example.test`, `global.certManagerEnabled: false`, and the full `initApplications` list (controller, grafana, builder, manager, e2e). The `e2e` entry uses `grant_type: authorization-code`, `client_type: confidential`, `prefix: ""`, `redirect_uri: https://e2e.invalid/callback`, and `allowed_scopes: openid profile email`.

- [ ] **Step 1: Write the failing install assertions**

`_tests/e2e_client.py install-migrate` asserts: Job `drycc-passport-job-upgrade` complete; Deployments `drycc-passport-api` and `drycc-passport-celery` ready; `/healthz` and `/readiness` return 200; `passport-creds` contains a non-empty `oidc-rsa-private-key` (print only length); `kubectl -n drycc exec deploy/postgres -- psql -U postgres -d passport -tAc "select name, allowed_scopes from oauth2_provider_application order by name"` lists exactly the five expected applications and scopes; `/oauth/.well-known/openid-configuration` returns 200.

Run: `python3 _tests/e2e_client.py install-migrate`
Expected: FAIL because nothing is installed.

- [ ] **Step 2: Implement fixtures and install helpers**

Pin PostgreSQL, Valkey, and their images in `deps.yaml`. Pin kind and helm behavior by asserting versions at preflight. Preload `python-dev:latest` and every chart image. After loading, run `crictl images` on the owned control-plane container and fail if any required `repository:tag` is missing. Use bounded retries for `kind load image-archive`.

- [ ] **Step 3: Run install-migrate to verify it passes**

Run: `PROFILE=core E2E_ONLY=install-migrate _tests/passport-e2e.sh`
Expected: PASS. The upgrade Job completes before the API becomes Ready.

- [ ] **Step 4: Verify the failure path leaves diagnostics**

Run: `PROFILE=core E2E_KEEP=1 E2E_ONLY=install-migrate _tests/passport-e2e.sh` with a deliberately wrong `imageTag`.
Expected: non-zero exit, diagnostics dumped, cluster kept, no secret values in output.

- [ ] **Step 5: Commit**

```bash
git add _tests/deps.yaml _tests/values.yaml _tests/e2e_lib.sh _tests/passport-e2e.sh _tests/e2e_client.py _tests/README.md
git commit -m "test(e2e): install passport with real dependencies"
```

---

### Task 3: HTTP client foundation and service-token scenario

**Files:**
- Create: `_tests/e2e_client.py`
- Create: `_tests/test_e2e_client.py`
- Modify: `_tests/passport-e2e.sh` (register `service-token`)

**Interfaces:**
- `pkce_challenge(verifier: str) -> str`: `base64url(sha256(verifier))` without padding.
- `authorize_url(base: str, client_id: str, redirect_uri: str, scopes: str, state: str, challenge: str) -> str`: includes `response_type=code`, `code_challenge_method=S256`, and no `code_verifier`.
- `Client(base: str)`: owns an `http.cookiejar.CookieJar`, `get`, `post_form`, `csrf_token`, and `json`.
- `service_token()`: reads `PASSPORT_BUILDER_KEY/SECRET` and `PASSPORT_MANAGER_KEY/SECRET`, requests `grant_type=client_credentials`, and asserts `/user/info` and `/messages/` return 403 for those scopes.

- [ ] **Step 1: Write failing unit tests for the pure helpers**

```python
# _tests/test_e2e_client.py
# RFC 7636 Appendix B vector:
# verifier dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
# challenge E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM
```

Assert `authorize_url` contains `code_challenge_method=S256`, contains the challenge, and does not contain the verifier. Assert `extract_code_from_location` returns the `code` parameter and rejects a missing code.

Run: `python3 -m unittest _tests/test_e2e_client.py`
Expected: FAIL with `ModuleNotFoundError`/`AttributeError`.

- [ ] **Step 2: Implement the client and the scenario**

Use `urllib.request` with a cookie processor. The client sends `User-Agent`, follows no redirects where the test needs the `Location` header, and scrapes `<input type="hidden">` fields with `html.parser`.

- [ ] **Step 3: Run the unit tests to verify they pass**

Run: `python3 -m unittest _tests/test_e2e_client.py -v`
Expected: PASS.

- [ ] **Step 4: Run the service-token scenario**

Run: `PROFILE=core E2E_ONLY=service-token _tests/passport-e2e.sh`
Expected: PASS. Builder/manager receive tokens; scope-protected endpoints reject them.

- [ ] **Step 5: Commit**

```bash
git add _tests/e2e_client.py _tests/test_e2e_client.py _tests/passport-e2e.sh
git commit -m "test(e2e): add passport http client and service tokens"
```

---

### Task 4: Authorization-code PKCE scenario

**Files:**
- Modify: `_tests/e2e_client.py`
- Modify: `_tests/passport-e2e.sh` (register `login-pkce`)
- Modify: `_tests/test_e2e_client.py`

**Interfaces:**
- `login_pkce()`: performs GET authorize (unauthenticated) → GET `/user/login/?next=...` → POST credentials with CSRF → GET authorize form → POST authorization form with `allow=Authorize` → captures `code` → POST `/oauth/token/` with `grant_type=authorization_code`, `code`, `redirect_uri`, `code_verifier`.
- Exported: `PASSPORT_TEST_CLIENT_ID`, `PASSPORT_TEST_CLIENT_SECRET`, `PASSPORT_TEST_REDIRECT_URI=https://e2e.invalid/callback`, `PASSPORT_TEST_SCOPES=openid profile email`.

- [ ] **Step 1: Add failing unit assertions for URL and form handling**

Assert `authorize_url` rejects `code_challenge_method=plain` in the test app configuration, `parse_hidden_form` extracts `csrfmiddlewaretoken`, `client_id`, `response_type`, `state`, `code_challenge`, and `code_challenge_method`, and `extract_code_from_location` handles an error redirect with `error=invalid_request`.

Run: `python3 -m unittest _tests/test_e2e_client.py -v`
Expected: FAIL for the new assertions.

- [ ] **Step 2: Implement the login and authorization flow**

The login form fields are `username`, `password`, hidden `next`, and `csrfmiddlewaretoken`. The authorization form posts back to `/oauth/authorize/` with all hidden fields plus `allow=Authorize`. Do not follow the final redirect; read the `Location` header.

- [ ] **Step 3: Run the unit tests to verify they pass**

Run: `python3 -m unittest _tests/test_e2e_client.py -v`
Expected: PASS.

- [ ] **Step 4: Run the scenario and its negative cases**

Run: `PROFILE=core E2E_ONLY=login-pkce _tests/passport-e2e.sh`
Expected: PASS, including wrong verifier and replayed code rejections.

- [ ] **Step 5: Commit**

```bash
git add _tests/e2e_client.py _tests/test_e2e_client.py _tests/passport-e2e.sh
git commit -m "test(e2e): verify authorization code with S256 PKCE"
```

---

### Task 5: OIDC, refresh rotation, and token redaction

**Files:**
- Modify: `_tests/e2e_client.py`
- Modify: `_tests/passport-e2e.sh` (register `oidc`, `refresh-rotation`, `token-redaction`)

**Interfaces:**
- `oidc()`: GET `/oauth/.well-known/openid-configuration`, GET `/oauth/.well-known/jwks.json`, verify the RS256 ID token with the JWKS key, assert `iss`/`aud`/`exp`/`sub`/`nonce`, and call `/oauth/userinfo/` with the bearer token.
- `refresh_rotation()`: refresh once, assert new access and refresh values, replay the old refresh token, expect HTTP 400 `invalid_grant`, revoke via `/oauth/revoke_token/`, and assert refresh fails.
- `token_redaction()`: GET `/user/tokens` with the logged-in session and assert the response keys are exactly `id`, `application`, `expires`, `scope`, `created`, `updated`.

- [ ] **Step 1: Write the failing assertions**

Add unit coverage for JWKS key selection (matching `kid`) and for the exact token-list key set. Run: `python3 -m unittest _tests/test_e2e_client.py -v`; expect FAIL.

- [ ] **Step 2: Implement the three scenarios**

Verify the ID token signature with `rsa` verification implemented from the JWKS `n`/`e` values using `pow()` and `hashlib`; do not add a crypto dependency. Keep the nonce from the authorization request and assert it in the ID token.

- [ ] **Step 3: Run the unit tests and the three scenarios**

Run: `python3 -m unittest _tests/test_e2e_client.py -v`
Run: `PROFILE=core E2E_ONLY=oidc _tests/passport-e2e.sh`
Run: `PROFILE=core E2E_ONLY=refresh-rotation _tests/passport-e2e.sh`
Run: `PROFILE=core E2E_ONLY=token-redaction _tests/passport-e2e.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add _tests/e2e_client.py _tests/test_e2e_client.py _tests/passport-e2e.sh
git commit -m "test(e2e): verify oidc, refresh rotation, and token redaction"
```

---

### Task 6: Extended upgrade, re-render, and admin credential scenarios

**Files:**
- Create: `_tests/values-upgrade.yaml`
- Modify: `_tests/e2e_lib.sh` (`helm_upgrade`, `wait_for_revision`)
- Modify: `_tests/passport-e2e.sh` (register `rerender-idempotent`, `upgrade-content-change`, `admin-credential`)
- Modify: `_tests/e2e_client.py` (`admin-login` helper reused by scenarios)

**Interfaces:**
- `rerender_idempotent()`: runs `helm template` twice and diffs the output; runs `helm upgrade` with unchanged values and asserts the Job and Deployments remain healthy.
- `upgrade_content_change()`: applies `values-upgrade.yaml` with a changed environment value and an added application; asserts the new Job name differs from the install Job, the new Job completes, and the API rolls with no failed Pods.
- `admin_credential()`: reads `admin-password` before and after upgrade, asserts equality, and logs in with it.

- [ ] **Step 1: Write the failing assertions**

Add `admin-login` to `_tests/test_e2e_client.py` covering a wrong password returning a 200 form with an error and a correct password establishing a session. Run the unit tests; expect FAIL.

- [ ] **Step 2: Implement upgrade helpers and scenarios**

`values-upgrade.yaml` changes `environment.DRYCC_DEBUG`, adds a second test application, and keeps the same external dependency URLs. Use `helm upgrade --wait --timeout 10m`. Do not delete the cluster between scenarios; reinstall only when the image tag changes.

- [ ] **Step 3: Run the extended scenarios**

Run: `PROFILE=extended E2E_ONLY=rerender-idempotent _tests/passport-e2e.sh`
Run: `PROFILE=extended E2E_ONLY=upgrade-content-change _tests/passport-e2e.sh`
Run: `PROFILE=extended E2E_ONLY=admin-credential _tests/passport-e2e.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add _tests/values-upgrade.yaml _tests/e2e_lib.sh _tests/passport-e2e.sh _tests/e2e_client.py _tests/test_e2e_client.py
git commit -m "test(e2e): cover upgrades and admin credentials"
```

---

### Task 7: Extended Celery, mail, registration, and frontend scenarios

**Files:**
- Modify: `_tests/deps.yaml` (Mailpit Deployment/Service on 8025/1025)
- Modify: `_tests/values.yaml` (`environment.EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `REGISTRATION_ENABLED`, `ADMIN_ENABLED`)
- Modify: `_tests/e2e_client.py` (`celery-messages`, `registration-activation`, `frontend-served`)
- Modify: `_tests/passport-e2e.sh` (register the three scenarios)

**Interfaces:**
- `celery_messages()`: POST `/messages/` with the test application token and `passport:message` scope; assert 201; assert `/messages/` GET is 405; assert Mailpit receives a notification for a user message.
- `registration_activation()`: POST `/user/registration/`, fetch the latest Mailpit message, extract the activation URL, GET it, then log in.
- `frontend_served()`: GET `/` and assert a 200 HTML shell; GET the hashed asset referenced in the shell and assert 200.

- [ ] **Step 1: Write the failing assertions**

Add Mailpit helpers to `_tests/test_e2e_client.py`: parse its `/api/v1/messages` JSON and extract the first URL from the text body. Run the unit tests; expect FAIL.

- [ ] **Step 2: Implement Mailpit fixtures and scenarios**

Pin Mailpit by image tag. Start a Mailpit port-forward only for extended scenarios. Assert the POST-only service message contract returns 405 for GET.

- [ ] **Step 3: Run the extended scenarios**

Run: `PROFILE=extended E2E_ONLY=celery-messages _tests/passport-e2e.sh`
Run: `PROFILE=extended E2E_ONLY=registration-activation _tests/passport-e2e.sh`
Run: `PROFILE=extended E2E_ONLY=frontend-served _tests/passport-e2e.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add _tests/deps.yaml _tests/values.yaml _tests/e2e_client.py _tests/passport-e2e.sh
git commit -m "test(e2e): cover celery, mail, registration, and frontend"
```

---

### Task 8: Woodpecker workflow and publication gating

**Files:**
- Create: `.woodpecker/e2e-linux.yml`
- Modify: `.woodpecker/test-linux.yml` (add `pull_request`)
- Modify: `.woodpecker/build-linux.yml` (`depends_on: test-linux, e2e-linux`)
- Modify: `_tests/README.md`

**Interfaces:**
- `e2e-smoke` runs `PROFILE=core _tests/passport-e2e.sh` on `pull_request`, `push`, `tag`, `cron`.
- `e2e-extended` runs `PROFILE=extended _tests/passport-e2e.sh` on `push`, `tag`, `cron`.
- Both use `labels: type: e2e`, `CODENAME`, and `DEV_REGISTRY`, and `depends_on: test-linux`.

- [ ] **Step 1: Write the workflow file**

Model it on `../controller/.woodpecker/e2e-linux.yml` and `../storage/.woodpecker/e2e-linux.yml`. Do not add publish credentials.

- [ ] **Step 2: Validate YAML and dependencies**

Run: `python3 -c "import yaml,sys; [yaml.safe_load(open(p)) for p in sys.argv[1:]]" .woodpecker/*.yml`
Expected: no parse errors. Confirm every `depends_on` name matches a pipeline file in `.woodpecker/`.

- [ ] **Step 3: Verify syntax**

Run: `bash -n _tests/*.sh`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add .woodpecker/e2e-linux.yml .woodpecker/test-linux.yml .woodpecker/build-linux.yml _tests/README.md
git commit -m "ci: gate passport publication on kind e2e"
```

---

### Task 9: Full verification and status update

**Files:**
- Modify: `docs/specs/2026-12-05-passport-e2e-design.md` (status header)
- Modify: `_tests/README.md` (record the verified command)

**Interfaces:** None.

- [ ] **Step 1: Run the complete core profile**

Run: `PROFILE=core _tests/passport-e2e.sh`
Expected: all core scenarios PASS.

- [ ] **Step 2: Run the complete extended profile**

Run: `PROFILE=extended _tests/passport-e2e.sh`
Expected: all extended scenarios PASS.

- [ ] **Step 3: Run the existing unit gate**

Run: `make test`
Expected: style and unit tests PASS; e2e is not part of `make test`.

- [ ] **Step 4: Record evidence**

Write the run date, commit, kind/PostgreSQL/Valkey/Mailpit versions, and scenario durations to `_tests/README.md`. Change the design status to `Implemented` only after both profiles pass in Woodpecker or an equivalent local run. If the extended profile has not run, mark `Partially implemented` and list the remaining scenarios.

- [ ] **Step 5: Commit**

```bash
git add docs/specs/2026-12-05-passport-e2e-design.md _tests/README.md
git commit -m "docs(e2e): record passport e2e verification"
```