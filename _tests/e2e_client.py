#!/usr/bin/env python3
"""Passport E2E client.

Drives scenario assertions against the deployed Passport service and the
kind cluster. Standard library only; Kubernetes is read through
``kubectl -o json`` subprocesses.

Environment (exported by e2e_lib.sh):
  PASSPORT_URL           external base URL (port-forward), e.g. http://127.0.0.1:18080
  PASSPORT_HOST_HEADER   Host header for requests; the chart sets
                         PLATFORM_DOMAIN=example.test, so Django only accepts
                         *.example.test hosts (ALLOWED_HOSTS).
  PASSPORT_ADMIN_USER    admin username from passport-creds (never printed)
  PASSPORT_ADMIN_PASSWORD admin password from passport-creds (never printed)
  PASSPORT_INTERNAL_URL  in-cluster service URL

Secret values are never printed; only key names and lengths.
"""

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

NAMESPACE = "drycc"
PASSPORT_URL = os.environ.get("PASSPORT_URL", "http://127.0.0.1:18080")
HOST_HEADER = os.environ.get("PASSPORT_HOST_HEADER", "drycc.example.test")

# Keep in sync with _tests/values.yaml initApplications. Rows are compared
# against `select name, allowed_scopes from api_application order by name`.
# The chart's Application model is api.Application (no db_table override), so
# the physical table is api_application, not oauth2_provider_application.
EXPECTED_APPLICATIONS = [
    ("builder", "controller:hook"),
    ("controller",
     "openid profile email manager:workspace manager:usage passport:message"),
    ("e2e", "openid profile email"),
    ("e2e-service", "passport:message"),
    ("grafana",
     "openid profile email controller:alerts controller:metrics controller:logs"),
    ("manager", "controller:blocklist"),
]


def ok(message):
    print("ok - %s" % message)


def fail(message):
    print("FAIL: %s" % message, file=sys.stderr)
    sys.exit(1)


def kubectl(*args):
    """Run kubectl in the e2e namespace; fail loudly on non-zero exit."""
    cmd = ["kubectl", "-n", NAMESPACE] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        fail("%s failed: %s" % (" ".join(cmd), proc.stderr.strip()))
    return proc.stdout


def kubectl_json(*args):
    return json.loads(kubectl(*args, "-o", "json"))


def http_get(path):
    """GET against PASSPORT_URL with the platform Host header."""
    req = urllib.request.Request(
        PASSPORT_URL + path, headers={"Host": HOST_HEADER})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as err:
        fail("GET %s%s failed: %s" % (PASSPORT_URL, path, err))


def psql(query, *variables):
    """Run a query in the postgres fixture; return stripped stdout.

    The query goes through stdin (kubectl exec -i) because psql -c bypasses
    variable interpolation (:'name' would reach the server verbatim).
    """
    args = ["exec", "-i", "deploy/postgres", "--",
            "psql", "-U", "postgres", "-d", "passport", "-tA"]
    for var in variables:
        args += ["-v", var]
    cmd = ["kubectl", "-n", NAMESPACE] + args
    proc = subprocess.run(cmd, input=query, capture_output=True, text=True)
    if proc.returncode != 0:
        fail("%s failed: %s" % (" ".join(cmd), proc.stderr.strip()))
    return proc.stdout.strip()


def check_upgrade_job():
    job = kubectl_json("get", "job", "drycc-passport-job-upgrade")
    status = job.get("status", {})
    conditions = {c["type"]: c["status"]
                  for c in status.get("conditions", [])}
    if conditions.get("Complete") != "True" or not status.get("succeeded"):
        fail("upgrade Job not complete: %s" % json.dumps(status))
    ok("job drycc-passport-job-upgrade complete (succeeded=%s)"
       % status["succeeded"])


def check_deployments():
    for name in ("drycc-passport-api", "drycc-passport-celery"):
        dep = kubectl_json("get", "deployment", name)
        replicas = dep["spec"]["replicas"]
        ready = dep.get("status", {}).get("readyReplicas", 0)
        if replicas < 1 or ready != replicas:
            fail("deployment %s not ready: readyReplicas=%s replicas=%s"
                 % (name, ready, replicas))
        ok("deployment %s ready (%s/%s)" % (name, ready, replicas))


def check_health_endpoints():
    for path in ("/healthz", "/readiness"):
        status, body = http_get(path)
        if status != 200:
            fail("GET %s returned %s: %s" % (path, status, body[:200]))
        ok("GET %s returned 200" % path)


def check_credentials_secret():
    secret = kubectl_json("get", "secret", "passport-creds")
    data = secret.get("data", {})
    if not data:
        fail("passport-creds has no data keys")
    # Key names and decoded lengths only; never values.
    for key in sorted(data):
        decoded = base64.b64decode(data[key])
        print("secret passport-creds key=%s length=%d" % (key, len(decoded)))
    rsa_key = base64.b64decode(data.get("oidc-rsa-private-key", ""))
    if not rsa_key.strip():
        fail("passport-creds oidc-rsa-private-key is missing or empty")
    ok("passport-creds oidc-rsa-private-key present (length=%d)" % len(rsa_key))
    for key in ("admin-username", "admin-password"):
        if not base64.b64decode(data.get(key, "")).strip():
            fail("passport-creds %s is missing or empty" % key)
    ok("passport-creds admin credentials present")


def check_admin_user():
    admin_user = os.environ.get("PASSPORT_ADMIN_USER", "")
    admin_password = os.environ.get("PASSPORT_ADMIN_PASSWORD", "")
    if not admin_user or not admin_password:
        fail("PASSPORT_ADMIN_USER/PASSPORT_ADMIN_PASSWORD not exported")
    ok("admin credentials exported (user length=%d, password length=%d)"
       % (len(admin_user), len(admin_password)))
    count = psql(
        "select count(*) from api_user "
        "where username = :'username' and is_superuser and is_active",
        "username=%s" % admin_user)
    if count != "1":
        fail("expected exactly one active superuser %r, found %s"
             % (admin_user, count))
    ok("admin user %r exists as active superuser" % admin_user)


def check_applications():
    out = psql("select name, allowed_scopes from api_application order by name")
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        name, _, scopes = line.partition("|")
        rows.append((name.strip(), scopes.strip()))
    if rows != EXPECTED_APPLICATIONS:
        fail("application rows differ from initApplications:\n"
             "expected: %s\nactual:   %s" % (EXPECTED_APPLICATIONS, rows))
    ok("oauth2 applications match initApplications (%d rows)" % len(rows))


def check_oidc_discovery():
    status, body = http_get("/oauth/.well-known/openid-configuration")
    if status != 200:
        fail("GET /oauth/.well-known/openid-configuration returned %s: %s"
             % (status, body[:200]))
    try:
        doc = json.loads(body)
    except ValueError:
        fail("openid-configuration is not JSON: %s" % body[:200])
    if not doc.get("issuer"):
        fail("openid-configuration has no issuer: %s" % body[:200])
    ok("GET /oauth/.well-known/openid-configuration returned 200 (issuer=%s)"
       % doc["issuer"])


def cmd_install_migrate():
    check_upgrade_job()
    check_deployments()
    check_health_endpoints()
    check_credentials_secret()
    check_applications()
    check_admin_user()
    check_oidc_discovery()
    print("PASS install-migrate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install-migrate",
                   help="assert install, migration, and seed state")
    args = parser.parse_args()
    if args.command == "install-migrate":
        cmd_install_migrate()
    else:
        fail("unknown command: %s" % args.command)


if __name__ == "__main__":
    main()
