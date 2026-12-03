# RFC 9700 Client PKCE Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Controller, Dashboard, and Grafana perform valid S256 PKCE authorization-code flows before Passport requires PKCE.

**Architecture:** Use social-core/Authlib built-in PKCE rather than custom cryptography or verifier storage. Align Dashboard's social-auth dependency with the current project generation, then enable the same backend setting used by Controller. Test observable begin and callback HTTP contracts.

**Tech Stack:** Django, social-auth-app-django 7.2.x/social-core 6.x, Authlib, Django test client, unittest/IsolatedAsyncioTestCase.

**Spec:** `docs/specs/2026-12-03-rfc9700-security-migration-design.md`

## Global Constraints

- Start every repository from its current remote `main`; the previous Password Grant removal is already merged and must not be repeated.
- Manager is retired and excluded. PKCE scope is exactly Controller, Dashboard, Grafana.
- No deployment/CI/Docker/Makefile changes, compatibility branches, custom PKCE helpers, or changes to Passport `internal` applications.
- Do not pin implementation tests to a version-specific session key such as `drycc_code_verifier`; assert the actual begin challenge and callback verifier.
- Use project-declared dependencies for tests, not a known-stale local virtualenv.

## Review Focus

- Missing or lowercase PKCE methods must not pass: every task asserts exact `S256`.
- A callback from a different/lost browser session must fail rather than authenticate: Tasks 1–3 include negative session coverage.
- Dependency alignment must not remove OIDC nonce/userinfo/ID-token behavior: Tasks 1–3 retain existing callback controls.
- Verifier must never appear in the authorization URL: every begin test asserts absence.
- Existing Controller key/token and Grafana Basic-auth contracts must survive: Tasks 2–3 test them explicitly.

---

### Task 1: Align Dashboard social-auth and enable PKCE

**Repository:** `../dashboard`

**Files:**
- Modify: `rootfs/requirements.txt`
- Modify: `rootfs/api/settings/production.py`
- Test: `rootfs/api/tests/test_login.py`

**Interfaces:** Declare `social-auth-app-django==7.2.0` and set `SOCIAL_AUTH_DRYCC_USE_PKCE=True` for active backend `DryccOIDC` (`name='drycc'`). No custom OIDC inheritance shim.

- [ ] **Step 1: Write failing begin/callback tests.** Begin must produce a 302 with nonempty `code_challenge`, exact `S256`, state, nonce, client ID, redirect URI, scope, and no `code_verifier`. Callback must POST a verifier satisfying `base64url(SHA256(verifier)).rstrip('=') == begin_challenge`, with authorization_code/code/redirect URI intact. Add lost-session negative coverage.
- [ ] **Step 2: Verify RED.** Run `rootfs/api/tests/test_login.py` using the current declared dependencies before changing settings; expect missing PKCE parameters. Do not patch PKCE generation in the test.
- [ ] **Step 3: Implement.** Align the dependency, install with the project's isolated dependency workflow, and enable the setting. Keep `backend.py` unchanged unless the aligned upstream version proves a concrete incompatibility; report rather than add a compatibility branch.
- [ ] **Step 4: Verify GREEN and regressions.** Run focused login tests and the complete Dashboard backend suite. Confirm callback still establishes an authenticated session and existing bearer/pipeline tests pass.
- [ ] **Step 5: Commit.** Commit requirements/settings/tests as `feat(auth): enable PKCE for dashboard oidc`.

### Task 2: Enable Controller PKCE

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/tests/test_login.py`

**Interfaces:** Set `SOCIAL_AUTH_DRYCC_USE_PKCE=True`; retain existing custom do_auth/do_complete, OIDC backend, and OauthCacheManager.

- [ ] **Step 1: Write failing begin/callback tests.** Cover the same S256/challenge/verifier contract as Task 1 using `/v2/login/drycc/` and `/v2/complete/drycc/`; assert existing state/key flow and successful cached token creation. Add wrong/lost-session failure without a usable Controller Token.
- [ ] **Step 2: Verify RED.** Run the new test module with project-declared dependencies; expect missing challenge before the setting change.
- [ ] **Step 3: Implement.** Add only the backend setting; do not modify verifier generation, session handling, or callback views.
- [ ] **Step 4: Verify GREEN and regressions.** Run focused login tests, existing authentication/token tests, then complete `api + scheduler.tests` using local PostgreSQL/Valkey and the prepared project environment.
- [ ] **Step 5: Commit.** Commit as `feat(auth): enable PKCE for controller oidc`.

### Task 3: Enable Grafana Authlib PKCE

**Repository:** `../grafana`

**Files:**
- Modify: `rootfs/usr/share/grafana/oauth2/main.py`
- Create: `tests/test_oauth2_pkce.py`

**Interfaces:** Existing OIDC `client_kwargs` becomes `{'scope': 'openid profile email', 'code_challenge_method': 'S256'}`. Existing authorize_redirect/authorize_access_token calls remain unchanged.

- [ ] **Step 1: Write failing async round-trip test.** Use `unittest.IsolatedAsyncioTestCase` and mocked external HTTP. Assert authorization redirect has exact S256/nonempty challenge/no verifier; derive challenge from the same session verifier; callback token POST contains that verifier, code, authorization_code grant, unchanged redirect URI, and Basic client authentication; callback consumes state.
- [ ] **Step 2: Verify RED.** Run `python -m unittest tests.test_oauth2_pkce -v`; expect missing PKCE before the production config change. Stub runtime-only modules/argv without supplementing PKCE in the test itself.
- [ ] **Step 3: Implement.** Add the single `code_challenge_method` entry. Do not modify callback, Helm, or client type.
- [ ] **Step 4: Verify GREEN and regressions.** Run the new test and complete Grafana test/style suite using the actual declared Authlib environment.
- [ ] **Step 5: Commit.** Commit as `feat(auth): enable PKCE for grafana oidc`.

### Task 4: Client-wide verification and rollout evidence

- [ ] Run all three repositories' complete relevant suites on current remote-main-based branches and `git diff --check`.
- [ ] Verify no deployment files, Manager changes, compatibility branches, custom PKCE helpers, or unrelated files appear in the diffs.
- [ ] With Passport still nonmandatory PKCE, run fresh begin/callback integration checks for all three clients and prove S256 works before Passport Task 3 enables the requirement.
- [ ] Record rollout order: Controller/Dashboard/Grafana client releases before Passport `PKCE_REQUIRED=True`.
