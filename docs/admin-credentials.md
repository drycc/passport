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

**Change the password on first login** at `/admin/`. The stored bootstrap
password is only an initial credential; anyone who can read Secrets in the
namespace can retrieve it, so do not keep using it.

To choose the initial password yourself, set `adminPassword` explicitly in
your values before the first install.

The generated (or explicit) password is stable across upgrades: the chart
looks up the existing Secret and never regenerates the value.

## Existing deployments must rotate once

Installations created before this change may still use the old chart
default `admin`/`admin`. The upgrade job never resets an existing user's
password on its own ("That username is already created"), so **upgrading
alone does not remove that risk**. Rotate the password once, either way:

- **Through the chart:** set an explicit new password and enable rotation,
  then upgrade:

  ```yaml
  adminPassword: "<a-new-strong-password>"
  adminPasswordRotate: true
  ```

  After the upgrade job completes, set `adminPasswordRotate` back to
  `false`. Rotation with an auto-generated (empty) `adminPassword` is a
  no-op, because the chart looks up and reuses the password already stored
  in the Secret; rotation therefore requires an explicit value.

- **Manually:** reset the password inside any Passport pod and optionally
  clear the bootstrap values:

  ```bash
  kubectl exec -it -n <namespace> deploy/drycc-passport-api -- \
    python /workspace/manage.py changepassword admin
  ```

## Operational notes

- `ADMIN_USERNAME`, `ADMIN_EMAIL`, and the password (as
  `DJANGO_SUPERUSER_PASSWORD`) are injected **only** into the upgrade job
  via `secretKeyRef`. API and celery pods no longer carry admin credential
  environment variables.
- The password is read from the environment by the `createadminuser`
  management command; it is never passed as a command-line argument, so it
  does not appear in process listings.
