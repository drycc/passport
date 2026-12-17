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

## Build and Test

- `make test` — `test-style` plus `test-unit`
- `make test-style`, `make test-unit` — style and unit suites, run inside
  the built test image
- `make test-e2e`, `make test-e2e-extended` — kind-based suites
- `make podman-build` — build the image
