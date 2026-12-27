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

## Local Mock Service

The development-only Passport Mock Service lives in the repository root
`mock/` directory. Vite installs it for dev and preview servers; production
builds must never import or emit it. `npm run dev` enables it by default, and
`DRYCC_MOCK=0` restores the backend proxy to `VUE_APP_BASE_URL`. The mock covers
only authenticated Vue console routes and in-memory mutations; Django login,
registration, password reset, and OAuth authorize pages remain real backend
flows. Keep mock routes and fixtures aligned with the Django serializers and
update mock tests when an API response shape changes.

## Build and Test

- `make test` — `test-style` plus `test-unit`
- `make test-style`, `make test-unit` — style and unit suites, run inside
  the built test image
- `make test-e2e`, `make test-e2e-extended` — kind-based suites
- `make podman-build` — build the image
