# Passport Frontend Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix Passport's confirmed XSS, error-handling, token-display, and asynchronous UI defects with executable frontend regression tests.

**Architecture:** Keep the current Vue 3/Vite application. Extract pure message-formatting helpers, centralize safe API error normalization, and use request versions plus explicit initialization state for async views.

**Tech Stack:** Vue 3, TypeScript, Vite, Axios, Vitest, Vue Test Utils, happy-dom.

**Spec:** `docs/specs/2026-12-02-application-code-fixes-design.md`

## Global Constraints

- Repository: `/home/duanhongyi/Sources/passport`; frontend root is `rootfs/web/`.
- Do not modify Dockerfiles, charts, CI, or other deployment files.
- The backend plan supplies HTTP 202 for pending profile updates, 204 for immediate updates, 400 for wrong current password, and token metadata without raw token fields.
- Do not add a second state library or broadly rewrite components.

## Review Focus

- Escaped HTML must remain inert after supported formatting is restored; Task 2 tests nested payloads and attribute injection.
- Interceptor failures must preserve the original AxiosError and never log passwords; Task 3 spies on console output.
- Slow/failed initialization and out-of-order responses must not overwrite user choices; Tasks 6–8 use deferred promises.
- Route reuse and unread changes must refresh real server state; Tasks 8–9 use router and mocked API tests.
- Token text must not remain in rendered DOM or delete dialogs; Task 5 checks rendered content.

---

### Task 1: Add the frontend test harness

**Files:**
- Modify: `rootfs/web/package.json`, `rootfs/web/package-lock.json`
- Create: `rootfs/web/vitest.config.ts`
- Create: `rootfs/web/tests/unit/smoke.spec.ts`

**Interfaces:** Add `npm run test:unit` → `vitest run`; Vitest uses the Vue plugin and `happy-dom` environment.

- [ ] **Step 1: Add a failing/smoke test and test script.** The smoke test imports a Vue component or pure helper and executes one meaningful assertion.
- [ ] **Step 2: Install declared test dependencies.** Use npm to add `vitest`, `@vue/test-utils`, and `happy-dom` as devDependencies and update the lockfile; do not edit lockfile entries manually.
- [ ] **Step 3: Verify the harness.** Run `npm run test:unit` and `./node_modules/.bin/vue-tsc --noEmit`; expect PASS.
- [ ] **Step 4: Commit.** Commit test setup as `test(web): add component unit test harness`.

### Task 2: Sanitize message content and action URLs

**Files:**
- Create: `rootfs/web/src/utils/messageContent.ts`
- Modify: `rootfs/web/src/views/MessageDetail.vue`
- Test: `rootfs/web/tests/unit/messageContent.spec.ts`

**Interfaces:** `formatMessageContent(content: string): string` escapes all input then restores only fixed `<b>`/`<code>` formatting. `safeActionUrl(value: string | undefined): string` allows relative URLs and HTTP(S), returning `''` otherwise.

- [ ] **Step 1: Write failing tests.** Assert `<img src=x onerror=...>`, SVG, script, attribute breakout, and malformed tags remain escaped; supported `<b>`/`<code>` still render. Reject `javascript:`, `data:`, protocol-relative, and credential-bearing URLs; accept `/messages/1` and `https://example.com/x`.
- [ ] **Step 2: Verify failure.** Run the new spec before using the helper; expect unsafe/current behavior or missing-module failure.
- [ ] **Step 3: Implement and integrate.** Use the helper for `parsedContent`, bind only sanitized action URLs, and add `rel='noopener noreferrer'` to the external action link.
- [ ] **Step 4: Verify pass.** Run the spec and production build; expect PASS and no unsafe `v-html` source path outside the formatter.
- [ ] **Step 5: Commit.** Commit as `fix(web): sanitize message content and action links`.

### Task 3: Repair API error handling and secret logging

**Files:**
- Modify: `rootfs/web/src/utils/axios.js`
- Create: `rootfs/web/src/utils/notify.js`
- Test: `rootfs/web/tests/unit/axios.spec.ts`

**Interfaces:** `notify.success(message: string)` and `notify.error(message: string)` wrap the existing browser alert. The response interceptor returns/rejects the original result/error and derives messages from string, array, or object bodies without assuming types.

- [ ] **Step 1: Write failing tests.** Exercise 400 string/object validation errors, 403 missing/non-string detail, 404 object/string, and a 401 redirect. Assert no `TypeError`, original rejection identity, correct notification, and no console output containing `old-secret`, `new-secret`, Authorization, or full response config.
- [ ] **Step 2: Verify failure.** Run the spec; expect current `ElMessage is not a function`, string-method, and sensitive-log failures.
- [ ] **Step 3: Implement.** Replace object-as-function calls, normalize details, remove full-response logging, and preserve rejection. Wrong-password 400 follows the normal validation-message path.
- [ ] **Step 4: Verify pass.** Run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): preserve api errors and redact request secrets`.

### Task 4: Correct AccountSetting behavior

**Files:**
- Modify: `rootfs/web/src/views/AccountSetting.vue`
- Test: `rootfs/web/tests/unit/accountSetting.spec.ts`

**Interfaces:** HTTP 202 displays confirmation-pending without calling `updateUser`; HTTP 204 commits local state. Email uses backend validation rather than the old regex. Password submit is disabled during mismatch/short/incomplete input.

- [ ] **Step 1: Write failing tests.** Mock account APIs: 202 shows pending and retains origin data; 204 shows saved; rejected updates/unlink are handled. Parameterize valid `user+tag@example.com`, uppercase, and long-TLD emails. Assert mismatch/short passwords are not submitted.
- [ ] **Step 2: Verify failure.** Run the spec; expect pending-state and valid-email failures.
- [ ] **Step 3: Implement.** Use async request state, distinguish 202/204, remove the regex and unused cancel handlers, use `type='email'`, and prevent unhandled request rejections.
- [ ] **Step 4: Verify pass.** Run the spec and typecheck; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): correct account update form states`.

### Task 5: Remove raw tokens from token-management UI

**Files:**
- Modify: `rootfs/web/src/services/tokens.js`
- Modify: `rootfs/web/src/views/AccessTokenList.vue`
- Modify: `rootfs/web/src/components/AccessTokenDelete.vue`
- Test: `rootfs/web/tests/unit/accessTokens.spec.ts`

**Interfaces:** Token rows consume `id`, `application`, `expires`, `scope`, `created`, `updated`; deletion continues by `id`.

- [ ] **Step 1: Write failing tests.** Given metadata-only API rows, assert application/scope/ID metadata renders and no `item.token` access or raw secret appears in list/dialog. Assert delete calls the existing ID endpoint.
- [ ] **Step 2: Verify failure.** Run the spec against current components; expect missing-token rendering failures.
- [ ] **Step 3: Implement.** Remove token mapping/columns/dialog text and adjust table colspan and empty state without adding a replacement secret field.
- [ ] **Step 4: Verify pass.** Re-run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): remove bearer secrets from token management`.

### Task 6: Prevent preference initialization overwrites

**Files:**
- Modify: `rootfs/web/src/views/MessagePreferences.vue`
- Test: `rootfs/web/tests/unit/messagePreferences.spec.ts`

**Interfaces:** Preferences have `initialized` and `loadFailed` state. Controls/save are disabled until a successful GET; save is a guarded no-op otherwise.

- [ ] **Step 1: Write failing tests.** Use deferred GET: save during loading sends no PUT; failed GET sends no defaults; successful GET enables editing; slow GET cannot overwrite a save because saving is blocked until initialization.
- [ ] **Step 2: Verify failure.** Run the spec; expect current default-value PUT behavior to fail assertions.
- [ ] **Step 3: Implement.** Add explicit initialization/error state, disable the relevant fieldset/save controls, and guard `savePreferences`.
- [ ] **Step 4: Verify pass.** Re-run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): protect notification preferences during loading`.

### Task 7: Serialize message-list response state

**Files:**
- Modify: `rootfs/web/src/views/MessageList.vue`
- Modify: `rootfs/web/src/components/MessageRightSidebar.vue`
- Test: `rootfs/web/tests/unit/messageList.spec.ts`

**Interfaces:** Each list request has a monotonically increasing ID; only the newest commits results or clears loading. Pagination guards on `loading`. Global `invalidateMessages()` is the sole mark-all-read refresh notification.

- [ ] **Step 1: Write failing tests.** Resolve request B before A and assert B remains visible/loading is correct; click next repeatedly while loading and assert no offset skip; one mark-all-read causes one list refresh.
- [ ] **Step 2: Verify failure.** Run the spec; expect stale A and duplicate-request failures.
- [ ] **Step 3: Implement.** Add request versioning, loading guards, and remove the child event/duplicate listener while retaining global invalidation.
- [ ] **Step 4: Verify pass.** Re-run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): ignore stale message list responses`.

### Task 8: Reload message detail on route changes

**Files:**
- Modify: `rootfs/web/src/views/MessageDetail.vue`
- Test: `rootfs/web/tests/unit/messageDetail.spec.ts`

**Interfaces:** An immediate watcher on `route.params.id` loads the current ID with request-version protection and calls `invalidateMessages()` after a successful detail response.

- [ ] **Step 1: Write failing tests.** Navigate `/messages/A → /messages/B`; assert two requests and final B content. Resolve A late and assert it cannot replace B. Assert successful detail load invalidates message state.
- [ ] **Step 2: Verify failure.** Run the spec; expect one-request/stale-content failures.
- [ ] **Step 3: Implement.** Replace one-time ID/onMounted logic with the watcher and latest-request guard; reset stale message content on ID changes.
- [ ] **Step 4: Verify pass.** Re-run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): reload message details when route id changes`.

### Task 9: Use authoritative unread state

**Files:**
- Modify: `rootfs/web/src/store.ts`
- Modify: `rootfs/web/src/components/NavBar.vue`
- Modify: `rootfs/web/src/views/Overview.vue`
- Test: `rootfs/web/tests/unit/unreadState.spec.ts`

**Interfaces:** `globalState.unreadCount` is populated from `getMessages('all', 1, 0, false).count`; NavBar separately fetches five recent messages. Overview shows its indicator only when the shared count is positive.

- [ ] **Step 1: Write failing tests.** Cover latest-five-read but sixth-unread, zero messages, mark-all-read, and detail-triggered invalidation. Assert server count drives both indicators and recent-message rows still come from the five-item request.
- [ ] **Step 2: Verify failure.** Run the spec; expect current local-count/always-on indicator assertions to fail.
- [ ] **Step 3: Implement.** Add shared count state and the two-query NavBar fetch, then bind both indicators to authoritative state.
- [ ] **Step 4: Verify pass.** Re-run the spec; expect PASS.
- [ ] **Step 5: Commit.** Commit as `fix(web): synchronize unread indicators with server state`.

### Task 10: Frontend-wide verification

- [ ] Run `npm run test:unit`, `vue-tsc --noEmit`, and `npm run build` from `rootfs/web/`.
- [ ] Expect all tests/typecheck/build PASS. Run `git diff --check` and inspect that no deployment file changed.
- [ ] Review the final diff for accidental token/password logging and ensure raw `v-html` receives only the sanitized formatter output.
