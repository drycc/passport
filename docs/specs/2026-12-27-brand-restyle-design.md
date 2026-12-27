# Passport Brand Restyle Design

**Date:** 2026-12-27  
**Status:** Partially implemented; all test suites pass except the updated container image build is blocked locally by DNS (download.drycc.cc)  
**Global design:** `../workflow/docs/specs/2026-12-27-drycc-brand-refresh-design.md`

This document records Passport-local implementation scope and mapping. The
token contract, canonical asset family, accessibility overrides, and cross-repo
acceptance gates are defined in the global design and are not duplicated here.

## Scope

- Vue SPA (`rootfs/web`): `src/styles/unified.css` dark semantic tokens and
  self-hosted Open Sans/Fira Mono imports; `index.html` Vite-processed SVG/ICO
  favicon and `theme-color`; canonical mark in `src/assets/icons/drycc.svg`;
  `NavBar.vue` mark + white `Drycc` wordmark without the old blue tile;
  dark-theme class migration across components/views and
  `src/utils/messageContent.ts` rendered rich-text classes.
- Server-rendered user pages (`rootfs/api`): dark tokens/components/fonts in
  `static/css/main.css`; brand header and favicon/theme-color in
  `templates/base/layout.html`; dark footer styling; hCaptcha dark theme on
  registration; canonical mark in `static/icons/logo.svg` and
  `static/icons/favicon.svg`.
- Website resource links point at the current `drycc.dev/topics/` routes, including the roadmap, community, and release notes topics.
- Root-level `mock/` development Mock Service with Vite middleware for the
  authenticated console routes, README, and unit tests; `rootfs/web/vite.config.ts`
  enables it for dev/preview and `DRYCC_MOCK=0` restores the Django proxy.
- Test profile wiring: `rootfs/Dockerfile.test` installs the node stack and
  omits the frontend build stage; `rootfs/bin/test-unit` runs the existing
  Vitest suite; `rootfs/.dockerignore` and `rootfs/setup.cfg` exclude web
  artifacts from image builds and flake8; `rootfs/Dockerfile` build stage uses
  `npm ci` against the tracked `package-lock.json`.

## Verification

- `rootfs/web`: `npm run test:unit` (12 files / 91 tests) and `npm run build`
  pass, including the brand integration spec, `messageContent.spec.ts`
  dark-class assertions, and the Passport Mock Service contract tests.
- Django suite: 204 tests pass (1 skipped) using the cached Passport test
  image with the current working tree mounted; `flake8`, `shellcheck`, and
  `bash -n` pass.
- Building the updated test/production images with the new `npm ci` wiring
  could not complete in this environment because `download.drycc.cc` does not
  resolve; the workflow container profile remains unverified here.
