# Passport Backend Code Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Repair Passport backend security and correctness defects without changing deployment or CI files.

**Architecture:** Keep the existing Django/DRF structure. Use django-oauth-toolkit permissions instead of custom token lookup, purpose-specific Django token generators, JSON Celery messages, explicit outbound-request guards, and focused regression tests.

**Tech Stack:** Django 5.2, DRF, django-oauth-toolkit 3.4.1, Celery, Requests, PostgreSQL/SQLite test settings.

**Spec:** `docs/specs/2026-12-02-application-code-fixes-design.md`

## Global Constraints

- Repository: `/home/duanhongyi/Sources/passport`; application files live under `rootfs/`.
- Do not modify `charts/`, `.woodpecker/`, Dockerfiles, `Makefile`, or deployment environment handling.
- Keep the local-development `SECRET_KEY` fallback and Passport's `internal` mixed-application mode unchanged.
- Password Grant removal is owned by `2026-12-02-password-grant-removal.md`, not this plan.
- Existing tests must remain green; use real Bearer requests when testing OAuth permissions rather than `force_authenticate` alone.

## Review Focus

- Active users and cross-purpose tokens must never obtain an activation session; Task 1 tests both.
- Blank scopes, expired tokens, and wrong scopes must fail closed while sessions continue working; Tasks 3–5 test the matrix.
- Rolled-back messages must not enqueue work and failed social-identity creation must not leave a user; Tasks 6–7 use transaction tests.
- Webhook DNS results and hCaptcha failures must not become unrestricted internal requests or hanging registration; Tasks 8 and 10 test failures.
- Logs must not contain path/query credentials; Task 11 tests sensitive routes and ordinary query strings.

---

### Task 1: Purpose-specific account tokens

**Files:**
- Modify: `rootfs/api/utils.py`
- Modify: `rootfs/api/views/web.py`
- Modify: `rootfs/api/views/api.py`
- Test: `rootfs/api/tests/test_views.py`, `rootfs/api/tests/test_utils.py`

**Interfaces:** Produce `activation_token_generator` and `account_update_token_generator`; each extends Django's full password-reset hash material with a distinct purpose. Existing `token_generator` imports are replaced by the flow-specific instance.

- [ ] **Step 1: Write failing tests.** Add `test_activate_account_rejects_active_user_without_session`, `test_activation_and_update_tokens_are_not_interchangeable`, and keep valid inactive activation/update success tests. Assert active activation redirects to `/user/activate/fail/` and `_auth_user_id` is absent even with a freshly generated token.
- [ ] **Step 2: Verify failure.** Run `PYTHONPATH=/tmp/opencode:. ../.venv/bin/python manage.py test --settings=passport_sqlite_test_settings api.tests.test_views.TestActivateAccount api.tests.test_views.TestUpdateAccountView`; expect active/cross-purpose failures.
- [ ] **Step 3: Implement.** Build on `PasswordResetTokenGenerator._make_hash_value()` via `super()`, add a fixed purpose string, and reject `user.is_active` in `ActivateAccount`. Update all producers/consumers.
- [ ] **Step 4: Verify pass.** Re-run Step 2 plus `api.tests.test_utils`; expect PASS.
- [ ] **Step 5: Commit.** `git add rootfs/api && git commit -m "fix(api): isolate and strengthen account tokens"`.

### Task 2: Host allowlist and exact CORS origins

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/tests/test_security.py`
- Modify: `rootfs/api/tests/test_utils.py`

**Interfaces:** `PLATFORM_DOMAIN` produces `ALLOWED_HOSTS=[f'.{PLATFORM_DOMAIN}']`; without it use `['localhost', '127.0.0.1', 'testserver']`. `CORS_ALLOW_ALL_ORIGINS=False`; `CORS_ALLOWED_ORIGINS` is a trimmed, nonempty, comma-separated environment list.

- [ ] **Step 1: Write failing tests.** Test bare/subdomain acceptance and attacker-domain rejection under `ALLOWED_HOSTS=['.example.com']`; test default local `testserver`; test credentialed preflight only for an explicitly allowed origin and no allow-origin header for a rejected origin.
- [ ] **Step 2: Verify failure.** Run the new test module with the temporary SQLite settings; expect current wildcard/CORS behavior to fail assertions.
- [ ] **Step 3: Implement settings.** Use Django's leading-dot host syntax and exact CORS origins; preserve existing credentials/header/method lists. Add explicit host overrides to utility tests that use `example.com`.
- [ ] **Step 4: Verify pass.** Run `test_security` and `test_utils`; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): restrict request hosts and CORS origins`.

### Task 3: Default OAuth scopes and secure credential generation

**Files:**
- Modify: `rootfs/api/models.py`, `rootfs/api/oauth2_validators.py`
- Modify: `rootfs/api/management/commands/create_oauth2_application.py`
- Create: `rootfs/api/migrations/0007_application_allowed_scopes_default.py`
- Create: `rootfs/api/tests/test_oauth_scopes.py`
- Modify: `rootfs/api/tests/test_create_oauth2_application.py`, `rootfs/api/tests/test_views.py`

**Interfaces:** Export `DEFAULT_ALLOWED_SCOPES = 'openid email profile'` from `api.models`. Blank model/command values and blank validator input use that value. The migration depends on `0006`, alters the default, and fills remaining blank records. Credential fallback uses `secrets.choice`.

- [ ] **Step 1: Write failing tests.** Prove a blank-scope client cannot acquire `passport:message`; an explicit `allowed_scopes='passport:message'` client can; omitted management-command scopes persist the default; and fallback credentials remain nonempty at their configured lengths. Set the existing service-message fixture's allowed scopes explicitly.
- [ ] **Step 2: Verify failure.** Run the new scope tests and management tests; expect blank-scope privilege and default persistence assertions to fail.
- [ ] **Step 3: Implement.** Apply the shared default consistently, write the migration without importing mutable current model logic into historical data migration, and replace `random` with `secrets`.
- [ ] **Step 4: Verify pass.** Run both test modules and `makemigrations --check --dry-run`; expect PASS and no model changes.
- [ ] **Step 5: Commit.** Commit as `fix(api): default oauth applications to basic scopes`.

### Task 4: Enforce user-info scopes and hide token secrets

**Files:**
- Modify: `rootfs/api/views/api.py`
- Modify: `rootfs/api/serializers.py`
- Test: `rootfs/api/tests/test_views.py`, `rootfs/api/tests/test_serializers.py`

**Interfaces:** `UserDetailView` and `UserEmailView` use `IsAuthenticatedOrTokenHasScope` with existing `required_scopes=['openid']`. `UserTokensSerializer` exposes only `id`, `application`, `expires`, `scope`, `created`, `updated`.

- [ ] **Step 1: Write failing tests.** Create real unexpired AccessTokens and call using `HTTP_AUTHORIZATION='Bearer ...'`: openid permits GET/PUT info and GET email; profile-only is rejected; session requests still pass. Assert token-list keys equal the metadata set and known raw token text is absent from the response body.
- [ ] **Step 2: Verify failure.** Run `TestUserDetailView`, `TestUserTokensView`, and new email/scope tests; expect missing scope enforcement and secret-field assertions to fail.
- [ ] **Step 3: Implement.** Apply the framework permission and explicit serializer fields; do not change OAuth `/oauth/token/` responses.
- [ ] **Step 4: Verify pass.** Re-run the same tests and serializer tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): enforce profile scopes and redact token listings`.

### Task 5: Bearer-only create-only service messages

**Files:**
- Modify: `rootfs/api/views/api.py`
- Delete: `rootfs/api/permissions.py`
- Test: `rootfs/api/tests/test_views.py`

**Interfaces:** `ServiceMessageViewSet` is `CreateModelMixin + GenericViewSet`, uses `TokenHasScope`, and declares `required_scopes=['passport:message']`. POST JSON with `username` still returns 201.

- [ ] **Step 1: Write failing tests.** With a real client-credentials token, assert POST succeeds; wrong/expired/session credentials fail; GET `/messages/` returns 405 and detail mutation routes are absent/404.
- [ ] **Step 2: Verify failure.** Run the service-message tests; expect current ModelViewSet methods and custom raw-token permission to violate the contract.
- [ ] **Step 3: Implement.** Use framework scope validation via `request.auth`, remove the custom permission module, and retain the existing serializer/user mapping.
- [ ] **Step 4: Verify pass.** Re-run the service-message tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): make service messages bearer-only and create-only`.

### Task 6: JSON Celery payloads and post-commit dispatch

**Files:**
- Modify: `rootfs/api/settings/celery.py`, `rootfs/api/signals.py`, `rootfs/api/tasks.py`
- Test: `rootfs/api/tests/test_tasks.py`

**Interfaces:** `send_notification(self, message_id: int)` fetches `Message` by primary key; missing IDs log and return. The signal registers `transaction.on_commit` with the ID. Celery task/result serialization and accepted content are JSON only.

- [ ] **Step 1: Write failing tests.** Assert the queued argument is an integer, not a Message; use `captureOnCommitCallbacks(execute=False)` to prove no dispatch before commit and `execute=True` to prove one dispatch after commit. Test missing ID no-op and existing channel-preference behavior using the ID interface. Assert pickle content is not accepted.
- [ ] **Step 2: Verify failure.** Run `api.tests.test_tasks`; expect model-payload/eager-signal failures.
- [ ] **Step 3: Implement.** Pass IDs, fetch with related user, dispatch on commit, and remove pickle serializer/content configuration.
- [ ] **Step 4: Verify pass.** Re-run task tests plus message creation tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): dispatch JSON notification tasks after commit`.

### Task 7: Atomic and validated OAuth account creation

**Files:**
- Modify: `rootfs/api/views/api.py`
- Test: `rootfs/api/tests/test_views.py`

**Interfaces:** `_create_oauth_user` validates a normalized User with `full_clean()` and `validate_password()`, then saves User and UserSocialAuth inside one `transaction.atomic()`. DRF `ValidationError` remains the public failure type.

- [ ] **Step 1: Write failing tests.** Assert reserved `drycc`, malformed email, and configured password-validator failures create no user. Patch `UserSocialAuth.objects.create` to fail and assert the new User is rolled back and no login session is created.
- [ ] **Step 2: Verify failure.** Run `TestOAuthPendingAndCreateView`; expect reserved-name and rollback assertions to fail.
- [ ] **Step 3: Implement.** Normalize fields, set password before model validation, validate, and write both objects atomically; convert Django validation/integrity failures to controlled DRF errors without losing existing specific email/pending errors.
- [ ] **Step 4: Verify pass.** Re-run OAuth creation and callback tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): validate oauth users and atomically link identities`.

### Task 8: Constrain webhook delivery

**Files:**
- Modify: `rootfs/api/serializers.py`, `rootfs/api/utils.py`
- Test: `rootfs/api/tests/test_utils.py`, `rootfs/api/tests/test_serializers.py`

**Interfaces:** Add `validate_webhook_url(value: str) -> str`; serializer and send path both call it. Allow only HTTP(S), no userinfo, and only hosts whose resolved addresses are all `ipaddress.is_global`.

- [ ] **Step 1: Write failing tests.** Cover literal loopback/private/link-local IPs, a mocked DNS result containing one private address, invalid scheme/userinfo, and valid public DNS. Prove redirects are not followed, environment proxies are disabled, timeout is 10 seconds, redirect responses raise, and logs contain only hostname.
- [ ] **Step 2: Verify failure.** Run webhook tests; expect current URLField/Requests behavior to fail the new assertions.
- [ ] **Step 3: Implement.** Resolve with `socket.getaddrinfo`, reject non-global results, use a `requests.Session` with `trust_env=False` and `allow_redirects=False`, revalidate at send time, and reject 3xx explicitly.
- [ ] **Step 4: Verify pass.** Re-run utility/serializer/task tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): restrict webhook destinations and redirects`.

### Task 9: Correct account-update and wrong-password responses

**Files:**
- Modify: `rootfs/api/views/api.py`
- Test: `rootfs/api/tests/test_views.py`

**Interfaces:** SMTP-pending profile update returns 202; immediate update returns 204. Wrong current password returns 400 with a controlled detail, not 401.

- [ ] **Step 1: Write failing tests.** Update the SMTP test to expect 202 and unchanged DB fields; add immediate 204 success, wrong-password 400/no password change, short password, missing fields, LDAP denial, and unauthenticated rejection.
- [ ] **Step 2: Verify failure.** Run user-detail/password tests; expect status and missing-branch failures.
- [ ] **Step 3: Implement.** Return the distinct status codes and replace `AuthenticationFailed` for wrong password with the existing client exception/validation style.
- [ ] **Step 4: Verify pass.** Re-run the same tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): distinguish pending profiles and password errors`.

### Task 10: Bound and validate hCaptcha verification

**Files:**
- Modify: `rootfs/api/forms.py`
- Create: `rootfs/api/tests/test_forms.py`

**Interfaces:** hCaptcha POST uses `timeout=(3, 5)` and all request/JSON/missing-key failures raise the existing captcha `ValidationError` with `code='captcha_invalid'`.

- [ ] **Step 1: Write failing tests.** Cover success, rejected token, timeout, connection error, non-JSON, and missing `success`; assert exact timeout and controlled error.
- [ ] **Step 2: Verify failure.** Run `api.tests.test_forms`; expect timeout/exception assertions to fail.
- [ ] **Step 3: Implement.** Add the timeout and exception conversion without changing the enabled/disabled captcha condition.
- [ ] **Step 4: Verify pass.** Re-run forms and registration tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): handle captcha verification failures`.

### Task 11: Redact credentials from access logs

**Files:**
- Modify: `rootfs/passport/gunicorn/config.py`, `rootfs/passport/gunicorn/logging.py`
- Create: `rootfs/api/tests/test_logging.py`

**Interfaces:** Ordinary access format uses method and path without raw request line/query. `Logging.access` suppresses `/user/activate/`, `/user/update/`, `/user/reset/`, and `/oauth/callback` paths.

- [ ] **Step 1: Write failing tests.** Patch the base `Logger.access`; assert sensitive paths never call it, health behavior remains, ordinary paths do, and `access_log_format` contains neither `%(r)s` nor query formatting.
- [ ] **Step 2: Verify failure.** Run `api.tests.test_logging`; expect raw request format/sensitive-path assertions to fail.
- [ ] **Step 3: Implement.** Use method/path formatting and explicit sensitive-prefix suppression.
- [ ] **Step 4: Verify pass.** Re-run logging tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): redact credentials from access logs`.

### Task 12: Backend-wide verification

- [ ] Run all Django tests with the available temporary SQLite settings, Flake8, `pip check`, `manage.py check --deploy`, and migration consistency.
- [ ] Expect all functional tests PASS and no missing migrations. Password Grant remains enabled until the coordinated removal plan reaches its Passport task; other existing RFC warnings are documented, not forced off.
- [ ] Run `git diff --check` and inspect the diff. Confirm no deployment file changed and all new tests are tracked.
