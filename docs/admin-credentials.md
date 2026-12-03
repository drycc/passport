# Passport Admin Credentials

How the Django superuser is bootstrapped by the Helm chart, and how to
change its password.

## Fresh installations

The chart stores the admin credentials in the `passport-creds` Secret
(keys `admin-username`, `admin-password`, `admin-email`). With the default
`adminPassword: ""` in `values.yaml`, a random 32-character password is
generated on first install. Retrieve it with:

```bash
kubectl get secret passport-creds -n <namespace> \
  -o jsonpath='{.data.admin-username}' | base64 -d; echo
kubectl get secret passport-creds -n <namespace> \
  -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

**Change the bootstrap password after the first login** — in the Passport
web UI's account settings, or with the `changepassword` command shown
below. Anyone who can read Secrets in the namespace can retrieve the
bootstrap value, so do not keep using it. Note that the Django admin
console at `/admin/` is only routed when `ADMIN_ENABLED=true`; it is
disabled by default, so the web UI or the management command is the
portable path.

To choose the initial password yourself, set `adminPassword` explicitly in
your values before the first install.

The generated (or explicit) password is stable across upgrades: the chart
looks up the existing Secret and never regenerates the value.

## Changing the password of an existing admin

Upgrades never touch an existing admin's password — the upgrade job skips
creation when the user already exists ("That username is already
created"). There is deliberately no chart-driven rotation; the password is
owned by the administrator:

- **Web UI:** log in as the admin and change the password in account
  settings.
- **Management command:**

  ```bash
  kubectl exec -it -n <namespace> deploy/drycc-passport-api -- \
    python /workspace/manage.py changepassword admin
  ```

### Existing deployments that used the old default

Installations created before this change may still use the old chart
default `admin`/`admin`. Upgrading alone does not remove that risk, so
change the password once using either method above.

On the first upgrade of such an installation the Secret gains an
`admin-password` key holding a freshly generated random value. **That
value is not your live admin password** — it is only ever used when the
admin is first created, and it is never applied to the existing user. The
old password keeps working until you change it.

## Operational notes

- The job consumes Django's native `DJANGO_SUPERUSER_USERNAME`,
  `DJANGO_SUPERUSER_PASSWORD`, and `DJANGO_SUPERUSER_EMAIL` variables,
  injected **only** into the upgrade job via `secretKeyRef`. API and celery
  pods no longer carry admin credential environment variables.
- The password never appears as a command-line argument, so it does not
  show up in process listings.
- The `createadminuser` wrapper only adds idempotency (skip when the user
  exists) and refuses non-interactive creation with a missing or empty
  `DJANGO_SUPERUSER_PASSWORD`, so a misconfigured Secret cannot produce an
  empty-password admin. Interactive runs behave exactly like stock
  `createsuperuser`.
