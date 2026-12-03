# Passport application security and correctness fixes

Date: 2026-12-02

## Intent

Fix confirmed application-code defects in Passport without changing the deployment system. Preserve local development where explicitly requested, keep related Drycc components compatible, and add regression tests for each repaired security or correctness path.

## Decisions already made

- Activation tokens must be strengthened, and the activation endpoint must not log in an already-active account.
- When `PLATFORM_DOMAIN` is configured, Django host validation must cover that domain and its subdomains. Django's actual syntax is `.${PLATFORM_DOMAIN}`, not `*.${PLATFORM_DOMAIN}`.
- The existing local-development `SECRET_KEY` fallback remains unchanged (the previously selected 2a approach). Supplying a production random key is owned by the deployment tooling and is outside this change.
- Related repositories may be changed when their Passport integration requires it.
- Remove OAuth Password Grant directly from Controller, Workflow CLI, SDK, and Passport. Do not retain compatibility aliases, deprecated password parameters, or legacy password-response branches.
- Workflow CLI uses the existing browser flow for interactive login and existing environment names (`DRYCC_TOKEN`, `DRYCC_ENDPOINT`) for CI; no parallel naming scheme is introduced.

## Goals

1. Remove the activation-token account-takeover path even if an installation still uses the source fallback key.
2. Validate request hosts and remove trust in arbitrary cross-origin browser callers.
3. Make OAuth scope declarations effective, stop returning bearer-token secrets from token-management APIs, and preserve session-authenticated Passport pages.
4. Keep the Controller message publisher working while removing unused service-message read/write/delete capabilities.
5. Render message content safely and fix confirmed frontend error-handling, stale-response, route-reuse, and pending-state bugs.
6. Use JSON Celery payloads, transaction-safe task dispatch, atomic social-account creation, secure random credentials, and bounded hCaptcha requests.
7. Remove OAuth Password Grant while preserving browser authorization-code login, existing Controller Tokens, Passport Bearer authentication, and client-credentials.
8. Add focused backend, frontend, Go SDK, and Workflow CLI regression tests.

## Non-goals / explicitly excluded

Do not modify `charts/`, `.woodpecker/`, Dockerfiles, `Makefile`, or deployment/CI environment-variable handling. In particular, this change does **not** alter default administrator creation, Chart secret wiring, migration Jobs, ConfigMaps, OIDC key mounts, container tags, or CI triggers.

Only the Password Grant RFC 9700 restriction is enabled in this change. Do not batch-enable other OAuth RFC 9700 compatibility flags. Do not change whether `REGISTRATION_ENABLED` or LDAP is intended to allow social self-provisioning; that product policy remains for separate review. Do not perform a broad AccountSetting refactor unrelated to the confirmed bugs.

## Approaches considered

### A. Change application, deployment, CI, and all OAuth defaults together

Rejected: too many unrelated compatibility changes, and the user explicitly assigned deployment behavior to dedicated tooling.

### B. Code-only fixes with contract checks in related repositories

Selected. Passport changes are grouped by behavior; Grafana, Controller, and Dashboard integration code is inspected first and changed only where a concrete call contract requires it. Deployment-only findings are reported separately.

### C. Fix only activation and host validation

Rejected as incomplete: the user requested the remaining code defects to be handled, with only cross-component or uncertain behavior requiring judgment.

## Design

### 1. Activation and account-update tokens

Files: `rootfs/api/utils.py`, `rootfs/api/views/web.py`, `rootfs/api/views/api.py`, related tests.

- Build tokens on Django's full `PasswordResetTokenGenerator` hash material rather than only primary key, timestamp, and `is_active`.
- Use distinct purposes/salts for account activation and account-update confirmation so a token from one flow cannot be used in the other.
- Update all issuers and consumers to use the matching generator.
- Reject activation for an already-active user before accepting the token or creating a session. Keep the existing successful inactive-account activation behavior.
- Existing outstanding activation/update links are intentionally invalidated by this security fix.
- Tests cover active-account rejection without a session, inactive-account success, cross-purpose token rejection, and token invalidation after relevant user state changes.

### 2. Host and CORS validation

File: `rootfs/api/settings/production.py`, settings/view tests.

- Add `PLATFORM_DOMAIN` lookup in application settings.
- If set, use `ALLOWED_HOSTS = [f'.{PLATFORM_DOMAIN}']`, which accepts the bare domain and subdomains.
- If absent, use an explicit local/test list (`localhost`, `127.0.0.1`, and `testserver`) rather than a wildcard.
- Replace credentialed allow-all CORS with same-origin-by-default behavior. Parse an optional comma-separated `CORS_ALLOWED_ORIGINS` setting for exact trusted origins; do not add Chart changes.
- Tests cover accepted platform hosts, rejected attacker hosts, and local test requests. Existing utility tests that deliberately use `example.com` explicitly override the allowed hosts.

### 3. OAuth scopes and token metadata

Files: `rootfs/api/models.py`, `rootfs/api/oauth2_validators.py`, `rootfs/api/permissions.py`, `rootfs/api/serializers.py`, `rootfs/api/views/api.py`, management command, migration, and tests.

- Treat blank `Application.allowed_scopes` as `openid email profile`, not unrestricted access to every globally registered scope. Apply the same default in the model, management command, validator, and a data/schema migration for records that can still contain blanks.
- Use django-oauth-toolkit's installed `IsAuthenticatedOrTokenHasScope` permission. It allows normal session authentication but applies `TokenHasScope` when the successful authenticator is OAuth2. Apply it to `UserDetailView` and `UserEmailView`; preserve their existing `required_scopes = ['openid']` contract.
- Return explicit non-secret token metadata only: ID, application name, expiration, scope, created, and updated. Remove raw token and unrelated model fields from `UserTokensSerializer`.
- Update the Passport token list/delete UI to identify entries by application and ID/metadata rather than displaying a bearer token.
- Tests prove blank-scope clients cannot acquire `passport:message`, explicitly allowed clients still can, openid bearer tokens can read user information, non-openid bearer tokens cannot, sessions remain usable, and token responses contain no token/id-token/source-refresh-token secrets.

### 4. Service messages and notification delivery

Files: `rootfs/api/views/api.py`, `rootfs/api/signals.py`, `rootfs/api/tasks.py`, `rootfs/api/settings/celery.py`, `rootfs/api/utils.py`, and tests.

- Reduce `ServiceMessageViewSet` to create-only. Controller uses only `POST /messages/` and ignores the response body, so its current integration remains compatible.
- Replace Passport's custom raw-token database lookup with django-oauth-toolkit's bearer-only `TokenHasScope` for service messages. Set the view's `required_scopes = ['passport:message']`; valid-token behavior is unchanged, while sessions and invalid/expired/wrong-scope tokens remain denied. The unused custom permission module can then be removed.
- Pass only `message.id` to Celery. Use JSON task/result serialization and accept JSON content instead of Python pickle.
- Dispatch after the database transaction commits. The task fetches the message and user by ID; a missing message is handled as a no-op with a log entry.
- Wrap OAuth local-user creation and `UserSocialAuth` creation in one transaction. Run model username/email validation and Django password validation before saving, while preserving reserved-name validation. Translate validation errors into controlled client errors and avoid orphan users on identity-creation failure.
- Replace non-cryptographic credential fallback generation with `secrets`/`SystemRandom` without changing mounted-secret precedence.

### 5. Webhook and hCaptcha outbound requests

Files: `rootfs/api/serializers.py`, `rootfs/api/utils.py`, `rootfs/api/forms.py`, and tests.

- Accept only HTTP(S) webhook URLs with a valid host and no embedded credentials. Resolve the host before sending and reject loopback, private, link-local, multicast, reserved, and other non-global addresses. Revalidate in the send function for previously stored preferences.
- Disable redirects and environment-proxy inheritance for webhook delivery, use an explicit timeout, and reject redirect responses rather than following them. Log only the URL host, not query strings or embedded credentials.
- This intentionally blocks internal webhook targets. Network-level egress policy remains a separate deployment defense; code validation is not presented as a replacement for it.
- Give hCaptcha a short connect/read timeout and convert request/JSON/schema failures into a normal captcha validation error.

### 6. Access-log credential redaction

Files: `rootfs/passport/gunicorn/config.py`, `rootfs/passport/gunicorn/logging.py`, tests under `api/tests`.

- Stop logging raw request lines and query strings. Log HTTP method and path only for ordinary requests.
- Suppress access-log entries for activation, account-update, password-reset-confirm, and OAuth callback paths whose path/query can contain credentials.
- Keep health-check suppression and normal status/latency logging behavior.

### 7. Frontend fixes

Files under `rootfs/web/src`, plus frontend test configuration.

- Extract message-content formatting into a pure helper. HTML-escape untrusted content first; only the explicitly supported `<b>` and `<code>` forms may be converted back to fixed markup. All other HTML remains inert. Restrict action links to relative or HTTP(S) URLs and add `noopener noreferrer` for new tabs.
- Replace broken `ElMessage(...)` calls with a real notification API. Normalize string/object/array API errors, never log full Axios responses/config/request bodies, and always rethrow the original error. Return a field/client error for a wrong current password instead of treating it as an expired session.
- Return HTTP 202 for profile updates awaiting email confirmation and 204 for immediate updates. The UI shows a pending message for 202 and only marks values saved after an actual immediate update.
- Remove the restrictive frontend email regex; rely on `type=email` and backend `EmailField` validation. Strengthen password-form button validity checks and handle rejected identity/profile requests without unhandled promises.
- Disable notification-preference editing/saving until initial loading succeeds; never save defaults after a failed load.
- Use monotonically increasing request IDs in message list/detail views so only the latest request commits state or clears loading. Disable pagination while loading.
- Watch `route.params.id` immediately in message detail, reset stale content, reload on same-component navigation, and invalidate message state after the server marks a message read.
- Remove the duplicate mark-all-read refresh event; retain one global invalidation path.
- Compute unread state from the server's unread count rather than only the latest five messages. Share that count so the Overview indicator is hidden when there are no unread messages.
- Remove unused AccountSetting handlers while touching that file; no broader refactor.

### 8. Frontend regression tests

Add a lightweight Vitest + Vue Test Utils setup and npm test script. Tests focus on behavior rather than markup snapshots:

- HTML payloads remain inert while supported formatting still renders; dangerous action URLs are rejected.
- Axios 400/403/404 responses preserve the original error, produce controlled notifications, and never expose password request bodies to logs.
- Preferences cannot save before successful initialization.
- Out-of-order list/detail responses cannot overwrite newer state, and detail route changes trigger new loads.
- SMTP profile updates display pending rather than success.
- Valid modern email addresses are accepted for submission; unread indicators derive from server state.

### 9. Remove OAuth Password Grant and use existing browser/token flows

This section supersedes the earlier temporary decision to retain Password Grant. The new requirement is a clean removal with no compatibility layer.

#### Controller

Files: `controller/rootfs/api/views/auth.py`, `controller/rootfs/api/serializers/__init__.py`, and auth tests.

- `POST /v2/auth/login/` always starts the existing browser OIDC flow. Remove `_create_interactive_response`, its outbound `grant_type=password` request, and the now-unused `AuthSerializer` and imports.
- Keep the login URL, `AuthTokenView`, key/state/token cache, browser callback, direct OAuth-bundle token creation, existing Controller Token authentication, Passport Bearer authentication, refresh flow, and client-credentials unchanged.
- Do not change the Controller OAuth Application's `internal` type: the same client still needs authorization-code and client-credentials.
- Tests prove empty and legacy-looking login bodies both reach only the browser response, no password request is sent, browser key/token exchange still works, and existing Token/Bearer tests remain valid.

#### Passport

File: `rootfs/api/settings/production.py`, OAuth tests.

- Set django-oauth-toolkit's built-in `OAUTH2_PROVIDER['COMPLIANT_BCP_RFC9700_PASSWORD_GRANT'] = True`. This is the library's actual removal mechanism, not a new application compatibility switch.
- Test both a password-grant Application and an `internal` Application receive `unauthorized_client` and create no AccessToken.
- Test authorization metadata stops advertising `password` while authorization-code and client-credentials remain, and the existing service-message client-credentials test still passes.
- Existing tokens are not implicitly revoked; this change prevents new Password Grant issuance only.

#### Workflow CLI and controller-sdk-go

Files: `workflow-cli/internal/{commands,parser}`, `workflow-cli/pkg/settings`, `workflow-cli/README.md`, `controller-sdk-go/auth`, `controller-sdk-go/api/auth.go`, SDK documentation, and tests.

- Remove `-u/--username` and `-p/--password` from interactive login and `tokens add`; remove the associated function parameters, password conditionals, request/response types, and SDK password branch rather than deprecating them.
- Simplify SDK browser login to a no-password API and update CLI callers. Interactive login and additional-token creation both use the existing browser Location/key flow.
- Add native environment-based CLI settings using the existing names `DRYCC_TOKEN` and `DRYCC_ENDPOINT`, plus `DRYCC_SSL_VERIFY`, optional `DRYCC_USER`, `DRYCC_WORKSPACE`, and `DRYCC_RESPONSE_LIMIT`. Do not add alternate spellings or compatibility aliases.
- If either `DRYCC_TOKEN` or `DRYCC_ENDPOINT` is present, environment mode is selected and takes precedence over any profile. Both must be non-empty and valid; setting only one is an explicit error, never a profile fallback. Optional environment values apply only in environment mode rather than forming a mixed profile/environment configuration.
- In native Go environment mode, construct the SDK client directly in memory without requiring or creating a profile. SSL defaults to true; workspace is required only by commands that already require a workspace.
- Native environment-backed settings are read-only: operations that would persist a profile must report that `DRYCC_WORKSPACE` should be used instead of writing a CI token to disk. Browser login still saves its newly created profile normally. The unchanged Docker entrypoint may still create its existing temporary profile; the no-profile guarantee applies only to the native Go settings path, not that excluded deployment script.
- Harden the now-primary browser path: validate Location and its `key`, avoid nil-token rendering, and make polling/browser opening testable. During polling, HTTP 404 means authorization is pending and continues until the existing overall timeout; HTTP 200 must contain a valid Token; all other HTTP statuses, malformed success responses, and transport errors terminate immediately. Timeout returns an explicit browser-login deadline error. Restore the previously skipped login test with controlled polling.
- Test pure-environment commands, environment-over-profile precedence, one-sided/invalid environment errors, read-only saving, browser pending→success, terminal polling failures, timeout, extra-token creation, and SDK token exchange. Run the complete Go test suites for both repositories.
- Update current CLI/SDK and website user examples to browser login and environment-based CI. Historical versioned API documents need not be rewritten as though old releases behaved differently.

#### Rollout

Release CLI/SDK changes first, then Controllers, then enable Passport's Password Grant restriction. No deployment-file change is included. Existing Controller Tokens and refresh tokens remain valid; removing Password Grant does not revoke them.

## Related-repository findings

### Grafana

No Grafana code change is required for the selected Passport fixes. Browser login uses authorization code with `openid profile email`; service calls use client-credentials. Grafana does not call Passport `/user/info`, `/user/email`, `/user/tokens`, or `/messages`, and its bearer tokens are sent in Authorization headers. The default Passport Application already explicitly allows Grafana's required Controller scopes.

Relevant Grafana code: `rootfs/usr/share/grafana/oauth2/main.py`, `credentials.py`, and `settings.py`. Its optional introspection exact-scope equality check is a separate robustness improvement, not required here because Passport will not add unrequested scopes to issued tokens.

### Dashboard

No Dashboard runtime or deployment change is required. Its OIDC login requests `openid profile email`; its CLI-style bearer authentication uses `/user/info` and `/user/email`, which remain compatible for those tokens. Message proxying uses `/user/messages`, not the service `/messages` endpoint. Dashboard does not consume `/user/tokens`, and its server-side API calls/top-level navigation do not depend on Passport's credentialed allow-all CORS.

The Dashboard Chart omits `allowed_scopes`; with Passport's new blank-value default it receives exactly the required `openid email profile`. Making that deployment value explicit is optional and excluded from this code-only change.

### Controller

Controller only sends `POST /messages/` and ignores the response body, so create-only service messages require no contract migration. Controller does not call Passport `/user/info`, `/user/email`, or `/user/tokens`; its browser authentication uses OIDC discovery and `/oauth/userinfo/` instead. The built-in Controller Application explicitly retains its required OIDC, Manager, and `passport:message` scopes.

One independent application bug will be fixed in Controller: `rootfs/api/clients.py::PassportAPI.headers` currently returns a token string on a cache hit but a headers dictionary on a cache miss. Factor one header builder so both paths return the same mapping, and add cache-hit/cache-miss plus message-POST regression tests in `rootfs/api/tests/test_clients.py`. Do not change Controller's deployment files.

Controller currently lacks PKCE; that and all other non-password RFC 9700 runtime changes remain separate. Password Grant is removed through the coordinated Controller/SDK/CLI/Passport change described above.

## Related-repository rule

Planned external changes are limited to application code, tests, and current documentation in Controller, Workflow CLI, controller-sdk-go, and Website. No Grafana or Dashboard files need modification. Do not change deployment files or add compatibility shims for removed password behavior.

## Deferred for separate owner review

- Default administrator credentials and all Chart/Secret/Job/OIDC-mount/CI/Docker/Makefile findings.
- LDAP TLS deployment policy.
- Whether social account creation should honor the normal registration/LDAP switches.
- Other OAuth RFC 9700 compatibility changes: PKCE requirements/methods, implicit grant, token transport/storage, authorization-response issuer, redirect schemes, and refresh-token replay behavior. Password Grant removal itself is included in this design.
- Removing Passport's `internal` mixed-application mode. Controller and Grafana each still use one client for authorization-code/refresh and client-credentials. Full removal requires separate browser and service Applications, credential/data migration, and deployment changes; it is not part of this code-only change.
- Network-level webhook egress policy and any requirement to support internal webhook targets.

## Verification

- Write failing regression tests before each implementation group where practical.
- Run the complete Django suite in the available test environment; distinguish PostgreSQL infrastructure limits from code failures.
- Run Flake8, migration consistency checks, frontend type checking, frontend unit tests, and production build.
- Run focused related-repository tests for every related file actually changed, plus complete Workflow CLI and controller-sdk-go Go test suites.
- Finish with `git diff --check` and a per-repository `git status`/diff review. No deployment files should appear in the diff.
