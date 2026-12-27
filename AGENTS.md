# Drycc Passport — Agent Instructions

> Component of the Drycc Workflow platform. `../workflow/AGENTS.md` defines
> the platform-wide rules — Language, commit format, design and test
> discipline, the Controller API contract, CI-injected build variables
> (DEV_REGISTRY/CODENAME), and the integration architecture — and they
> apply in full here. This file adds only the rules specific to this
> repository; update it in the same commit that changes them.

## Project

The OAuth 2.0 API server for Drycc Workflow: user identity and
OAuth/OIDC. The image is a Django application in `rootfs/` with its Vue
web UI in `rootfs/web`.

## Visual Identity and Web UI

The website dark design tokens (`../website/sass/_site.scss`) and canonical
mark (`drycc/.github/assets/drycc-mark.svg`) are the visual baseline for
`rootfs/web` and the user-facing Django templates. Use the semantic tokens in
`rootfs/web/src/styles/unified.css` (canvas/surface/line/ink/brand), self-hosted
Open Sans/Fira Mono with their upstream license texts (Open Sans Apache-2.0, Fira Mono OFL-1.1), and the documented accessibility
overrides (solid buttons `#2563eb`/`#1d4ed8`; `#737373` disabled/decorative
only). Keep favicon assets Vite-processed under `src/assets/icons/` so
production serves them under `STATIC_URL` `/assets/`, not as root `public/`
files. Passport-local scope is recorded in
`docs/specs/2026-12-27-brand-restyle-design.md`; the cross-repository contract
is in `../workflow/docs/specs/2026-12-27-drycc-brand-refresh-design.md`.

## UI Tech Stack and Conventions

- Vue 3, TypeScript, Vite; Tailwind CSS 4; vue-router and vue-i18n
- Vitest + Vue Test Utils + happy-dom; npm with `package-lock.json`
- Use the existing component and style conventions in `rootfs/web`.
- Add Vitest coverage for new UI behavior and Mock Service route/state
  behavior; backend changes require Django tests at their existing layer.
- `rootfs/web/vite.config.ts` installs the development-only root-level `mock/`
  middleware for dev and preview servers by default. `DRYCC_MOCK=0` restores
  the Vite proxy to `VUE_APP_BASE_URL`, which is required when developing
  against the real Django backend. Production builds never import or emit the
  Mock Service.

## UI Data and Mock Service Contract

- Production UI renders or mutates only real Passport backend data; Mock
  fixtures and references are not API evidence.
- The SPA keeps one API data path; product views and services never select
  fixtures versus live responses based on a mode flag or localStorage. The
  Mock Service is a same-origin dev/preview middleware, not a product branch.
- Mock fixtures, in-memory state, route handling, and opt-out behavior belong
  only to the root-level `mock/` directory. Product source must not import from
  `mock/`, and production builds must not include its routes, fixtures, or
  state.
- Mock routes preserve real paths, response envelopes, pagination
  (`limit`/`offset`, `next`/`previous`), validation, error statuses, side
  effects, and unknown/empty/zero semantics.
- Mock never invents fields, actions, or routes absent from the Django URLs,
  serializers, and views. It covers only the authenticated Vue console routes;
  Django-rendered login, registration, password reset, and OAuth authorize
  pages remain real backend flows and are not mocked.
- Adding, modifying, or deleting a UI feature, field, filter, pagination
  parameter, mutation, or API route requires updating `mock/state.ts`,
  `mock/service.ts`, and `rootfs/web/tests/unit/mock-service.spec.ts` in the
  same delivery. Backend contract changes update the UI, Mock Service, and
  tests together.
- Shared contract verification runs against real Django and mock
  implementations; mock-only success never proves production integration.

## Build and Test

- `make test` — `test-style` plus `test-unit`
- `make test-style`, `make test-unit` — style and unit suites, run inside
  the built test image
- `make test-e2e`, `make test-e2e-extended` — kind-based suites
- `make podman-build` — build the image
