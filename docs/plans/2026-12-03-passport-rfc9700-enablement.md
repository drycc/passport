# Passport RFC 9700 Enablement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable every remaining RFC 9700 behavior in Passport, redact existing raw token columns, and finish with zero targeted warnings.

**Architecture:** Use django-oauth-toolkit 3.4.1 behavior settings and a data-only migration. Add real OAuth endpoint tests for grant, PKCE, transport, issuer, redirect, storage, rotation, and replay behavior. Client PKCE and Controller refresh safety land before the final server restrictions.

**Tech Stack:** Django 5.2, django-oauth-toolkit 3.4.1, oauthlib, Django migrations/test client.

**Spec:** `docs/specs/2026-12-03-rfc9700-security-migration-design.md`

## Global Constraints

- Start from merged Passport remote `main` (`fcdf225` or later); retain the already merged Password Grant restriction.
- No chart/CI/Docker/Makefile changes, no compatibility branches, and no removal of `internal` mixed applications.
- `REFRESH_TOKEN_GRACE_PERIOD_SECONDS=0`; rare response loss may require fresh login.
- Manager is retired and excluded. PKCE prerequisite repositories are Controller, Dashboard, Grafana.
- Existing token history is not a reason to keep raw reusable credentials at rest.

## Review Focus

- Restriction settings must reject bad requests without killing authorization-code/client-credentials controls: Tasks 1 and 3 include positive controls.
- Existing and new raw token columns must both be covered: Task 2 tests migration plus new issuance.
- S256 must be distinguished from missing/plain PKCE: Task 3 tests all three.
- Grace/storage incompatibility must not appear: final task requires no oauth2_provider.E001.
- Refresh replay must revoke only the intended family and fresh login must recover: Task 3 covers both.

---

### Task 1: Restrict legacy grants, token transport, issuer, and redirect schemes

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/tests/test_oauth_transport_security.py`

**Interfaces:** Set `COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT=True`, `COMPLIANT_BCP_RFC9700_PKCE_METHOD=True`, `COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT=True`, `COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS=True`, and `ALLOWED_REDIRECT_URI_SCHEMES=['https']`. Retain existing Password Grant restriction and other OAuth settings.

- [ ] **Step 1: Write failing endpoint tests.** Cover implicit rejection/no token; PKCE plain rejection; query-token rejection with header control; authorization response includes expected `iss` while retaining code/state; HTTP redirect rejection and HTTPS acceptance. Include a valid non-PKCE-required-at-this-stage authorization-code control where appropriate.
- [ ] **Step 2: Verify RED.** Run the new module with temporary test settings; expect legacy behavior to fail the new contract.
- [ ] **Step 3: Implement.** Add only the five behavior settings from the interfaces; do not enable check-severity gates as substitutes.
- [ ] **Step 4: Verify GREEN and controls.** Run the new module and existing OAuth/service tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `feat(oauth): restrict legacy transport and redirect behavior`.

### Task 2: Hash new tokens and redact existing token columns

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/migrations/0008_redact_existing_token_values.py`
- Create: `rootfs/api/tests/test_token_redaction_migration.py`
- Create or modify: `rootfs/api/tests/test_token_storage.py`

**Interfaces:** Set `COMPLIANT_BCP_RFC9700_TOKEN_STORAGE=True`. Migration `0008` depends on `0007`, uses historical models/bounded batches, computes missing SHA-256 checksums from existing raw values, then sets AccessToken/RefreshToken `token=''` without current-model `save()` or changing other fields. It is idempotent.

- [ ] **Step 1: Write failing tests.** New issuance must return raw token to the client while persisted raw columns are blank and checksums correct; Bearer/introspection/service-message controls work. Migration tests create preexisting raw rows with and without checksums, run 0007→0008, assert no raw values remain, and prove an unexpired existing token with valid checksum can still authenticate/refresh. Include rerun/idempotence and expired/revoked preservation.
- [ ] **Step 2: Verify RED.** Run storage/migration tests before the setting/migration; expect raw columns present and missing migration.
- [ ] **Step 3: Implement.** Enable storage setting and write the data-only migration using historical models. Run DOT checksum migrations before 0008. Keep grace period zero to avoid E001. Operationally, `0008` requires a stopped-writer cutover rather than a concurrent rolling migration: block token traffic, drain and stop every old Passport web/worker/job process that can save AccessToken or RefreshToken rows, and keep them stopped through migration and verification. Only the hashed-storage version may run afterward.
- [ ] **Step 4: Verify GREEN and migration consistency.** Run focused storage/migration tests, full Django api suite, and `makemigrations --check --dry-run`; expect PASS/no changes.
- [ ] **Step 5: Commit.** Commit as `feat(oauth): redact access and refresh tokens at rest`.

### Task 3: Enable refresh replay protection and mandatory S256 PKCE

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/tests/test_refresh_replay.py`
- Create or modify: `rootfs/api/tests/test_pkce_required.py`

**Interfaces:** Set `REFRESH_TOKEN_REUSE_PROTECTION=True`, `PKCE_REQUIRED=True`, and explicitly retain `REFRESH_TOKEN_GRACE_PERIOD_SECONDS=0`. Do not change other grants.

- [ ] **Step 1: Write failing tests.** Missing challenge is rejected; plain is rejected; valid S256 authorization-code round trip succeeds and issues working tokens. Normal refresh R0→R1 works, stale replay revokes the intended family, unrelated family remains usable, and a fresh authorization-code login recovers. Verify no grace/storage E001 conflict.
- [ ] **Step 2: Verify RED.** Run new tests before settings; expect missing-PKCE acceptance and missing family replay behavior failures.
- [ ] **Step 3: Implement.** Enable the two actual behavior settings only after the client-PKCE and Controller-refresh plans are implemented; keep grace zero and mixed applications unchanged.
- [ ] **Step 4: Verify GREEN and cross-project contracts.** Run focused tests, complete Passport backend/frontend suites, and fresh client login/refresh integration checks from the other plans.
- [ ] **Step 5: Commit.** Commit as `feat(oauth): require PKCE and refresh replay protection`.

### Task 4: Final zero-warning and coordinated verification

- [ ] Run `manage.py check --deploy` on final merged code. Require none of W001/W003/W004/W005/W006/W007/W008/W010 and no oauth2_provider.E001. Record any unrelated separately silenced checks without changing them.
- [ ] Run complete Passport Django tests, frontend unit/typecheck/build, Flake8, pip check, migration consistency, and `git diff --check`.
- [ ] Run complete Controller, Dashboard, and Grafana relevant suites against final code. Before mandatory PKCE, make a genuine loopback-only integration attempt with actual Passport and each client's real begin/callback flow under isolated temporary settings/databases and nonmandatory PKCE; independently prove S256 for all three clients. Mocked suites do not satisfy this gate. If a prerequisite is unavailable, report the integration gate BLOCKED with the attempted evidence rather than claiming completion.
- [ ] Confirm no deployment files, Manager changes, compatibility branches, local Go replace, or internal-mode removal appears in any diff.
- [ ] Record and enforce this rollout order: release PKCE clients and row-locking Controller first; retire old Controller replicas; verify real S256 login while Passport still permits nonmandatory PKCE; then block Passport token traffic and drain/stop every old Passport token writer (web replicas, workers, and operational jobs). With no old writer running, apply DOT checksum migrations followed by `0008`. Start only the hashed-storage, restricted Passport version with traffic still blocked. Before opening traffic, query both `oauth2_provider_accesstoken` and `oauth2_provider_refreshtoken` and require `COUNT(*) = 0` for both `token <> ''` and `token_checksum IS NULL OR token_checksum = ''`; otherwise keep traffic closed and remediate under the same stopped-writer barrier. Never resume old writers. A controlled second redaction, if needed, must also finish before the same SQL verification and traffic gate and is not a substitute for stopping old writers. Existing sessions may be re-established by fresh login; no grace-period compatibility is added.
- [ ] After opening traffic, separately complete live Controller, Dashboard, and Grafana browser logins plus existing Token/Bearer, refresh rotation/replay, client-credentials, and service-message acceptance. Pre-enablement integration does not replace this post-rollout gate.
