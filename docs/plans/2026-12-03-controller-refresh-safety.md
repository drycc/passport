# Controller Refresh Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent normal concurrent Controller Token refreshes from replaying stale Passport refresh tokens and ensure authentication uses the latest access token.

**Architecture:** Use a blocking primary-database row lock inside the existing Token model method, re-read and recheck expiry after locking, synchronize caller state, and use client-secret-post with finite OIDC request timeouts. Authentication refreshes before userinfo/cache access.

**Tech Stack:** Django ORM transactions, PostgreSQL, social-core OIDC, Django REST Framework, transaction/concurrency tests.

**Spec:** `docs/specs/2026-12-03-rfc9700-security-migration-design.md`

## Global Constraints

- Start from current Controller remote `main`; do not repeat the merged Password Grant removal.
- No new model fields, migrations, Service classes, deployment/CI changes, compatibility branches, or nonzero Passport refresh grace period.
- Lock one Token primary key using `select_for_update()` on `default`; do not use `skip_locked`, `nowait`, or the existing CacheLock for this strict refresh path.
- `REFRESH_TOKEN_GRACE_PERIOD_SECONDS=0`; rare cross-system response loss may require fresh login.
- Preserve browser OIDC, existing Controller Token/Bearer authentication, refresh rotation, and client-credentials.

## Review Focus

- Two stale ORM instances must produce only one upstream refresh and agree on the new OAuth state: Task 1 tests both sequential stale reuse and real threads.
- Replica reads must not bypass the row lock or current state: Task 1 asserts `default` explicitly.
- Missing client authentication or an unbounded OIDC call must not hold/fail the refresh chain unexpectedly: Task 2 tests form and timeout.
- Old access tokens must not be used or cached after rotation: Task 3 proves refresh→userinfo→cache ordering.
- Exceptions must release the transaction lock without partial writes: Task 1 includes failure/retry coverage.

---

### Task 1: Add primary-row refresh locking and caller synchronization

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/models/base.py`
- Test: `rootfs/api/tests/test_token.py`

**Interfaces:** Keep `Token.refresh_token()` return type unchanged. Inside it, lock `Token.objects.using('default').select_for_update()` under `transaction.atomic(using='default')`, synchronize `self.oauth/self.updated`, reuse a nonexpired locked row, otherwise refresh and save the locked row with `update_fields=['oauth','updated']`, then synchronize the caller again.

- [ ] **Step 1: Write failing tests first.** Add: (a) two stale instances R0→R1 with only one upstream call and identical instance/DB state; (b) real `DryccTransactionTestCase` + ThreadPoolExecutor concurrent refresh with one upstream call, bounded waits, and worker connection cleanup; (c) nonexpired locked-row reuse; (d) upstream exception leaves no partial state and a later retry succeeds; (e) ORM spy proves lock/read uses `default` under replica routing.
- [ ] **Step 2: Verify RED.** Run `rootfs/api/tests/test_token.py`; expect repeated upstream calls/stale caller state before implementation. Concurrency failure must be a real assertion, not an unbounded hang.
- [ ] **Step 3: Implement the minimal model method.** Use a blocking row lock, perform a second expiry check after locking, save the current row, and synchronize both paths. Keep remote refresh inside the per-row transaction; Task 2 bounds its HTTP time.
- [ ] **Step 4: Verify GREEN.** Run focused token tests and existing authentication tests; expect PASS without changing unrelated model fields.
- [ ] **Step 5: Commit.** Commit as `fix(auth): serialize controller token refreshes`.

### Task 2: Add confidential-client authentication and finite OIDC timeout

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/apps_extra/social_core/backends.py`
- Modify: `rootfs/api/settings/production.py`
- Test: `rootfs/api/tests/test_backends.py` or closest existing OIDC test module

**Interfaces:** `DryccOIDC.refresh_token()` calls `get_key_and_secret()` once and sends `grant_type`, `client_id`, `client_secret`, and current `refresh_token` via form `data=`. Set `SOCIAL_AUTH_DRYCC_REQUESTS_TIMEOUT=30` using social-core's supported backend timeout setting.

- [ ] **Step 1: Write failing request tests.** Mock OIDC discovery and refresh HTTP. Assert POST URL, exact form fields including secret, unchanged grant/token, response write-back, and effective timeout value. Prove omitted secret cannot satisfy the test fixture.
- [ ] **Step 2: Verify RED.** Run the focused backend test; expect missing secret/timeout before implementation.
- [ ] **Step 3: Implement.** Add the form secret and backend timeout setting only; do not switch to JSON/query or add Basic credentials redundantly.
- [ ] **Step 4: Verify GREEN.** Run focused backend tests and token refresh tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(auth): authenticate and bound oidc refresh requests`.

### Task 3: Refresh before userinfo and authentication caching

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/authentication.py`
- Test: `rootfs/api/tests/test_authentication.py`

**Interfaces:** Expired Controller Token path calls `token.refresh_token()` first, then `OauthCacheManager.get_user(token.oauth['access_token'])`, then writes the user cache with the new `expires_in` and returns the current key.

- [ ] **Step 1: Write failing tests.** Use an expired token and a fake refresh that installs A1/R1. Assert userinfo receives A1 not A0; cache write follows refresh and uses the new TTL; nonexpired tokens never refresh; failed refresh does not write a user cache.
- [ ] **Step 2: Verify RED.** Run focused authentication tests; expect old-access-token/order assertions to fail.
- [ ] **Step 3: Implement.** Reorder the existing expired branch only; preserve Manager status checks and Bearer behavior.
- [ ] **Step 4: Verify GREEN.** Run focused authentication plus token tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(auth): use refreshed access tokens for authentication`.

### Task 4: Controller-wide and real-Passport verification

- [ ] Run complete `api + scheduler.tests` with local PostgreSQL/Valkey and project-declared dependencies, plus Flake8 and `git diff --check`.
- [ ] Verify concurrency tests show one upstream request and no family revocation under normal rotation. Keep test logs free of unhandled thread errors.
- [ ] With Passport rotation/replay behavior available, test normal R0→R1→R2, stale replay rejection, and fresh browser-login recovery. Do not add a grace period.
- [ ] Confirm no deployment files, schema migrations, compatibility branches, or unrelated workspace files are included.
- [ ] Record rollout requirement: deploy all updated Controller replicas before enabling Passport replay protection; old replicas do not share the new lock.
