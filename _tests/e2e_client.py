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

The service-token scenario reads the builder/manager application credentials
directly from the passport-creds Secret (secret_value); no extra environment
exports are required.

Secret values are never printed; only key names and lengths.
"""

import argparse
import base64
import hashlib
import html.parser
import http.cookiejar
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

NAMESPACE = "drycc"
PASSPORT_URL = os.environ.get("PASSPORT_URL", "http://127.0.0.1:18080")
HOST_HEADER = os.environ.get("PASSPORT_HOST_HEADER", "drycc.example.test")
USER_AGENT = "drycc-passport-e2e/1.0"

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

# Service applications exercised by the service-token scenario: each requests
# a client_credentials token for its only allowed scope. Keep in sync with
# _tests/values.yaml initApplications.
SERVICE_APPLICATIONS = [
    ("builder", "controller:hook"),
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


def secret_value(key):
    """Decode one passport-creds Secret key; never print the value."""
    encoded = kubectl("get", "secret", "passport-creds",
                      "-o", "jsonpath={.data.%s}" % key)
    if not encoded:
        fail("passport-creds has no key %s" % key)
    return base64.b64decode(encoded).decode("utf-8")


def pkce_challenge(verifier):
    """RFC 7636 S256 challenge: base64url(sha256(verifier)), no padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorize_url(base, client_id, redirect_uri, scopes, state, challenge):
    """Build an authorization-code + PKCE request URL.

    The verifier itself must never appear in the URL; only its S256 challenge
    is sent to /oauth/authorize/.
    """
    params = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    return "%s/oauth/authorize/?%s" % (base.rstrip("/"), params)


def extract_code_from_location(location):
    """Return the authorization code from a redirect Location header.

    Raises ValueError when the code parameter is missing or empty, so an
    error redirect can never be mistaken for a successful authorization.
    """
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    codes = query.get("code") or []
    if not codes or not codes[0]:
        raise ValueError("redirect Location has no code: %s" % location)
    return codes[0]


class _HiddenInputParser(html.parser.HTMLParser):
    """Collect <input type="hidden"> name/value pairs from an HTML form."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        if tag != "input":
            return
        attrs = dict(attrs)
        if attrs.get("type") == "hidden" and attrs.get("name"):
            self.fields[attrs["name"]] = attrs.get("value") or ""


def hidden_inputs(markup):
    """Scrape hidden form fields (e.g. csrfmiddlewaretoken) from HTML."""
    parser = _HiddenInputParser()
    parser.feed(markup)
    parser.close()
    return parser.fields


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects; scenarios need the raw Location header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """HTTP client with a cookie jar, the platform Host header, and no
    automatic redirect following.

    Every request carries Host: HOST_HEADER because Django only accepts
    *.example.test hosts (ALLOWED_HOSTS) behind the port-forward.
    """

    def __init__(self, base, host=None):
        self.base = base.rstrip("/")
        self.host = host or HOST_HEADER
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
            _NoRedirect())

    def request(self, method, path, data=None, headers=None):
        """Return (status, headers, body); 3xx responses are not followed."""
        url = path if path.startswith(("http://", "https://")) \
            else self.base + path
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Host", self.host)
        req.add_header("User-Agent", USER_AGENT)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            resp = self.opener.open(req, timeout=15)
        except urllib.error.HTTPError as err:
            resp = err
        except (urllib.error.URLError, OSError) as err:
            fail("%s %s failed: %s" % (method, url, err))
        with resp:
            body = resp.read().decode("utf-8", "replace")
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.code
            return (status,
                    {k.lower(): v for k, v in resp.headers.items()},
                    body)

    def get(self, path, headers=None):
        status, _, body = self.request("GET", path, headers=headers)
        return status, body

    def post_form(self, path, fields, headers=None):
        data = urllib.parse.urlencode(fields).encode("utf-8")
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        status, _, body = self.request("POST", path, data=data,
                                       headers=merged)
        return status, body

    def csrf_token(self, path):
        """GET a form page and return its csrfmiddlewaretoken value."""
        status, body = self.get(path)
        if status != 200:
            fail("GET %s for CSRF token returned %s: %s"
                 % (path, status, body[:200]))
        token = hidden_inputs(body).get("csrfmiddlewaretoken")
        if not token:
            fail("GET %s has no csrfmiddlewaretoken hidden input" % path)
        return token

    def json(self, method, path, fields=None, headers=None):
        """Perform a request and parse the response body as JSON."""
        if fields is not None:
            status, body = self.post_form(path, fields, headers=headers)
        else:
            status, _, body = self.request(method, path, headers=headers)
        try:
            return status, json.loads(body)
        except ValueError:
            fail("%s %s response is not JSON (status %s): %s"
                 % (method, path, status, body[:200]))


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


def service_token():
    """client_credentials tokens for builder/manager, plus scope rejection.

    Credentials come from passport-creds (never printed; lengths only).
    Scope rejection is proven with POST /messages/ (GET returns 405 for any
    scope) and GET /user/info, which requires the openid scope.
    """
    client = Client(PASSPORT_URL)
    for name, scope in SERVICE_APPLICATIONS:
        key = secret_value("drycc-passport-%s-key" % name)
        secret = secret_value("drycc-passport-%s-secret" % name)
        ok("%s credentials loaded from passport-creds "
           "(key length=%d, secret length=%d)" % (name, len(key), len(secret)))
        status, doc = client.json("POST", "/oauth/token/", fields={
            "grant_type": "client_credentials",
            "client_id": key,
            "client_secret": secret,
            "scope": scope,
        })
        if status != 200:
            fail("%s client_credentials request returned %s (error=%s: %s)"
                 % (name, status, doc.get("error"),
                    str(doc.get("error_description"))[:200]))
        token = doc.get("access_token")
        if not token:
            fail("%s token response has no access_token" % name)
        if str(doc.get("token_type", "")).lower() != "bearer":
            fail("%s token_type is %r, expected Bearer"
                 % (name, doc.get("token_type")))
        if doc.get("scope") != scope:
            fail("%s token scope %r differs from requested %r"
                 % (name, doc.get("scope"), scope))
        ok("%s client_credentials token issued (scope=%s, token length=%d)"
           % (name, doc["scope"], len(token)))
        auth = {"Authorization": "Bearer %s" % token}
        status, body = client.get("/user/info", headers=auth)
        if status != 403:
            fail("%s token: GET /user/info returned %s, expected 403: %s"
                 % (name, status, body[:200]))
        ok("%s token rejected by GET /user/info (403, openid required)"
           % name)
        status, body = client.post_form("/messages/", {}, headers=auth)
        if status != 403:
            fail("%s token: POST /messages/ returned %s, expected 403: %s"
                 % (name, status, body[:200]))
        ok("%s token rejected by POST /messages/ "
           "(403, passport:message required)" % name)
    print("PASS service-token")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install-migrate",
                   help="assert install, migration, and seed state")
    sub.add_parser("service-token",
                   help="assert client-credentials tokens and scope rejection")
    args = parser.parse_args()
    if args.command == "install-migrate":
        cmd_install_migrate()
    elif args.command == "service-token":
        service_token()
    else:
        fail("unknown command: %s" % args.command)


if __name__ == "__main__":
    main()
