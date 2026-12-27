# Passport Mock Service

The Mock Service provides deterministic responses for the authenticated Passport
Vue console during local development and preview. It lives only in this
root-level `mock/` directory. Vite loads it for development and preview
servers; production builds do not import it or emit its routes or fixtures.

## Start development or preview

From `rootfs/web`, install the existing dependencies and start Vite normally:

```bash
npm ci
npm run dev
```

The development server is normally at `http://localhost:5173`. The Mock Service
is enabled by default, serves the Vue console's `/settings/` and `/user/`
routes as same-origin requests, and keeps mutations in memory until the server
restarts.

To exercise the same service against a production-shaped SPA bundle:

```bash
npm run build
npm run preview
```

Preview is normally at `http://localhost:4173`. Rebuild after changing product
frontend files.

## Opt out

Set `DRYCC_MOCK=0` on the serve command to use the existing Vite proxy to a
running Django backend instead:

```bash
DRYCC_MOCK=0 VUE_APP_BASE_URL=http://localhost:8000/ npm run dev
```

The build command never loads the Mock Service, regardless of this variable.

## Covered routes

| Method | Path | Behavior |
| --- | --- | --- |
| `GET` | `/settings/` | Public `legal`, `dashboard_url`, `contact_support_url`, and `registration_enabled`. |
| `GET`, `PUT`, `PATCH` | `/user/info/` | Seed user profile; profile updates persist in memory. |
| `GET`, `PUT` | `/user/password/` | Validates required fields and minimum length, then returns 204. |
| `GET` | `/user/tokens/` | Seeded access token metadata. |
| `DELETE` | `/user/tokens/{id}/` | Removes a seeded token. |
| `GET` | `/user/identity-providers/` | Seeded provider for the Link New SSO section. |
| `GET`, `DELETE` | `/user/identities/` | Seeded linked identity list and unlink action. |
| `GET` | `/user/messages/` | Filtering by category, `is_read`, search, and limit/offset pagination. |
| `GET` | `/user/messages/{id}/` | Message detail; marks the message read. |
| `PUT` | `/user/messages/mark-all-read/` | Marks all in-memory messages read. |
| `GET`, `PUT`, `PATCH` | `/user/message-preferences/` | Reads and updates notification preferences. |
| `POST` | `/user/logout/` | Returns 200 for the account menu logout flow. |

Django-rendered login, registration, password reset, and OAuth authorize pages
are not mocked; use a real Passport backend for those flows. The provider link
button stays within the preview so the SPA is not navigated to an unmocked
OAuth endpoint.
