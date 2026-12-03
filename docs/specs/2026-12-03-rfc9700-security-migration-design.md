# RFC 9700 Security Migration Design

Date: 2026-12-03

## Intent

Complete all eight remaining RFC 9700 deployment-check warnings in Passport without suppressing them or retaining legacy password/authorization compatibility branches. Adapt real OIDC clients before enabling server-side restrictions. Existing sessions/tokens may become invalid and users may log in again; historical login continuity is not a constraint.

## Goals

1. Disable implicit grant, PKCE `plain`, query-string bearer tokens, and Password Grant remains disabled.
2. Add authorization-response `iss`, hashed Passport token storage, refresh-token replay protection, HTTPS-only redirect URIs, and mandatory PKCE.
3. Enable S256 PKCE in Controller, Dashboard, and Grafana before requiring it in Passport.
4. Serialize refresh for the same Controller Token, use current client authentication, and prevent stale access-token authentication after another request has refreshed.
5. Add real behavior and cross-project integration tests; final Passport `manage.py check --deploy` must show none of W001/W003/W004/W005/W006/W007/W008/W010.

## Non-goals and constraints

- Do not remove Passport's `internal` mixed-application mode; Controller and Grafana still combine browser and service flows.
- Manager is retired and intentionally excluded; do not modify it. Supported PKCE work is limited to Controller, Dashboard, and Grafana. External/custom clients remain a deployment inventory responsibility.
- Do not add compatibility aliases, deprecated password parameters, dual old/new authorization behavior, or local Go `replace` directives.
- Do not modify charts, CI configuration, Dockerfiles, Makefiles, or deployment environment-protection code in this migration. Deployment owners must supply HTTPS redirect targets and perform the documented rollout.
- No new database fields or Controller models are needed for refresh locking. Passport adds one data-only migration to redact existing raw token columns after ensuring their lookup checksums.
- The previously coordinated Password Grant removal is already merged remotely as SDK `30cfd98`, Workflow CLI `147d13f2`, and Controller `463028be`; it is a prerequisite, not work to repeat. All implementation worktrees must start from current remote `main` because some original local sibling checkouts are stale.
- `REFRESH_TOKEN_GRACE_PERIOD_SECONDS` remains `0`. Rare cross-system response loss or a crash after Passport commits rotation may require a fresh login. This is the explicitly selected recovery policy.
- No claim that other services stop storing raw tokens: W006 applies to Passport's AccessToken/RefreshToken storage only.

## Approaches considered

### A. Complete adoption with fail-closed behavior and fresh-login recovery

Selected. Implement client PKCE and Controller refresh safety first, then enable all Passport behavior. Keep grace period zero so token hashing and replay protection can coexist.

### B. Reliability-first refresh grace period

Rejected for this goal. DOT 3.4.1 rejects nonzero `REFRESH_TOKEN_GRACE_PERIOD_SECONDS` when `COMPLIANT_BCP_RFC9700_TOKEN_STORAGE=True` (`oauth2_provider.E001`), so W006 would remain unresolved.

### C. Suppress checks or enable everything before clients

Rejected. Suppression hides risk; enabling PKCE/refresh restrictions before clients breaks current login or causes avoidable token-family revocation.

## Design

### 1. Controller and Dashboard PKCE (social-core)

Files:
- `controller/rootfs/api/settings/production.py`
- `controller/rootfs/api/tests/test_login.py` (new)
- `dashboard/rootfs/api/settings/production.py`
- `dashboard/rootfs/api/backend.py`
- `dashboard/rootfs/requirements.txt`
- `dashboard/rootfs/api/tests/test_login.py`

Controller:

- Set `SOCIAL_AUTH_DRYCC_USE_PKCE = True` for backend name `drycc`.
- Use the project-declared social-auth dependency for verification rather than relying on the currently inconsistent local `.venv`.
- Do not add custom verifier generation, callback handling, or cache storage; social-core owns challenge/verifier generation and session/transaction binding.

Dashboard:

- Align `social-auth-app-django` with the current project generation used by Controller/Passport (7.2.x, with its compatible social-core 6.x) instead of retaining a custom PKCE inheritance shim.
- Set `SOCIAL_AUTH_DRYCC_USE_PKCE = True` for the active `DryccOIDC` backend.
- Keep OIDC nonce, userinfo, ID-token validation, backend name `drycc`, and existing login URLs unchanged.
- If dependency alignment exposes unrelated incompatibilities, stop and report them rather than masking them with compatibility code.

Behavior tests for both:

- A real begin request returns a redirect containing exactly one nonempty `code_challenge`, `code_challenge_method=S256`, existing client/redirect/scope/state, and OIDC nonce; no verifier is exposed in the URL.
- The same browser session's callback sends a nonempty verifier whose SHA-256/Base64URL-no-padding value equals the begin challenge. The token form retains `grant_type=authorization_code`, code, and redirect URI.
- Do not pin a version-specific session key such as `drycc_code_verifier`; assert the observable begin/callback contract so supported social-core transaction storage is covered.
- Mock only external Passport HTTP and JWT validation necessary to isolate the test. A lost session/wrong verifier must not establish an authenticated session or create a usable Controller token.

### 2. Grafana PKCE (Authlib)

Files:
- `grafana/rootfs/usr/share/grafana/oauth2/main.py`
- `grafana/tests/test_oauth2_pkce.py` (new)

- Add exactly `'code_challenge_method': 'S256'` to the existing OIDC `client_kwargs` alongside `scope='openid profile email'`.
- Keep confidential client credentials, existing begin/callback methods, and application grant type unchanged.
- Authlib generates and stores the verifier and adds the S256 challenge; do not write custom PKCE helpers.
- Add an isolated async round-trip test: authorize redirect contains S256 challenge and no verifier; the same session's callback token POST contains the matching verifier, authorization code, grant, redirect URI, and Basic client authentication; callback state is consumed.
- Pin or otherwise verify the actual Authlib version used by the test/runtime environment; do not assume an arbitrary `authlib>=1.0.0` installation has identical behavior.

### 3. Controller refresh serialization and authentication order

Files:
- `controller/rootfs/api/models/base.py`
- `controller/rootfs/api/authentication.py`
- `controller/rootfs/api/apps_extra/social_core/backends.py`
- `controller/rootfs/api/tests/test_token.py`
- `controller/rootfs/api/tests/test_authentication.py`
- focused backend refresh tests as needed

Token refresh:

- In `Token.refresh_token()`, open `transaction.atomic(using='default')` and fetch the current row using `Token.objects.using('default').select_for_update().get(pk=self.pk)`.
- Use a blocking row lock, not `skip_locked`/`nowait`; waiting callers need the newly refreshed state.
- After lock acquisition, synchronize `self.oauth` and `self.updated` from the locked row before any expiry decision.
- If the locked row is no longer expired, return without another Passport request. Otherwise call the OIDC refresh using the locked row's current refresh token.
- Save `current`, not the stale caller, with `update_fields=['oauth','updated']`, and synchronize both fields back to the caller on refresh and reuse paths.
- Keep the method on the model and add no schema/service abstraction.

OIDC refresh request:

- Call `get_key_and_secret()` once and send `grant_type=refresh_token`, `client_id`, `client_secret`, and current `refresh_token` in the form body (`client_secret_post`). Do not move credentials into JSON or URL query.
- Set a finite timeout for the complete OIDC request chain, including discovery, using the backend's supported requests-timeout setting. This is required because the remote call occurs while the per-row transaction lock is held.

Authentication order:

- On expiry, refresh/reuse first, then call userinfo with the latest `token.oauth['access_token']`, then write the user cache using the new `expires_in`.
- Do not cache a user before refresh succeeds and do not use an old access token after another request rotates it.

Tests:

- Deterministic stale-instance test: two ORM instances read R0; first refreshes to R1; second reuses R1 without another upstream call; both instances and the database agree.
- Real thread concurrency test with a transaction-test base: concurrent refresh of the same Token makes one upstream request and all instances observe the same state; close worker connections and bound test waits.
- Request-contract test proves client ID/secret/current refresh token and timeout behavior.
- Authentication test proves new access token is used and cache write follows successful refresh.
- Exception test proves no partial OAuth write and a later call can retry.
- Explicitly verify lock reads use `default`, including when replica routing is configured.
- Keep grace period at zero. Test that replay after rotation fails closed and a fresh browser login remains the recovery path; do not add a grace period incompatible with W006.

### 4. Passport RFC 9700 settings

File: `rootfs/api/settings/production.py`; focused tests under `rootfs/api/tests/`.

Use the following actual behavior settings:

```python
'COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT': True,
'COMPLIANT_BCP_RFC9700_PASSWORD_GRANT': True,  # already merged; retain
'COMPLIANT_BCP_RFC9700_PKCE_METHOD': True,
'COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT': True,
'COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS': True,
'COMPLIANT_BCP_RFC9700_TOKEN_STORAGE': True,
'REFRESH_TOKEN_REUSE_PROTECTION': True,
'ALLOWED_REDIRECT_URI_SCHEMES': ['https'],
'PKCE_REQUIRED': True,
'REFRESH_TOKEN_GRACE_PERIOD_SECONDS': 0,
```

The separate `COMPLIANT_BCP_RFC9700_REFRESH_TOKEN`, `REDIRECT_URI_*`, and `PKCE_REQUIRED` configuration gates are not substitutes for the behavior settings above. Do not enable them merely to change log severity; a compliant actual configuration should clear their warnings.

Tests:

- Implicit and Password Grant requests are rejected without token issuance; authorization-code and client-credentials controls still work.
- PKCE plain is rejected; missing challenge under mandatory PKCE is rejected; a valid S256 authorization-code round trip succeeds.
- Query-string access tokens are rejected while Authorization-header access works.
- Authorization responses include the expected issuer and existing client callback parameters remain usable.
- New AccessToken/RefreshToken records have blank raw `token` columns and correct SHA-256 checksums; raw tokens still appear in the issuance response. Bearer authentication, introspection, refresh, and service-message POST work using only the raw value presented by the client.
- Add Passport data migration `0008_redact_existing_token_values`, depending on `0007`. Using historical models and bounded batches, compute any missing SHA-256 checksum from the existing raw value, then set both AccessToken and RefreshToken raw `token` columns to `''` while preserving checksum, client, user, scope, expiry, rotation, and revocation metadata. The migration is idempotent and must not call current model `save()` behavior.
- Migration tests cover existing rows with populated checksums and a row needing checksum backfill. After migration no raw value remains in those columns; an unexpired existing token with a valid checksum can still authenticate/refresh, proving redaction does not unnecessarily revoke existing credentials. Expired/revoked behavior remains unchanged.
- Run DOT checksum migrations before the new Passport redaction migration. Historical login continuity is not used as a reason to leave reusable secrets at rest.
- `0008` is not an online cutover barrier: an old replica can issue a new raw row or save a preloaded instance after the migration. Before running `0008`, drain and stop **every** old Passport process capable of issuing, refreshing, or otherwise saving AccessToken/RefreshToken rows, including web replicas, workers, and operational jobs. Keep those writers stopped through migration and verification. After `0008`, permit only the hashed-storage Passport version to run; never resume an old writer.
- Before opening traffic to the hashed-storage version, verify both `oauth2_provider_accesstoken` and `oauth2_provider_refreshtoken` have zero rows with `token <> ''` and zero rows whose `token_checksum` is NULL or empty. Any failure keeps traffic closed and requires remediation while all old writers remain stopped. An additional redaction run is not a substitute for this quiescence and verification gate; if one is needed, it must complete under the same stopped-writer barrier and be followed by the same checks before traffic opens.
- Refresh rotation works normally, replay revokes the relevant family, and a fresh authorization-code flow can recover.
- HTTP redirect URIs are rejected and HTTPS URIs accepted. Deployment configurations that still generate HTTP must migrate before enabling this server behavior.
- `manage.py check --deploy` reports none of W001/W003/W004/W005/W006/W007/W008/W010 and no `oauth2_provider.E001` grace/storage conflict. Four pre-existing separately silenced Django security checks are outside this migration.

### 5. Cross-project verification and rollout

- Use the project-declared dependencies in each repository; known local `.venv` version drift must be addressed by the test environment rather than changing code to match an old environment.
- Run complete Controller `api + scheduler.tests`, Dashboard backend tests, Grafana tests, and Passport backend/frontend suites. Run relevant Go SDK/CLI/Builder verification only if their files are actually changed; no SDK change is planned here.
- No chart/CI/Docker/Makefile changes are included.
- Merge/release client PKCE and Controller refresh changes first. Before mandatory PKCE is enabled, run genuine Controller, Dashboard, and Grafana begin/callback flows against an actual Passport process staged temporarily with nonmandatory PKCE and test-only redirect schemes; prove each token request's verifier matches its begin S256 challenge. Separate mocked tests do not satisfy this gate.
- Deploy updated Controller replicas completely before enabling replay protection; old replicas do not participate in the new row lock.
- For the Passport cutover, block external token traffic, drain and stop all old Passport token writers, then run the DOT checksum migrations and `0008`. Start only the hashed-storage/restricted Passport version with traffic still blocked. Require zero nonempty raw `token` rows and zero missing/empty `token_checksum` values in both token tables, then open traffic. Do not run old and new token writers concurrently and do not use a second redaction as a substitute for the stopped-writer gate.
- After that gate, run fresh browser logins for Controller, Dashboard, and Grafana plus service client-credentials, refresh, replay, and message tests. This separate post-rollout live acceptance remains mandatory even when pre-enablement integration succeeds.
- Existing tokens may fail and users may log in again. No token revocation is performed solely for historical cleanup.

## Deferred items

- Deployment-only findings from the previous design remain with deployment tooling.
- Network-level webhook egress policy and internal-webhook support are unchanged.
- Removing internal mixed applications remains a separate application/credential split project.
- Other services' raw-token storage is a separate hardening project.
