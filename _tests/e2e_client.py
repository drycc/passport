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
  MAILPIT_URL            Mailpit HTTP API base URL (port-forward),
                         e.g. http://127.0.0.1:18025; exported by
                         start_mailpit_port_forward for the mail scenarios
  E2E_INSTALL_JOB        upgrade Job name captured before helm upgrade;
                         exported by the upgrade-content-change scenario

The service-token scenario reads the builder/manager application credentials
directly from the passport-creds Secret (secret_value); no extra environment
exports are required. The login-pkce scenario likewise reads the e2e
application credentials (drycc-passport-e2e-key/-secret) from passport-creds.

Secret values are never printed; only key names and lengths.
"""

import argparse
import base64
import hashlib
import html.parser
import http.cookiejar
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NAMESPACE = "drycc"
PASSPORT_URL = os.environ.get("PASSPORT_URL", "http://127.0.0.1:18080")
HOST_HEADER = os.environ.get("PASSPORT_HOST_HEADER", "drycc.example.test")
MAILPIT_URL = os.environ.get("MAILPIT_URL", "http://127.0.0.1:18025")
USER_AGENT = "drycc-passport-e2e/1.0"

# Bounded wait for Celery/SMTP delivery into Mailpit.
MAILPIT_POLL_SECONDS = 120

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

# The extra application seeded by _tests/values-upgrade.yaml. Keep in sync
# with that file; the upgrade-content-change scenario expects the base rows
# plus this one, ordered by name.
UPGRADE_APPLICATION = ("e2e-upgrade", "passport:message")
EXPECTED_UPGRADE_APPLICATIONS = sorted(
    EXPECTED_APPLICATIONS + [UPGRADE_APPLICATION])

# Stable label on the revision-suffixed upgrade Jobs
# (drycc-passport-job-upgrade-<release revision>); the latest Job is
# discovered by this selector, never by a fixed name.
UPGRADE_JOB_SELECTOR = "component=drycc-passport-job-upgrade"

# Service applications exercised by the service-token scenario: each requests
# a client_credentials token for its only allowed scope. Keep in sync with
# _tests/values.yaml initApplications.
SERVICE_APPLICATIONS = [
    ("builder", "controller:hook"),
    ("manager", "controller:blocklist"),
]

# The e2e authorization-code application (initApplications in
# _tests/values.yaml). Its credentials are read from passport-creds via
# secret_value; no orchestrator exports are needed.
E2E_REDIRECT_URI = "https://e2e.invalid/callback"
E2E_SCOPES = "openid profile email"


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


def authorize_url(base, client_id, redirect_uri, scopes, state, challenge,
                  method="S256", nonce=None):
    """Build an authorization-code + PKCE request URL.

    Only S256 is accepted: the test deployment sets PKCE_REQUIRED and
    COMPLIANT_BCP_RFC9700_PKCE_METHOD, so the server rejects plain
    challenges and this helper refuses to build one.

    The verifier itself must never appear in the URL; only its S256 challenge
    is sent to /oauth/authorize/.
    """
    if method != "S256":
        raise ValueError("code_challenge_method must be S256, got %r" % method)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": method,
    }
    if nonce is not None:
        params["nonce"] = nonce
    return "%s/oauth/authorize/?%s" % (
        base.rstrip("/"), urllib.parse.urlencode(params))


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


# Redirect query parameters whose values are credentials. Failure
# diagnostics must never print them, even though they are short-lived.
REDACTED_LOCATION_PARAMS = frozenset(
    ["code", "access_token", "refresh_token", "id_token"])


def redact_location(location):
    """Return a redirect URL safe to print in failure diagnostics.

    The values of code, access_token, refresh_token, and id_token become
    <redacted>; scheme, host, path, fragment, and other parameters (state,
    error, error_description) are preserved so the message stays
    diagnosable without leaking credentials.
    """
    split = urllib.parse.urlsplit(location)
    params = urllib.parse.parse_qsl(split.query, keep_blank_values=True)
    redacted = [
        (key, "<redacted>" if key in REDACTED_LOCATION_PARAMS else value)
        for key, value in params
    ]
    # quote_via=quote with <> safe keeps the <redacted> marker readable.
    query = urllib.parse.urlencode(redacted, quote_via=urllib.parse.quote,
                                   safe="<>")
    return urllib.parse.urlunsplit(
        (split.scheme, split.netloc, split.path, query, split.fragment))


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


def parse_hidden_form(markup):
    """Scrape hidden form fields (e.g. csrfmiddlewaretoken) from HTML."""
    parser = _HiddenInputParser()
    parser.feed(markup)
    parser.close()
    return parser.fields


# Backward-compatible alias for the original helper name.
hidden_inputs = parse_hidden_form


def frontend_asset_paths(markup):
    """Return the /assets/... paths referenced by src/href attributes.

    The built frontend shell (web/dist/index.html) references hashed
    bundle files under STATIC_URL=/assets/; the frontend scenario fetches
    one of them through the same platform Host header.
    """
    return re.findall(r"(?:src|href)=[\"'](/assets/[^\"']+)[\"']", markup)


def strip_secret_document(manifest, name):
    """Drop the ``kind: Secret`` document named ``name`` from rendered YAML.

    The chart regenerates passport-creds random values (and the OIDC RSA
    key) on every render, so the re-render idempotency diff must exclude
    exactly that document. Documents are split on lines that are exactly
    ``---`` (helm template's separator); a document is dropped only when it
    is a Secret whose metadata.name matches at the top-level indentation.
    """
    kept = []
    for doc in re.split(r"(?m)^---[ \t]*$", manifest):
        if re.search(r"(?m)^kind:[ \t]*Secret[ \t]*$", doc) and re.search(
                r"(?m)^  name:[ \t]*%s[ \t]*$" % re.escape(name), doc):
            continue
        kept.append(doc)
    return "---".join(kept)


# Exact key set exposed by GET /user/tokens; keep in sync with
# api.serializers.UserTokensSerializer.Meta.fields. Any other key (notably
# a raw token value) means the redaction contract is broken.
TOKEN_LIST_KEYS = frozenset(
    ["id", "application", "expires", "scope", "created", "updated"])

# PKCS#1 v1.5 DigestInfo prefix for SHA-256 (RFC 8017 section 9.2). The
# encoded message is 0x00 || 0x01 || 0xff.. || 0x00 || prefix || digest.
SHA256_DIGEST_INFO_PREFIX = bytes.fromhex(
    "3031300d060960864801650304020105000420")


def b64url_decode(segment):
    """Decode one unpadded base64url JWT/JWK segment to bytes."""
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def select_jwks_key(jwks, kid):
    """Return the single JWKS key whose kid matches the JWT header.

    Raises ValueError when the document has no keys list, no key matches,
    or more than one key matches; an ambiguous key set must never silently
    pick a key.
    """
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    if not isinstance(keys, list):
        raise ValueError("JWKS document has no keys list")
    matches = [key for key in keys
               if isinstance(key, dict) and key.get("kid") == kid]
    if len(matches) != 1:
        raise ValueError("expected exactly one JWKS key with kid %r, "
                         "found %d" % (kid, len(matches)))
    return matches[0]


def verify_rs256(signing_input, signature, n, e):
    """Verify an RS256 signature with stdlib-only RSA (no crypto dependency).

    signing_input is the ASCII "header.payload" bytes, signature the raw
    decoded signature bytes, and n/e the unpadded base64url modulus and
    exponent from JWKS. Returns True only when m = signature^e mod n
    reproduces the full PKCS#1 v1.5 encoded block for SHA-256.
    """
    modulus = int.from_bytes(b64url_decode(n), "big")
    exponent = int.from_bytes(b64url_decode(e), "big")
    sig_int = int.from_bytes(signature, "big")
    if modulus <= 0 or exponent <= 0 or sig_int >= modulus:
        return False
    k = (modulus.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    digest_info = SHA256_DIGEST_INFO_PREFIX + hashlib.sha256(
        signing_input).digest()
    if k < len(digest_info) + 11:
        return False
    encoded = pow(sig_int, exponent, modulus).to_bytes(k, "big")
    expected = (b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3)
                + b"\x00" + digest_info)
    return encoded == expected


def jwt_parts(token):
    """Split a compact JWS into (header, claims, signing_input, signature).

    signing_input is the exact ASCII bytes that were signed; signature is
    the raw decoded bytes. Raises ValueError for malformed tokens.
    """
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise ValueError("token is not a three-part compact JWS")
    try:
        header = json.loads(b64url_decode(parts[0]))
        claims = json.loads(b64url_decode(parts[1]))
    except (ValueError, TypeError) as err:
        raise ValueError("token header/payload is not valid JSON: %s" % err)
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise ValueError("token header/payload is not a JSON object")
    signing_input = (parts[0] + "." + parts[1]).encode("ascii")
    return header, claims, signing_input, b64url_decode(parts[2])


def token_list_items(doc):
    """Extract token rows from GET /user/tokens.

    Accepts the DRF paginated shape ({"count", "results", ...}) or a bare
    list; raises ValueError for anything else so a malformed response can
    never pass the redaction assertions vacuously.
    """
    if isinstance(doc, list):
        items = doc
    elif isinstance(doc, dict) and isinstance(doc.get("results"), list):
        items = doc["results"]
    else:
        raise ValueError("token list response is neither a bare list nor "
                         "a paginated results document")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("token list item is not a JSON object")
    return items


def check_token_item_keys(item):
    """Raise ValueError unless the item's keys are exactly TOKEN_LIST_KEYS."""
    keys = set(item)
    if keys != TOKEN_LIST_KEYS:
        raise ValueError("token item keys %s differ from the redacted set %s"
                         % (sorted(keys), sorted(TOKEN_LIST_KEYS)))


def mailpit_message_items(doc):
    """Extract message summaries from Mailpit GET /api/v1/messages.

    Mailpit returns {"total", "unread", "messages": [...], ...} with the
    newest message first. Raises ValueError for any other shape so a
    malformed or error response can never pass the mail assertions
    vacuously.
    """
    if not isinstance(doc, dict) or not isinstance(doc.get("messages"), list):
        raise ValueError("Mailpit response has no messages list")
    items = doc["messages"]
    for item in items:
        if not isinstance(item, dict) or not item.get("ID"):
            raise ValueError("Mailpit message summary has no ID")
    return items


def select_mailpit_message(items, subject_contains, to_address=None):
    """Return the newest message whose Subject contains the given text.

    Mailpit lists messages newest first. When to_address is given, the
    recipient must also match, so an older run's mail can never satisfy a
    new assertion. Raises ValueError when nothing matches.
    """
    for item in items:
        if subject_contains not in (item.get("Subject") or ""):
            continue
        if to_address is not None:
            addresses = [a.get("Address") for a in item.get("To") or []
                         if isinstance(a, dict)]
            if to_address not in addresses:
                continue
        return item
    raise ValueError("no Mailpit message with subject containing %r%s"
                     % (subject_contains,
                        " to %s" % to_address if to_address else ""))


def first_url(text):
    """Return the first http(s) URL in a plain-text mail body.

    Raises ValueError when the body has no URL; an activation link must
    never be guessed. Trailing sentence punctuation is stripped.
    """
    match = re.search(r"https?://[^\s<>\"']+", text or "")
    if not match:
        raise ValueError("mail body contains no URL")
    return match.group(0).rstrip(".,;")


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
        token = parse_hidden_form(body).get("csrfmiddlewaretoken")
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


def upgrade_job_revision(job):
    """Numeric release-revision suffix of an upgrade Job's name."""
    name = job.get("metadata", {}).get("name", "")
    suffix = name.rsplit("-", 1)[-1]
    if not suffix.isdigit():
        raise ValueError("upgrade Job %r has no numeric revision suffix" % name)
    return int(suffix)


def select_latest_upgrade_job(items):
    """Pick the newest upgrade Job by release revision, numerically.

    Raises ValueError for an empty list or a name without a revision
    suffix; a missing Job must never pass silently.
    """
    if not items:
        raise ValueError("no upgrade Jobs found for %s" % UPGRADE_JOB_SELECTOR)
    return max(items, key=upgrade_job_revision)


def check_upgrade_job():
    """Assert the latest revision-suffixed upgrade Job completed.

    Returns the Job name so callers can compare it across upgrades.
    """
    jobs = kubectl_json("get", "jobs", "-l", UPGRADE_JOB_SELECTOR)
    try:
        job = select_latest_upgrade_job(jobs.get("items", []))
    except ValueError as err:
        fail(str(err))
    name = job["metadata"]["name"]
    status = job.get("status", {})
    conditions = {c["type"]: c["status"]
                  for c in status.get("conditions", [])}
    if conditions.get("Complete") != "True" or not status.get("succeeded"):
        fail("upgrade Job %s not complete: %s" % (name, json.dumps(status)))
    ok("job %s complete (succeeded=%s)" % (name, status["succeeded"]))
    return name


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


def application_rows():
    """Read (name, allowed_scopes) rows from api_application, ordered."""
    out = psql("select name, allowed_scopes from api_application order by name")
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        name, _, scopes = line.partition("|")
        rows.append((name.strip(), scopes.strip()))
    return rows


def check_applications(expected=None):
    expected = EXPECTED_APPLICATIONS if expected is None else expected
    rows = application_rows()
    if rows != expected:
        fail("application rows differ from initApplications:\n"
             "expected: %s\nactual:   %s" % (expected, rows))
    ok("oauth2 applications match initApplications (%d rows)" % len(rows))


# Waiting reasons that mean a Pod is broken, not merely starting.
BAD_WAITING_REASONS = frozenset([
    "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull",
    "CreateContainerConfigError", "CreateContainerError",
])


def check_failed_pods():
    """No Passport Pod may be Failed, crash-looping, or image-broken."""
    pods = kubectl_json("get", "pods", "-l", "app=drycc-passport")
    items = pods.get("items", [])
    if not items:
        fail("no pods found for app=drycc-passport")
    for pod in items:
        name = pod["metadata"]["name"]
        status = pod.get("status", {})
        if status.get("phase") == "Failed":
            fail("pod %s is in phase Failed" % name)
        statuses = (status.get("containerStatuses", [])
                    + status.get("initContainerStatuses", []))
        for cs in statuses:
            waiting = cs.get("state", {}).get("waiting", {})
            if waiting.get("reason") in BAD_WAITING_REASONS:
                fail("pod %s container %s waiting: %s"
                     % (name, cs.get("name"), waiting.get("reason")))
            terminated = cs.get("lastState", {}).get("terminated", {})
            if terminated and terminated.get("exitCode", 0) != 0:
                fail("pod %s container %s previously terminated with "
                     "exitCode %s" % (name, cs.get("name"),
                                      terminated.get("exitCode")))
    ok("no failed or crash-looping Passport pods (%d checked)" % len(items))


def check_api_rolled():
    """The values change must have rolled the API Deployment.

    generation >= 2 proves the pod template changed after install; the
    DRYCC_DEBUG env entry proves values-upgrade.yaml actually landed.
    """
    dep = kubectl_json("get", "deployment", "drycc-passport-api")
    generation = dep["metadata"]["generation"]
    if generation < 2:
        fail("API deployment generation is %s; the values change did not "
             "trigger a rollout" % generation)
    status = dep.get("status", {})
    replicas = dep["spec"]["replicas"]
    if (status.get("observedGeneration") != generation
            or status.get("updatedReplicas") != replicas):
        fail("API rollout incomplete: %s" % json.dumps(status))
    env = {}
    for container in dep["spec"]["template"]["spec"]["containers"]:
        for item in container.get("env", []):
            if "value" in item:
                env[item["name"]] = item["value"]
    if env.get("DRYCC_DEBUG") != "False":
        fail("API pod template DRYCC_DEBUG is %r, expected 'False' from "
             "values-upgrade.yaml" % env.get("DRYCC_DEBUG"))
    ok("API rolled to generation %s with DRYCC_DEBUG=False" % generation)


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


def _e2e_credentials():
    """Read the e2e application's client_id/secret from passport-creds."""
    return (secret_value("drycc-passport-e2e-key"),
            secret_value("drycc-passport-e2e-secret"))


def admin_login(client, username, password, login_path="/user/login/"):
    """GET the login form and POST the credentials with its CSRF token.

    The form carries username, password, a hidden next, and
    csrfmiddlewaretoken. Returns the POST's (status, headers, body) without
    judging the outcome: Django re-renders the form with 200 and an error
    for bad credentials and redirects with 302 plus a session cookie for
    good ones. Callers decide what to assert.
    """
    status, _, body = client.request("GET", login_path)
    if status != 200:
        fail("GET %s returned %s, expected login form: %s"
             % (login_path, status, body[:200]))
    fields = parse_hidden_form(body)
    token = fields.get("csrfmiddlewaretoken")
    if not token:
        fail("login form at %s has no csrfmiddlewaretoken" % login_path)
    data = urllib.parse.urlencode({
        "username": username,
        "password": password,
        "next": fields.get("next", ""),
        "csrfmiddlewaretoken": token,
    }).encode("utf-8")
    # The form action is the bare login path; next rides in the hidden field.
    action = urllib.parse.urlsplit(login_path).path
    return client.request(
        "POST", action, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})


def _login(client, login_path):
    """Log the exported admin credentials in; return the redirect Location.

    A successful login returns 302 (failed login re-renders the form with
    200), so the redirect is the proof of success.
    """
    username = os.environ.get("PASSPORT_ADMIN_USER", "")
    password = os.environ.get("PASSPORT_ADMIN_PASSWORD", "")
    if not username or not password:
        fail("PASSPORT_ADMIN_USER/PASSPORT_ADMIN_PASSWORD not exported")
    status, headers, body = admin_login(client, username, password, login_path)
    if status != 302:
        fail("login POST returned %s, expected 302 (bad credentials?): %s"
             % (status, body[:200]))
    return headers.get("location", "")


def login_session():
    """Log the admin user in and return the authenticated Client.

    The returned Client owns the session cookie jar; later scenarios reuse
    it for authenticated requests without repeating the login dance.
    """
    client = Client(PASSPORT_URL)
    _login(client, "/user/login/")
    return client


def _authorize_grant(scopes, nonce=None):
    """Run the browser-like authorization-code + PKCE flow up to the code.

    GET authorize (unauthenticated) -> login redirect -> POST credentials ->
    GET the consent form -> POST allow=Authorize -> read code from Location.
    The final redirect is never followed. Returns the fields needed to
    exchange the code at /oauth/token/ (the correct code_verifier included).
    """
    client_id, client_secret = _e2e_credentials()
    verifier = secrets.token_urlsafe(48)
    challenge = pkce_challenge(verifier)
    state = secrets.token_urlsafe(16)
    nonce = nonce if nonce is not None else secrets.token_urlsafe(16)
    url = authorize_url(PASSPORT_URL, client_id, E2E_REDIRECT_URI, scopes,
                        state, challenge, nonce=nonce)
    split = urllib.parse.urlsplit(url)
    path = split.path + ("?" + split.query if split.query else "")

    client = Client(PASSPORT_URL)
    # 1. Unauthenticated authorize request redirects to the login form.
    status, headers, body = client.request("GET", path)
    if status != 302:
        fail("unauthenticated GET authorize returned %s, expected 302: %s"
             % (status, body[:200]))
    login_location = headers.get("location", "")
    if "/user/login/" not in login_location:
        fail("authorize redirect did not point to login: %s" % login_location)
    # 2-3. Log in; the hidden next returns us to the authorize URL.
    _login(client, login_location)
    # 4. Authenticated authorize request renders the consent form.
    status, _, body = client.request("GET", path)
    if status != 200:
        fail("authenticated GET authorize returned %s, expected form: %s"
             % (status, body[:200]))
    fields = parse_hidden_form(body)
    for key in ("csrfmiddlewaretoken", "client_id", "response_type",
                "code_challenge", "code_challenge_method"):
        if not fields.get(key):
            fail("authorize form missing hidden field %s" % key)
    if fields["code_challenge"] != challenge:
        fail("authorize form code_challenge does not match the request")
    if fields["code_challenge_method"] != "S256":
        fail("authorize form code_challenge_method is %r, expected S256"
             % fields["code_challenge_method"])
    # 5. Approve; read the code from Location, never follow the redirect.
    fields["allow"] = "Authorize"
    data = urllib.parse.urlencode(fields).encode("utf-8")
    status, headers, body = client.request(
        "POST", "/oauth/authorize/", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    if status != 302:
        fail("authorize POST returned %s, expected 302: %s"
             % (status, body[:200]))
    location = headers.get("location", "")
    if not location.startswith(E2E_REDIRECT_URI):
        fail("authorize redirect is not the e2e callback: %s"
             % redact_location(location))
    code = extract_code_from_location(location)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    if query.get("state") != [state]:
        fail("authorize redirect state mismatch: %s"
             % redact_location(location))
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": E2E_REDIRECT_URI,
        "code": code,
        "code_verifier": verifier,
        "state": state,
        "nonce": nonce,
    }


def _exchange_code(grant, verifier=None):
    """POST /oauth/token/ for an authorization_code grant.

    verifier overrides the grant's correct code_verifier (negative cases).
    Returns (status, parsed_json).
    """
    fields = {
        "grant_type": "authorization_code",
        "code": grant["code"],
        "redirect_uri": grant["redirect_uri"],
        "client_id": grant["client_id"],
        "client_secret": grant["client_secret"],
        "code_verifier": (verifier if verifier is not None
                          else grant["code_verifier"]),
    }
    client = Client(PASSPORT_URL)
    return client.json("POST", "/oauth/token/", fields=fields)


def authorize_and_token(scopes, nonce=None):
    """Full authorization-code + S256 PKCE flow; return the token response.

    The returned dict carries at least access_token, refresh_token,
    id_token (when openid is requested), scope, and the nonce that was sent.
    Shared by login_pkce and the OIDC-claims scenario.
    """
    grant = _authorize_grant(scopes, nonce=nonce)
    status, doc = _exchange_code(grant)
    if status != 200:
        fail("authorization_code token request returned %s (error=%s: %s)"
             % (status, doc.get("error"),
                str(doc.get("error_description"))[:200]))
    required = ["access_token", "refresh_token", "scope"]
    if "openid" in scopes.split():
        required.append("id_token")
    for key in required:
        if not doc.get(key):
            fail("token response has no %s" % key)
    result = dict(doc)
    result["nonce"] = grant["nonce"]
    return result


def login_pkce():
    """Authorization-code + S256 PKCE scenario, including negative cases."""
    scopes = E2E_SCOPES
    tokens = authorize_and_token(scopes)
    if tokens["scope"] != scopes:
        fail("token scope %r differs from requested %r"
             % (tokens["scope"], scopes))
    ok("authorization-code + S256 PKCE tokens issued "
       "(scope=%s, access length=%d, id_token length=%d)"
       % (tokens["scope"], len(tokens["access_token"]),
          len(tokens["id_token"])))

    # Negative: a wrong code_verifier must be rejected with invalid_grant.
    grant = _authorize_grant(scopes)
    wrong = secrets.token_urlsafe(48)
    while wrong == grant["code_verifier"]:
        wrong = secrets.token_urlsafe(48)
    status, doc = _exchange_code(grant, verifier=wrong)
    if status != 400 or doc.get("error") != "invalid_grant":
        fail("wrong verifier: expected 400 invalid_grant, got %s %s"
             % (status, doc))
    ok("wrong code_verifier rejected (400 invalid_grant)")

    # Negative: a replayed authorization code must be rejected.
    grant = _authorize_grant(scopes)
    status, doc = _exchange_code(grant)
    if status != 200:
        fail("replay setup: first exchange returned %s: %s" % (status, doc))
    status, doc = _exchange_code(grant)
    if status != 400 or doc.get("error") != "invalid_grant":
        fail("replayed code: expected 400 invalid_grant, got %s %s"
             % (status, doc))
    ok("replayed authorization code rejected (400 invalid_grant)")
    print("PASS login-pkce")


def oidc():
    """OIDC discovery, JWKS-verified RS256 ID token, and userinfo.

    The ID token signature is verified with pow()-based RSA against the
    JWKS key selected by the token header's kid; no crypto dependency.
    Token values are never printed, only lengths and claim names.
    """
    nonce = secrets.token_urlsafe(16)
    tokens = authorize_and_token(E2E_SCOPES, nonce=nonce)
    client_id, _ = _e2e_credentials()
    client = Client(PASSPORT_URL)

    status, discovery = client.json(
        "GET", "/oauth/.well-known/openid-configuration")
    if status != 200:
        fail("GET openid-configuration returned %s" % status)
    issuer = discovery.get("issuer")
    jwks_uri = discovery.get("jwks_uri")
    if not issuer or not jwks_uri:
        fail("openid-configuration lacks issuer or jwks_uri")
    ok("discovery returned 200 (issuer=%s)" % issuer)

    jwks_path = urllib.parse.urlsplit(jwks_uri).path
    status, jwks = client.json("GET", jwks_path)
    if status != 200:
        fail("GET %s returned %s" % (jwks_path, status))

    try:
        header, claims, signing_input, signature = jwt_parts(tokens["id_token"])
    except ValueError as err:
        fail("ID token parse failed: %s" % err)
    if header.get("alg") != "RS256":
        fail("ID token alg is %r, expected RS256" % header.get("alg"))
    try:
        key = select_jwks_key(jwks, header.get("kid"))
    except ValueError as err:
        fail("JWKS key selection failed: %s" % err)
    if not verify_rs256(signing_input, signature, key["n"], key["e"]):
        fail("ID token RS256 signature failed against JWKS kid %s"
             % header.get("kid"))
    ok("ID token RS256 signature verified (kid=%s, length=%d)"
       % (header.get("kid"), len(tokens["id_token"])))

    if claims.get("iss") != issuer:
        fail("ID token iss %r differs from discovery issuer %r"
             % (claims.get("iss"), issuer))
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        fail("ID token aud does not contain the e2e client_id")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        fail("ID token exp is missing or already past: %r" % exp)
    if not claims.get("sub"):
        fail("ID token has no sub claim")
    if claims.get("nonce") != nonce:
        fail("ID token nonce does not match the authorization request")
    ok("ID token claims verified (iss, aud, exp, sub, exact nonce)")

    status, body = client.get(
        "/oauth/userinfo/",
        headers={"Authorization": "Bearer %s" % tokens["access_token"]})
    if status != 200:
        fail("GET /oauth/userinfo/ returned %s: %s" % (status, body[:200]))
    try:
        userinfo = json.loads(body)
    except ValueError:
        fail("userinfo response is not JSON")
    if userinfo.get("sub") != claims["sub"]:
        fail("userinfo sub differs from the ID token sub")
    ok("GET /oauth/userinfo/ returned 200 (sub matches ID token)")
    print("PASS oidc")


def refresh_rotation():
    """Refresh rotation, replay rejection, and revocation of a live token.

    The deployment sets ROTATE_REFRESH_TOKEN, REFRESH_TOKEN_REUSE_PROTECTION,
    and a zero grace period: replaying a consumed refresh token revokes the
    whole token family, so the rotated refresh token must also stop working.
    That replay consequence is asserted separately from the revocation
    proof, which uses a fresh independent token family: revoke its live
    refresh token via /oauth/revoke_token/, then assert both the refresh
    grant and its bound access token are dead.
    """
    tokens = authorize_and_token(E2E_SCOPES)
    client_id, client_secret = _e2e_credentials()
    client = Client(PASSPORT_URL)
    old_access = tokens["access_token"]
    old_refresh = tokens["refresh_token"]

    def refresh(refresh_token):
        return client.json("POST", "/oauth/token/", fields={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        })

    status, doc = refresh(old_refresh)
    if status != 200:
        fail("refresh request returned %s (error=%s)"
             % (status, doc.get("error")))
    new_access = doc.get("access_token")
    new_refresh = doc.get("refresh_token")
    if not new_access or not new_refresh:
        fail("refresh response lacks access_token or refresh_token")
    if new_access == old_access:
        fail("rotated access token equals the old access token")
    if new_refresh == old_refresh:
        fail("rotated refresh token equals the old refresh token")
    ok("refresh rotated both tokens (access length=%d, refresh length=%d)"
       % (len(new_access), len(new_refresh)))

    status, doc = refresh(old_refresh)
    if status != 400 or doc.get("error") != "invalid_grant":
        fail("replayed refresh token: expected 400 invalid_grant, got %s %s"
             % (status, doc.get("error")))
    ok("replayed refresh token rejected (400 invalid_grant)")

    # Reuse protection revokes the whole family on replay, so the rotated
    # successor must also fail. This consequence belongs to the replay,
    # not to the revocation endpoint.
    status, doc = refresh(new_refresh)
    if status != 400 or doc.get("error") != "invalid_grant":
        fail("rotated successor after replay: expected 400 invalid_grant, "
             "got %s %s" % (status, doc.get("error")))
    ok("rotated successor refresh rejected after replay (family revoked)")

    # Prove /oauth/revoke_token/ on a fresh independent family that replay
    # protection has never touched: the refresh token is live until the
    # revocation request, and both it and its bound access token must die.
    fresh = authorize_and_token(E2E_SCOPES)
    fresh_access = fresh["access_token"]
    fresh_refresh = fresh["refresh_token"]
    auth = {"Authorization": "Bearer %s" % fresh_access}
    status, body = client.get("/oauth/userinfo/", headers=auth)
    if status != 200:
        fail("fresh access token before revocation: userinfo returned %s: %s"
             % (status, body[:200]))
    ok("fresh independent family issued; access token live (userinfo 200)")

    status, body = client.post_form("/oauth/revoke_token/", {
        "token": fresh_refresh,
        "token_type_hint": "refresh_token",
        "client_id": client_id,
        "client_secret": client_secret,
    })
    if status != 200:
        fail("revoke_token returned %s: %s" % (status, body[:200]))
    ok("live refresh token revoked via /oauth/revoke_token/ (200)")

    status, doc = refresh(fresh_refresh)
    if status != 400 or doc.get("error") != "invalid_grant":
        fail("refresh with revoked token: expected 400 invalid_grant, "
             "got %s %s" % (status, doc.get("error")))
    ok("refresh with the revoked refresh token rejected (400 invalid_grant)")

    status, body = client.get("/oauth/userinfo/", headers=auth)
    if status != 401:
        fail("userinfo after revoking the bound refresh token: expected "
             "401, got %s: %s" % (status, body[:200]))
    ok("bound access token rejected by userinfo after revocation (401)")
    print("PASS refresh-rotation")


def token_redaction():
    """GET /user/tokens exposes only redacted metadata, never raw tokens."""
    tokens = authorize_and_token(E2E_SCOPES)
    known_tokens = {tokens["access_token"], tokens["refresh_token"]}
    client = login_session()
    status, doc = client.json("GET", "/user/tokens")
    if status != 200:
        fail("GET /user/tokens returned %s" % status)
    try:
        items = token_list_items(doc)
    except ValueError as err:
        fail("GET /user/tokens shape invalid: %s" % err)
    if not items:
        fail("GET /user/tokens is empty; expected the issued access token")
    for item in items:
        try:
            check_token_item_keys(item)
        except ValueError as err:
            fail(str(err))
        for field, value in item.items():
            if str(value) in known_tokens:
                fail("token list field %s exposes a raw token value" % field)
    ok("GET /user/tokens redacted (%d items, keys exactly %s)"
       % (len(items), sorted(TOKEN_LIST_KEYS)))
    print("PASS token-redaction")


def rerender_idempotent():
    """Health after a no-op values upgrade (helm upgrade, unchanged values).

    The render-twice diff runs in the orchestrator (rerender_diff in
    e2e_lib.sh) before the upgrade: the chart regenerates passport-creds
    random values on every render, so that Secret document is excluded and
    the rest must be byte-identical. Here we assert the new revision's Job
    completed and the Deployments stayed healthy.
    """
    check_upgrade_job()
    check_deployments()
    check_failed_pods()
    check_health_endpoints()
    print("PASS rerender-idempotent")


def upgrade_content_change():
    """A values upgrade re-runs migrations and rolls the API cleanly.

    values-upgrade.yaml sets environment.DRYCC_DEBUG and adds the
    e2e-upgrade application; external dependency URLs stay unchanged. The
    orchestrator exports E2E_INSTALL_JOB (the Job name before the upgrade).
    """
    install_job = os.environ.get("E2E_INSTALL_JOB", "")
    if not install_job:
        fail("E2E_INSTALL_JOB not exported by the orchestrator")
    job_name = check_upgrade_job()
    if job_name == install_job:
        fail("upgrade Job %s equals the install Job; migrations did not "
             "re-run" % job_name)
    ok("upgrade Job %s differs from install Job %s" % (job_name, install_job))
    check_deployments()
    check_api_rolled()
    check_failed_pods()
    check_applications(EXPECTED_UPGRADE_APPLICATIONS)
    check_health_endpoints()
    print("PASS upgrade-content-change")


def admin_credential():
    """The admin password survives an upgrade and still logs in.

    The orchestrator compares the passport-creds admin-password before and
    after helm upgrade; here we re-check it against the pre-upgrade export
    and prove the credential works by establishing a session. Values are
    never printed, only lengths.
    """
    password = secret_value("admin-password")
    expected = os.environ.get("PASSPORT_ADMIN_PASSWORD", "")
    if not expected:
        fail("PASSPORT_ADMIN_PASSWORD not exported")
    if password != expected:
        fail("admin-password changed across the upgrade")
    ok("admin-password unchanged across upgrade (length=%d)" % len(password))
    client = login_session()
    status, _ = client.json("GET", "/user/tokens")
    if status != 200:
        fail("authenticated GET /user/tokens returned %s" % status)
    ok("admin login established a session (GET /user/tokens 200)")
    print("PASS admin-credential")


def mailpit_json(path):
    """GET a Mailpit API path and parse the JSON response.

    Raises OSError/ValueError on transport or parse failures so the poll
    loop can treat them as 'not delivered yet' within its deadline.
    """
    req = urllib.request.Request(MAILPIT_URL + path,
                                 headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def poll_mailpit_message(subject_contains, to_address=None,
                         timeout=MAILPIT_POLL_SECONDS):
    """Poll Mailpit until a matching message arrives; return its summary.

    Only IDs, subjects, and sizes are ever printed, never mail bodies.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            items = mailpit_message_items(mailpit_json("/api/v1/messages"))
            return select_mailpit_message(items, subject_contains,
                                          to_address=to_address)
        except (OSError, ValueError, urllib.error.URLError):
            pass
        if time.monotonic() >= deadline:
            fail("no Mailpit message with subject containing %r%s within %ds"
                 % (subject_contains,
                    " to %s" % to_address if to_address else "", timeout))
        time.sleep(2)


def celery_messages():
    """Service message POST -> Celery send_notification -> Mailpit email.

    The e2e-service application's client-credentials token carries the
    passport:message scope. POST /messages/ is the only allowed method
    (GET must be 405). The Message post_save signal enqueues
    send_notification; the admin user has no MessagePreference, so the
    worker sends email through the configured EMAIL_HOST (Mailpit).
    """
    key = secret_value("drycc-passport-e2e-service-key")
    secret = secret_value("drycc-passport-e2e-service-secret")
    ok("e2e-service credentials loaded from passport-creds "
       "(key length=%d, secret length=%d)" % (len(key), len(secret)))
    client = Client(PASSPORT_URL)
    status, doc = client.json("POST", "/oauth/token/", fields={
        "grant_type": "client_credentials",
        "client_id": key,
        "client_secret": secret,
        "scope": "passport:message",
    })
    if status != 200:
        fail("e2e-service client_credentials request returned %s (error=%s)"
             % (status, doc.get("error")))
    token = doc.get("access_token")
    if not token:
        fail("e2e-service token response has no access_token")
    ok("e2e-service client_credentials token issued (scope=%s)"
       % doc.get("scope"))
    auth = {"Authorization": "Bearer %s" % token}

    username = os.environ.get("PASSPORT_ADMIN_USER") or "admin"
    title = "e2e message %s" % secrets.token_hex(4)
    payload = json.dumps({
        "username": username,
        "category": "system",
        "title": title,
        "content": "e2e notification",
    }).encode("utf-8")
    status, _, body = client.request(
        "POST", "/messages/", data=payload,
        headers=dict(auth, **{"Content-Type": "application/json"}))
    if status != 201:
        fail("POST /messages/ returned %s, expected 201: %s"
             % (status, body[:200]))
    ok("POST /messages/ created the message (201, title=%s)" % title)

    status, body = client.get("/messages/", headers=auth)
    if status != 405:
        fail("GET /messages/ returned %s, expected 405 (POST-only): %s"
             % (status, body[:200]))
    ok("GET /messages/ rejected (405, POST-only service contract)")

    email = psql("select email from api_user where username = :'username'",
                 "username=%s" % username)
    if not email:
        fail("user %s has no email address" % username)
    item = poll_mailpit_message(title, to_address=email)
    ok("Mailpit received the notification (ID=%s, subject=%r, size=%s)"
       % (item["ID"], item.get("Subject"), item.get("Size")))
    full = mailpit_json("/api/v1/message/%s" % item["ID"])
    to_addresses = [a.get("Address") for a in full.get("To") or []]
    if email not in to_addresses:
        fail("notification recipients %s do not include the message user"
             % to_addresses)
    text = full.get("Text") or ""
    html = full.get("HTML") or ""
    if title not in text and title not in html:
        fail("notification body does not contain the message title")
    ok("notification addressed to the message user "
       "(text length=%d, html length=%d)" % (len(text), len(html)))
    print("PASS celery-messages")


def registration_activation():
    """Self-registration creates an inactive user, mails an activation
    link, and the link activates the account so the new credentials log in.

    The email's absolute URL uses the request Host (without the
    port-forward port), so only its path is replayed against PASSPORT_URL
    with the platform Host header.
    """
    client = Client(PASSPORT_URL)
    token = client.csrf_token("/user/registration/")
    # USERNAME_REGEX is ^[a-z][a-z0-9]{4,}$; the hex suffix keeps the name
    # unique per run and inside that alphabet.
    username = "e2e%s" % secrets.token_hex(4)
    email = "%s@example.test" % username
    password = secrets.token_urlsafe(24)
    status, headers, body = client.request(
        "POST", "/user/registration/",
        data=urllib.parse.urlencode({
            "username": username,
            "email": email,
            "password1": password,
            "password2": password,
            "csrfmiddlewaretoken": token,
        }).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    if status != 302:
        fail("registration POST returned %s, expected 302: %s"
             % (status, body[:200]))
    location = headers.get("location", "")
    if "registration/done" not in location:
        fail("registration redirect is not the done page: %s" % location)
    ok("registration accepted (302 -> %s)" % location)

    active = psql("select is_active from api_user where username = :'username'",
                  "username=%s" % username)
    if active != "f":
        fail("new user %s should be inactive pending activation, got %r"
             % (username, active))
    ok("user %s created inactive (activation email sent)" % username)

    item = poll_mailpit_message("Activate your account.", to_address=email)
    ok("Mailpit received the activation email (ID=%s, subject=%r, size=%s)"
       % (item["ID"], item.get("Subject"), item.get("Size")))
    full = mailpit_json("/api/v1/message/%s" % item["ID"])
    try:
        url = first_url(full.get("Text") or "")
    except ValueError as err:
        fail("activation email has no URL: %s" % err)
    path = urllib.parse.urlsplit(url).path
    if "/user/activate/" not in path:
        fail("activation URL path is not an activation link: %s" % path)
    status, headers, body = client.request("GET", path)
    if status != 302:
        fail("activation GET returned %s, expected 302: %s"
             % (status, body[:200]))
    location = headers.get("location", "")
    if not location.endswith("/user/activate/done/"):
        # Show the path structure with the token masked (length only).
        head, _, tail = path.rpartition("/")
        fail("activation did not succeed (redirect %s); replayed %s/<len=%d>"
             % (location, head, len(tail)))
    ok("activation link accepted (302 -> %s)" % location)

    active = psql("select is_active from api_user where username = :'username'",
                  "username=%s" % username)
    if active != "t":
        fail("user %s is still inactive after activation, got %r"
             % (username, active))
    ok("user %s activated" % username)

    fresh = Client(PASSPORT_URL)
    status, _, body = admin_login(fresh, username, password)
    if status != 302:
        fail("login with the new credentials returned %s, expected 302: %s"
             % (status, body[:200]))
    ok("new user logged in (302)")
    status, _ = fresh.json("GET", "/user/tokens")
    if status != 200:
        fail("authenticated GET /user/tokens returned %s" % status)
    ok("new user session works (GET /user/tokens 200)")
    print("PASS registration-activation")


def frontend_served():
    """GET / serves the built frontend shell and its hashed assets."""
    client = Client(PASSPORT_URL)
    status, body = client.get("/")
    if status != 200:
        fail("GET / returned %s: %s" % (status, body[:200]))
    if "<html" not in body.lower() or '<div id="app">' not in body:
        fail("GET / did not return the frontend HTML shell: %s" % body[:200])
    ok("GET / returned the HTML shell (length=%d)" % len(body))
    assets = frontend_asset_paths(body)
    if not assets:
        fail("HTML shell references no /assets/... files: %s" % body[:200])
    asset = assets[0]
    status, asset_body = client.get(asset)
    if status != 200:
        fail("GET %s returned %s: %s" % (asset, status, asset_body[:200]))
    if not asset_body.strip():
        fail("asset %s returned an empty body" % asset)
    ok("hashed asset %s served (200, length=%d)" % (asset, len(asset_body)))
    print("PASS frontend-served")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install-migrate",
                   help="assert install, migration, and seed state")
    sub.add_parser("service-token",
                   help="assert client-credentials tokens and scope rejection")
    sub.add_parser("login-pkce",
                   help="assert authorization-code + S256 PKCE login flow")
    sub.add_parser("oidc",
                   help="assert OIDC discovery, ID token, and userinfo")
    sub.add_parser("refresh-rotation",
                   help="assert refresh rotation, replay, and revocation")
    sub.add_parser("token-redaction",
                   help="assert /user/tokens never exposes raw tokens")
    sub.add_parser("rerender-idempotent",
                   help="assert health after a no-op values upgrade")
    sub.add_parser("upgrade-content-change",
                   help="assert revision Job, clean rollout, added application")
    sub.add_parser("admin-credential",
                   help="assert admin password stability and login")
    sub.add_parser("celery-messages",
                   help="assert service message POST, 405 GET, Celery email")
    sub.add_parser("registration-activation",
                   help="assert registration, activation email, and login")
    sub.add_parser("frontend-served",
                   help="assert the HTML shell and a hashed asset are served")
    strip = sub.add_parser(
        "strip-secret",
        help="utility: drop one Secret document from stdin YAML")
    strip.add_argument("name", help="metadata.name of the Secret to drop")
    args = parser.parse_args()
    if args.command == "strip-secret":
        sys.stdout.write(strip_secret_document(sys.stdin.read(), args.name))
        return
    if args.command == "install-migrate":
        cmd_install_migrate()
    elif args.command == "service-token":
        service_token()
    elif args.command == "login-pkce":
        login_pkce()
    elif args.command == "oidc":
        oidc()
    elif args.command == "refresh-rotation":
        refresh_rotation()
    elif args.command == "token-redaction":
        token_redaction()
    elif args.command == "rerender-idempotent":
        rerender_idempotent()
    elif args.command == "upgrade-content-change":
        upgrade_content_change()
    elif args.command == "admin-credential":
        admin_credential()
    elif args.command == "celery-messages":
        celery_messages()
    elif args.command == "registration-activation":
        registration_activation()
    elif args.command == "frontend-served":
        frontend_served()
    else:
        fail("unknown command: %s" % args.command)


if __name__ == "__main__":
    main()
