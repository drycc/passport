#!/usr/bin/env python3
"""Unit tests for the pure helpers and HTTP plumbing in e2e_client.py.

Standard library only. Run from the repository root:

    python3 -m unittest _tests/test_e2e_client.py -v

The Client tests talk to a loopback http.server fixture; no cluster or
external service is contacted.
"""

import http.cookiejar
import http.server
import json
import os
import sys
import threading
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import e2e_client  # noqa: E402


class PkceChallengeTest(unittest.TestCase):
    def test_rfc7636_appendix_b_vector(self):
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        self.assertEqual(e2e_client.pkce_challenge(verifier), challenge)

    def test_challenge_is_unpadded_base64url(self):
        challenge = e2e_client.pkce_challenge("another-verifier-value")
        self.assertNotIn("=", challenge)
        self.assertNotIn("+", challenge)
        self.assertNotIn("/", challenge)


class AuthorizeUrlTest(unittest.TestCase):
    def setUp(self):
        self.verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        self.challenge = e2e_client.pkce_challenge(self.verifier)
        self.url = e2e_client.authorize_url(
            "http://127.0.0.1:18080", "e2e-client-id",
            "https://e2e.invalid/callback", "openid profile email",
            "state-123", self.challenge)

    def test_required_parameters(self):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.url).query)
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["code_challenge"], [self.challenge])
        self.assertEqual(query["client_id"], ["e2e-client-id"])
        self.assertEqual(query["redirect_uri"],
                         ["https://e2e.invalid/callback"])
        self.assertEqual(query["scope"], ["openid profile email"])
        self.assertEqual(query["state"], ["state-123"])

    def test_authorize_path(self):
        self.assertTrue(
            self.url.startswith("http://127.0.0.1:18080/oauth/authorize/?"),
            self.url)

    def test_verifier_never_in_url(self):
        self.assertNotIn("code_verifier", self.url)
        self.assertNotIn(self.verifier, self.url)

    def test_plain_method_rejected(self):
        # The test deployment sets PKCE_REQUIRED and
        # COMPLIANT_BCP_RFC9700_PKCE_METHOD, so only S256 is usable.
        with self.assertRaises(ValueError):
            e2e_client.authorize_url(
                "http://127.0.0.1:18080", "e2e-client-id",
                "https://e2e.invalid/callback", "openid profile email",
                "state-123", self.challenge, method="plain")

    def test_nonce_included_when_provided(self):
        url = e2e_client.authorize_url(
            "http://127.0.0.1:18080", "e2e-client-id",
            "https://e2e.invalid/callback", "openid profile email",
            "state-123", self.challenge, nonce="nonce-abc")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertEqual(query["nonce"], ["nonce-abc"])


class ExtractCodeTest(unittest.TestCase):
    def test_extracts_code_parameter(self):
        location = "https://e2e.invalid/callback?code=abc123&state=state-123"
        self.assertEqual(
            e2e_client.extract_code_from_location(location), "abc123")

    def test_missing_code_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.extract_code_from_location(
                "https://e2e.invalid/callback?state=state-123")

    def test_empty_code_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.extract_code_from_location(
                "https://e2e.invalid/callback?code=&state=state-123")

    def test_error_redirect_rejected(self):
        # An error redirect (e.g. plain PKCE rejected by the server) must
        # never be mistaken for a successful authorization.
        with self.assertRaises(ValueError):
            e2e_client.extract_code_from_location(
                "https://e2e.invalid/callback?error=invalid_request"
                "&error_description=Unsupported+code_challenge_method"
                "&state=state-123")


class ParseHiddenFormTest(unittest.TestCase):
    """The authorization consent form posts its hidden fields back to
    /oauth/authorize/; parse_hidden_form must recover every one of them."""

    AUTHORIZE_FORM = """<html><body>
    <form id="authorizationForm" method="post">
      <input type="hidden" name="csrfmiddlewaretoken" value="csrf-xyz">
      <input type="hidden" name="redirect_uri"
             value="https://e2e.invalid/callback">
      <input type="hidden" name="scope" value="openid profile email">
      <input type="hidden" name="nonce" value="">
      <input type="hidden" name="client_id" value="e2e-client-id">
      <input type="hidden" name="state" value="state-123">
      <input type="hidden" name="response_type" value="code">
      <input type="hidden" name="code_challenge"
             value="E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM">
      <input type="hidden" name="code_challenge_method" value="S256">
      <input type="hidden" name="claims" value="">
      <input type="hidden" name="resource" value="">
      <input type="submit" name="allow" value="Authorize">
    </form></body></html>"""

    def test_extracts_authorization_fields(self):
        fields = e2e_client.parse_hidden_form(self.AUTHORIZE_FORM)
        self.assertEqual(fields["csrfmiddlewaretoken"], "csrf-xyz")
        self.assertEqual(fields["client_id"], "e2e-client-id")
        self.assertEqual(fields["response_type"], "code")
        self.assertEqual(fields["state"], "state-123")
        self.assertEqual(fields["code_challenge"],
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
        self.assertEqual(fields["code_challenge_method"], "S256")

    def test_extracts_remaining_hidden_fields(self):
        fields = e2e_client.parse_hidden_form(self.AUTHORIZE_FORM)
        self.assertEqual(fields["redirect_uri"],
                         "https://e2e.invalid/callback")
        self.assertEqual(fields["scope"], "openid profile email")
        self.assertEqual(fields["nonce"], "")
        self.assertEqual(fields["claims"], "")
        self.assertEqual(fields["resource"], "")

    def test_submit_button_not_captured(self):
        fields = e2e_client.parse_hidden_form(self.AUTHORIZE_FORM)
        self.assertNotIn("allow", fields)


class HiddenInputsTest(unittest.TestCase):
    FORM = """<html><body><form method="post">
      <input type="hidden" name="csrfmiddlewaretoken" value="tok123">
      <input type="text" name="username" value="not-hidden">
      <input type='hidden' name='next' value='/oauth/authorize/'>
      <input type="hidden" name="empty">
    </form></body></html>"""

    def test_extracts_hidden_fields_only(self):
        self.assertEqual(e2e_client.hidden_inputs(self.FORM), {
            "csrfmiddlewaretoken": "tok123",
            "next": "/oauth/authorize/",
            "empty": "",
        })

    def test_no_inputs_yields_empty_dict(self):
        self.assertEqual(e2e_client.hidden_inputs("<p>no form</p>"), {})


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    """Loopback fixture recording requests for header/body assertions."""

    def log_message(self, *args):
        pass

    def _record(self, method, body=""):
        self.server.requests.append(
            (method, self.path, dict(self.headers), body))

    def _reply(self, status, body, content_type="application/json",
               extra_headers=()):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in extra_headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._record("GET")
        if self.path == "/form":
            self._reply(
                200,
                '<form><input type="hidden" name="csrfmiddlewaretoken"'
                ' value="csrf-abc"></form>',
                content_type="text/html",
                extra_headers=[("Set-Cookie", "sessionid=cookie-1; Path=/")])
        elif self.path == "/redirect":
            self._reply(
                302, "",
                extra_headers=[("Location",
                                "https://e2e.invalid/callback"
                                "?code=code-xyz&state=s")])
        elif self.path == "/json":
            self._reply(200, '{"access_token": "t", '
                             '"scope": "controller:hook"}')
        elif self.path == "/echo-cookie":
            self._reply(200, json.dumps(
                {"cookie": self.headers.get("Cookie", "")}))
        else:
            self._reply(404, '{"error": "not found"}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self._record("POST", self.rfile.read(length).decode("utf-8"))
        self._reply(200, '{"ok": true}')


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), _FixtureHandler)
        cls.server.requests = []
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        del self.server.requests[:]
        self.client = e2e_client.Client(self.base)

    def test_sends_host_and_user_agent_headers(self):
        status, _ = self.client.get("/json")
        self.assertEqual(status, 200)
        _, _, headers, _ = self.server.requests[-1]
        self.assertEqual(headers.get("Host"), e2e_client.HOST_HEADER)
        self.assertTrue(headers.get("User-Agent"))

    def test_owns_cookie_jar_and_persists_cookies(self):
        self.assertIsInstance(self.client.cookie_jar,
                              http.cookiejar.CookieJar)
        self.client.get("/form")
        status, body = self.client.get("/echo-cookie")
        self.assertEqual(status, 200)
        self.assertIn("sessionid=cookie-1", body)

    def test_redirect_is_not_followed(self):
        status, headers, _ = self.client.request("GET", "/redirect")
        self.assertEqual(status, 302)
        self.assertIn("code=code-xyz", headers["location"])
        self.assertEqual(len(self.server.requests), 1)

    def test_csrf_token_scrapes_hidden_input(self):
        self.assertEqual(self.client.csrf_token("/form"), "csrf-abc")

    def test_post_form_urlencodes_fields(self):
        status, _ = self.client.post_form(
            "/oauth/token/",
            {"grant_type": "client_credentials", "scope": "openid profile"})
        self.assertEqual(status, 200)
        method, path, headers, data = self.server.requests[-1]
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/oauth/token/")
        self.assertEqual(headers.get("Content-Type"),
                         "application/x-www-form-urlencoded")
        self.assertEqual(urllib.parse.parse_qs(data), {
            "grant_type": ["client_credentials"],
            "scope": ["openid profile"],
        })

    def test_json_parses_response_body(self):
        status, doc = self.client.json("GET", "/json")
        self.assertEqual(status, 200)
        self.assertEqual(doc["scope"], "controller:hook")

    def test_json_posts_form_fields(self):
        status, doc = self.client.json(
            "POST", "/oauth/token/", fields={"grant_type": "client_credentials"})
        self.assertEqual(status, 200)
        self.assertTrue(doc["ok"])
        method, _, _, data = self.server.requests[-1]
        self.assertEqual(method, "POST")
        self.assertEqual(urllib.parse.parse_qs(data),
                         {"grant_type": ["client_credentials"]})


if __name__ == "__main__":
    unittest.main()
