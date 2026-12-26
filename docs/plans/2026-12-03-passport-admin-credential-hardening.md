# Passport Admin Credential Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate the Passport Helm chart's `admin`/`admin` default superuser credential risk: store admin credentials in the existing `passport-creds` Secret, default to a random password, stop exposing the password as plaintext env in every pod, stop passing it on argv, and support safe rotation for existing deployments.

**Architecture:** Reuse the chart's established `common.secrets.lookup` + `randAlphaNum` pattern (already used for `django-secret-key` and OAuth application secrets) for `admin-username`/`admin-password`/`admin-email` keys. Move `ADMIN_*` out of the shared `passport.envs` helper into the upgrade job only, via `secretKeyRef`. Change `createadminuser` to read `ADMIN_PASSWORD` from the environment and add an explicit `--rotate-password` flag.

**Tech Stack:** Helm 3/4 (dependency `common` ~1.1.6 from `oci://registry.drycc.dev/drycc/charts`), Django management command, unittest.

**Spec:** Risk analysis and approved option A from the review conversation (no separate spec file; the plan is self-contained).

## Global Constraints

- Execute in an isolated worktree on branch `fix/admin-credential-hardening-20261203`, never directly on `main`.
- Do not modify `.woodpecker/`, Dockerfiles, or Makefile test entry points.
- No `--password` argv compatibility branch: the only caller is the upgrade job script, changed in the same plan.
- Upgrading an existing installation must NOT reset an existing admin's password by default ("already created" early return is preserved).
- Test environment: `/home/duanhongyi/Sources/passport/.venv/bin/python`, `PYTHONPATH=/tmp/opencode:.`, settings module `passport_sqlite_test_settings`, working directory `rootfs/`.

## Review Focus

1. **Upgrade of an existing install** whose admin password was never changed: early return must not reset it (Task 1 test).
2. **Fresh install with empty `adminPassword`**: a random 32-char password lands in the Secret (Task 2 render assertion).
3. **`adminPasswordRotate: true` with an explicit password**: upgrade applies `set_password` (Task 1 test).
4. **Rotation requested with an empty password**: refuse instead of setting an empty password (Task 1 test).
5. **Cross-upgrade stability**: lookup hits the existing Secret so the auto-generated password is not regenerated (Task 2 assertion + Task 3 docs).
6. **API/celery deployments no longer carry plaintext `ADMIN_*` env** (Task 2 render assertion).

---

### Task 1: `createadminuser` reads password from environment, optional rotation

**Files:**
- Test: `rootfs/api/tests/test_createadminuser.py` (new)
- Modify: `rootfs/api/management/commands/createadminuser.py`

**Interfaces:**
- Produces: `createadminuser` takes its password only from `ADMIN_PASSWORD`; new `--rotate-password` store_true flag; existing user without rotation → prints `That username is already created` and returns; existing user with rotation and a password → `set_password` + save; rotation with empty password → `CommandError`.

**Test style:** mirror `rootfs/api/tests/test_create_oauth2_application.py` — `call_command`, `StringIO` stdout capture, `mock.patch.dict(os.environ, {...})`.

- [ ] **Step 1: Write failing tests** in `rootfs/api/tests/test_createadminuser.py`:
  - `test_creates_superuser_with_password_from_environment` — env `ADMIN_PASSWORD='bootstrap-pass-123'`; after the call the user exists, `is_superuser`, `check_password('bootstrap-pass-123')` true.
  - `test_skips_existing_user_without_rotation` — existing user with old password; new env password set; stdout contains `That username is already created`; old password still valid, new one invalid.
  - `test_rotates_password_when_requested` — existing user; new env password; `--rotate-password`; new password valid, old invalid.
  - `test_rotation_requires_password` — existing user; env password empty; `--rotate-password` raises `CommandError`.
- [ ] **Step 2: Verify RED** — run `manage.py test api.tests.test_createadminuser -v 2 --settings=passport_sqlite_test_settings`; expect the two `--rotate-password` tests to fail (unknown argument) while the two behavior-preservation tests pass.
- [ ] **Step 3: Implement** — drop `--password` from argparse; read `os.environ.get("ADMIN_PASSWORD")`; branches exactly as in Interfaces.
- [ ] **Step 4: Verify GREEN** — focused tests pass; then full `api` suite (baseline: 192 discovered, 191 pass + 1 intentional PostgreSQL-only skip).
- [ ] **Step 5: Commit** `fix(auth): take admin password from environment and support rotation`

### Task 2: Chart credentials into Secret, env injection scoped to the job

**Files:**
- Modify: `charts/passport/templates/passport-secret-creds.yaml`
- Modify: `charts/passport/templates/_helpers.tpl`
- Modify: `charts/passport/templates/passport-job-upgrade.yaml`
- Modify: `charts/passport/values.yaml`

**Interfaces:**
- Consumes: Task 1 command behavior (`ADMIN_PASSWORD`, `--rotate-password`).
- Produces: Secret keys `admin-username`/`admin-password`/`admin-email` using `common.secrets.lookup` with defaults `.Values.adminUsername | default "admin"`, `.Values.adminPassword | default (randAlphaNum 32)`, `.Values.adminEmail | default "admin@email.com"`; job-only env `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_EMAIL` via `secretKeyRef` plus `ADMIN_ROTATE_PASSWORD` from new value `adminPasswordRotate` (default `false`); `passport.envs` no longer contains any `ADMIN_*`.

- [ ] **Step 1: RED render assertions** — script in `/tmp/opencode/` (not committed): `helm dependency build charts/passport`, `helm template`; on unmodified code assert the api/celery deployments contain plaintext `ADMIN_PASSWORD` (failure evidence captured).
- [ ] **Step 2: Apply template/values changes** — `values.yaml`: `adminPassword: "admin"` → `""` (comment: empty = auto-generated random password), add `adminPasswordRotate: false`; Secret gains the three keys; job script condition becomes `[ "${ADMIN_USERNAME}" ] && [ "${ADMIN_EMAIL}" ]` with the rotate branch adding `--rotate-password`; env entries appended to the job's existing `passport.envs` include at the same list indentation (no duplicate `env:` key).
- [ ] **Step 3: GREEN assertions** — `helm template --set adminPassword=ExplicitPass123`: job has `secretKeyRef` entries, api/celery contain no `ADMIN_`, Secret decodes to `ExplicitPass123`; without the set: `admin-password` present, decoded length >= 32, and not `admin`; `--set adminPasswordRotate=true` renders `ADMIN_ROTATE_PASSWORD: "true"`.
- [ ] **Step 4: Commit** `fix(charts): store admin credentials in secret without insecure default`

### Task 3: Documentation and existing-deployment migration guidance

**Files:**
- Modify: `charts/passport/values.yaml` comment block
- Create: `docs/admin-credentials.md` (chart has no README)

- [ ] **Step 1: Document three things** — (1) fresh-install retrieval: `kubectl get secret passport-creds -o jsonpath='{.data.admin-password}' | base64 -d` and "change it on first login"; (2) existing deployments that ever used the default must rotate immediately because the early return keeps the old password valid; (3) rotation procedure: set an explicit `adminPassword` plus `adminPasswordRotate: true` and upgrade (note: rotation with an auto-generated password is a no-op since lookup returns the same stored value).
- [ ] **Step 2: Commit** `docs(auth): document admin credential bootstrap and rotation`

### Task 4: Full verification and PR

- [ ] **Step 1: Full local verification** — Django `api` suite, flake8 via the repository's style entry, the three `helm template` assertion groups.
- [ ] **Step 2: Push and create the PR** against `origin/main`; body includes the risk description, old-vs-new behavior, and the migration guidance.
- [ ] **Step 3: Confirm Woodpecker green** — watch and report; do not merge.

## Amendment — post-review simplification (user-directed)

Final design supersedes Tasks 1–3 interface details:

1. **All-native environment**: the job uses Django's native `DJANGO_SUPERUSER_USERNAME` / `DJANGO_SUPERUSER_PASSWORD` / `DJANGO_SUPERUSER_EMAIL` (all three are supported by upstream `createsuperuser` in non-interactive mode). No `ADMIN_*` variables remain anywhere.
2. **No rotation feature**: `--rotate-password`, `ADMIN_ROTATE_PASSWORD`, and `adminPasswordRotate` are removed. Password changes are administrator-owned (web UI account settings or `manage.py changepassword`). The wrapper keeps only idempotent skip-if-exists and the empty/absent-password refusal.
3. `createadminuser` takes no custom arguments; the job calls `createadminuser --noinput` and lets the native env supply everything.

Rationale: less custom surface to maintain and document; the early-return wrapper remains necessary because upstream fails on duplicate usernames and the job runs on every upgrade.
