# Password Grant Removal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove OAuth Password Grant from Controller, Workflow CLI, controller-sdk-go, and Passport while retaining existing browser authorization-code login and token-based CI authentication.

**Architecture:** Reuse the existing Controller browser Location/key flow and existing SDK token headers. Add a clean native environment configuration path to Workflow CLI; remove password parameters and branches rather than adding compatibility shims. Keep Passport's `internal` mixed-application type for authorization-code, refresh, and client-credentials.

**Tech Stack:** Django/DRF, django-oauth-toolkit 3.4.1, Go, Cobra, Workflow CLI settings, Go `httptest`.

**Spec:** `docs/specs/2026-12-02-application-code-fixes-design.md`

## Global Constraints

- Repositories: `passport`, `../controller`, `../workflow-cli`, `../controller-sdk-go`, and current documentation in `../website`.
- Do not modify charts, Dockerfiles/entrypoint scripts, CI configuration, Makefile deployment logic, or other deployment files.
- No compatibility aliases, deprecated password parameters, legacy password-response branches, or new application feature switches.
- Preserve browser OIDC, existing Controller Tokens, Passport Bearer auth, refresh-token behavior, client-credentials, and Passport `internal` mixed applications.
- The unchanged Workflow CLI Docker entrypoint may still write its existing temporary profile; no-profile/read-only guarantees apply to the native Go environment path.
- SDK and CLI are separate Go modules. Coordinated local tests use a temporary Go workspace containing both modules; never commit a local `replace`. Before the CLI release, publish the SDK change and update the CLI's `controller-sdk-go` dependency to that released version.

## Review Focus

- Environment variables must not silently select stale profile credentials; Task 1 tests one-sided variables and precedence.
- Browser polling must distinguish pending 404 from terminal failures; Task 3 tests pending→success, terminal status, transport error, and timeout.
- Removing Controller password code must not remove the shared AuthTokenView/cache or client-credentials; Tasks 4–6 preserve them with tests.
- Passport's `internal` type must not bypass the Password Grant ban; Task 6 tests both password and internal Applications.
- Current user docs must not instruct users to use removed `-u/-p` flags; Task 7 checks current examples without rewriting historical releases.

---

### Task 1: Native Workflow CLI environment authentication

**Repository:** `../workflow-cli`

**Files:**
- Modify: `pkg/settings/settings.go`
- Test: `pkg/settings/settings_test.go`
- Modify where required by save behavior: `internal/commands/workspaces.go`, its tests

**Interfaces:** Environment mode uses existing `DRYCC_TOKEN` and `DRYCC_ENDPOINT`, plus `DRYCC_SSL_VERIFY`, optional `DRYCC_USER`, `DRYCC_WORKSPACE`, and `DRYCC_RESPONSE_LIMIT`. No aliases are added. `Settings` carries an unexported read-only marker used by `Save`.

- [ ] **Step 1: Write failing tests.** Cover pure environment without profile; environment precedence over an existing profile; either variable alone errors; malformed bool/int errors; SSL defaults true; optional username/workspace/limit; and `Save` in environment mode errors instead of writing token JSON. With neither trigger variable, existing profile load/save behavior remains unchanged.
- [ ] **Step 2: Verify failure.** Run `go test ./pkg/settings`; expect missing-environment behavior failures.
- [ ] **Step 3: Implement the clean environment path.** If either trigger exists, require both and do not read/mix a profile. Construct `drycc.New(verifySSL, endpoint, token)` in memory, set UserAgent and defaults, parse optional values strictly, and mark the result read-only. Otherwise use the current profile path. Make workspace switching report use of `DRYCC_WORKSPACE` for read-only settings.
- [ ] **Step 4: Verify pass.** Run `go test ./pkg/settings ./internal/commands ./internal/loader`; expect PASS.
- [ ] **Step 5: Commit.** Commit as `feat(cli): authenticate ci runs with environment tokens`.

### Task 2: Remove password authorization from controller-sdk-go

**Repository:** `../controller-sdk-go`

**Files:**
- Modify: `auth/auth.go`
- Modify: `api/auth.go`
- Test: `auth/auth_test.go`

**Interfaces:** `auth.Login(c *drycc.Client) (string, error)` performs only the existing empty-body browser login and returns the Location URL. Password request/response structs and password branches are deleted. `auth.Token` and `api.AuthTokenResponse` remain unchanged.

- [ ] **Step 1: Rewrite failing tests.** `TestLogin` covers only empty-body POST and Location return; remove password-success expectations and add assertions that no username/password JSON exists in any login request. Token exchange tests remain unchanged.
- [ ] **Step 2: Verify failure/compile break.** Run `go test ./auth`; expect the old signature/password path to violate the new test contract.
- [ ] **Step 3: Implement.** Remove username/password parameters, JSON credential request handling, and unused API types; keep redirect suppression and Token polling API.
- [ ] **Step 4: Verify pass.** Run `go test ./auth ./...`; expect PASS after the CLI caller is updated in Task 3 if cross-repository local replacement is needed.
- [ ] **Step 5: Commit.** Commit as `refactor(sdk): remove password grant login`.

### Task 3: Use browser-only login throughout Workflow CLI

**Repository:** `../workflow-cli`

**Files:**
- Modify: `internal/parser/auth.go`, `internal/parser/tokens.go`
- Modify: `internal/commands/auth.go`, `internal/commands/token.go`, `internal/commands/commands.go`
- Test: `internal/commands/auth_test.go`, `internal/commands/token_test.go`, parser tests

**Interfaces:** `Login(controller string, sslVerify bool) error`; `TokensAdd(c *drycc.Client, alias, confirm string, render bool)`. Both call SDK `auth.Login(c)` and use browser login. Polling treats 404 as pending until timeout, validates 200 token payloads, and fails immediately on other statuses, malformed responses, or transport errors.

- [ ] **Step 1: Write failing tests.** Parser accepts login/tokens-add without `-u/-p` and exposes no password flags. Restore the skipped login test with injected browser opener and controlled polling. Cover Location without key, pending 404→200, non-404 failure, malformed success, transport failure, timeout, and no nil-token rendering.
- [ ] **Step 2: Verify failure.** Run focused command/parser tests; expect old flags, signature, and polling behavior failures.
- [ ] **Step 3: Implement.** Remove password flags/parameters/conditionals, always open the existing browser URL, validate its `key`, and return explicit terminal/timeout errors. Keep confirmation and token-print-once behavior, using alias rather than username in messages.
- [ ] **Step 4: Verify pass.** Run `go test ./internal/commands ./internal/parser ./pkg/settings` using the temporary Go workspace that selects the sibling SDK checkout; expect PASS. Do not add a local `replace` to `go.mod`.
- [ ] **Step 5: Commit.** Commit as `refactor(cli): use browser login instead of passwords`.

### Task 4: Remove Controller's Password Grant proxy

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/views/auth.py`
- Modify: `rootfs/api/serializers/__init__.py`
- Create or modify: `rootfs/api/tests/test_auth.py`

**Interfaces:** `AuthLoginView.login` generates the existing key and always returns `_create_browser_response(key)`. `_create_interactive_response` and `AuthSerializer` are deleted. `AuthTokenView`, cache manager, URLs, and token models remain unchanged.

- [ ] **Step 1: Write failing tests.** Empty and legacy-looking request bodies both produce only the browser 302 with a valid 32-hex key; patch `requests.post` to prove no Password Grant request occurs. Cover pending unknown key 404 and successful cached key→Controller Token creation; retain direct OAuth-bundle POST, Bearer, Token, and client-credentials tests.
- [ ] **Step 2: Verify failure.** Run `python manage.py test api.tests.test_auth api.tests.test_authentication api.tests.test_token` in the project's established test environment; expect current password branch to fail the new assertions.
- [ ] **Step 3: Implement.** Delete the interactive password method/serializer and clean only imports that become unused. Do not remove `AuthTokenView` or browser cache methods.
- [ ] **Step 4: Verify pass.** Re-run the same tests; expect PASS.
- [ ] **Step 5: Commit.** Commit only owned auth files as `refactor(auth): remove password grant proxy`; do not include existing unrelated dirty files.

### Task 5: Fix Controller Passport header cache consistency

**Repository:** `../controller`

**Files:**
- Modify: `rootfs/api/clients.py`
- Test: `rootfs/api/tests/test_clients.py`

**Interfaces:** `PassportAPI.headers` always returns the same `dict[str, str]` on cache hit and miss. A single helper builds Authorization, JSON Content-Type, and Drycc User-Agent from a token.

- [ ] **Step 1: Write failing tests.** For cached and newly fetched tokens, assert equal header dictionaries and that `send_message` passes them to a JSON POST `/messages/`; verify token body/scope and 201 behavior with mocks.
- [ ] **Step 2: Verify failure.** Run `python manage.py test api.tests.test_clients`; expect cache-hit string/mapping failure.
- [ ] **Step 3: Implement.** Factor the existing header dictionary construction and call it on both branches; do not change scope names or service endpoints.
- [ ] **Step 4: Verify pass.** Re-run client and alert/task tests; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(api): return consistent passport headers from cache`.

### Task 6: Disable Password Grant in Passport

**Repository:** `passport`

**Files:**
- Modify: `rootfs/api/settings/production.py`
- Create: `rootfs/api/tests/test_password_grant.py`

**Interfaces:** `OAUTH2_PROVIDER['COMPLIANT_BCP_RFC9700_PASSWORD_GRANT'] = True`; all other OAuth behavior and `Application.GRANT_INTERNAL` remain unchanged.

- [ ] **Step 1: Write failing tests.** For both `authorization_grant_type='password'` and `'internal'`, valid user/client password requests return 400 `unauthorized_client` and create no AccessToken. Metadata no longer advertises `password` but retains authorization-code/client-credentials. Existing client-credentials service message creation still returns 201.
- [ ] **Step 2: Verify failure.** Run the new module with temporary SQLite settings; expect current password issuance to fail the new assertions.
- [ ] **Step 3: Implement.** Enable only the library's Password Grant restriction. Do not enable other RFC 9700 flags or remove mixed applications.
- [ ] **Step 4: Verify pass.** Run the new tests plus `TestUserMessageViews.test_service_message_create`; expect PASS.
- [ ] **Step 5: Commit.** Commit as `feat(oauth): disable password grant issuance`.

### Task 7: Update current user and SDK documentation

**Repositories:** `../workflow-cli`, `../controller-sdk-go`, `../website`

**Files:**
- Modify: `workflow-cli/README.md`
- Modify: `controller-sdk-go/README.md`, `controller-sdk-go/drycc.go` package example
- Modify current English/Chinese website login, deployment, and metrics examples identified in the spec research; leave historical versioned API documents as history.

**Interfaces:** Interactive examples use browser login without `-u/-p`. CI examples use `DRYCC_TOKEN`, `DRYCC_ENDPOINT`, optional `DRYCC_WORKSPACE`, and no password login/profile requirement in the native CLI. SDK examples show direct token construction or the complete browser `Login` then `Token` flow.

- [ ] **Step 1: Add documentation checks.** Search current docs for removed login/tokens-add password syntax and incorrect SDK `client.Token = auth.Login(...)` examples; define the expected replacements before editing.
- [ ] **Step 2: Update docs.** Document environment values, workspace/app needs, token-print-once behavior, and that raw Controller tokens are passed directly. Do not document compatibility aliases or removed flags.
- [ ] **Step 3: Verify.** Re-run targeted searches and relevant documentation checks; expect no current example to instruct Password Grant use.
- [ ] **Step 4: Commit per repository.** Commit documentation separately from implementation commits.

### Task 8: Coordinated verification and rollout evidence

- [ ] Run complete Workflow CLI and SDK Go test suites, Controller focused auth/client/authentication/token tests, and the complete Passport suite plus frontend/backend plan verification.
- [ ] Run `git diff --check` and review per-repository status/diffs; exclude existing unrelated Controller/CLI workspace files and confirm no deployment file changed.
- [ ] Record the required rollout order: SDK release → update the CLI's SDK dependency and release CLI → Controller deployment → Passport Password Grant restriction. Existing tokens are not revoked by this change.
- [ ] Confirm the final Passport deploy check no longer reports W002; other RFC 9700 warnings are outside this plan.
