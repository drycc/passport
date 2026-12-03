# Passport Admin Credentials

How the Django superuser is bootstrapped by the Helm chart, and how to
rotate its password safely.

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

Creation does not depend on `adminPasswordRotate`: on a fresh install the
upgrade job always creates the superuser with the Secret's password. The
rotate flag only changes what happens when the admin **already exists**.

The generated (or explicit) password is stable across upgrades: the chart
looks up the existing Secret and never regenerates the value.

## Existing deployments must rotate once

Installations created before this change may still use the old chart
default `admin`/`admin`. The upgrade job never resets an existing user's
password on its own ("That username is already created"), so **upgrading
alone does not remove that risk**.

Also note what the first upgrade of such an installation does to the
Secret: it adds an `admin-password` key holding a freshly generated random
value. **That value is not your live admin password** — the old password
keeps working until you rotate. Rotate once, either way:

### Rotation semantics (read before enabling)

With `adminPasswordRotate: true`, the upgrade job resets the admin's
database password **to the current value of the Secret's `admin-password`
key on every upgrade while the flag stays true**. Consequences:

- Any out-of-band password change (web UI, `changepassword`) is silently
  reverted by the next upgrade while the flag is true.
- With an empty `adminPassword`, rotation is **not** a no-op: it applies
  whatever the Secret currently holds. On the first upgrade of a
  pre-change installation that is a freshly generated random password,
  retrievable with the `kubectl get secret` command above.

Rotate as a single deliberate upgrade, then immediately set the flag back
to `false`.

### Option 1: through the chart

```yaml
adminPassword: "<a-new-strong-password>"
adminPasswordRotate: true
```

Upgrade once, verify the new password works, then set
`adminPasswordRotate: false` and upgrade again (or at least before any
further upgrade). Be aware the password in values is visible through
`helm get values` and Helm's release-metadata Secret.

### Option 2: patch the Secret, then upgrade

Keeps the new password out of Helm values and release metadata:

```bash
kubectl patch secret passport-creds -n <namespace> \
  -p "{\"data\":{\"admin-password\":\"$(printf '%s' '<a-new-strong-password>' | base64)\"}}"
```

Then upgrade once with `adminPasswordRotate: true` (leave `adminPassword`
empty) and set the flag back to `false` afterwards.

### Option 3: manually, without any chart change

```bash
kubectl exec -it -n <namespace> deploy/drycc-passport-api -- \
  python /workspace/manage.py changepassword admin
```

The password is changed immediately; no upgrade is needed. Leave
`adminPasswordRotate` at its default `false` so later upgrades do not
revert it.

## Operational notes

- `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `ADMIN_EMAIL` are injected
  **only** into the upgrade job via `secretKeyRef`. API and celery pods no
  longer carry admin credential environment variables.
- The password is read from the environment by the `createadminuser`
  management command; it is never passed as a command-line argument, so it
  does not appear in process listings.
- `createadminuser` refuses to create a superuser non-interactively when
  `ADMIN_PASSWORD` is missing or empty, and refuses rotation without a
  password, so a misconfigured Secret cannot produce an empty-password
  admin.
