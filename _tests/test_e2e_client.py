#!/usr/bin/env python3
"""Unit tests for the pure helpers and HTTP plumbing in e2e_client.py.

Standard library only. Run from the repository root:

    python3 -m unittest _tests/test_e2e_client.py -v

The Client tests talk to a loopback http.server fixture; no cluster or
external service is contacted.
"""

import base64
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


class RedactLocationTest(unittest.TestCase):
    """Failure diagnostics print redirect Locations; credential values
    (code, access_token, refresh_token, id_token) must never appear."""

    def test_code_redacted_state_preserved(self):
        location = "https://e2e.invalid/callback?code=abc123&state=xyz"
        redacted = e2e_client.redact_location(location)
        self.assertIn("code=<redacted>", redacted)
        self.assertNotIn("abc123", redacted)
        self.assertIn("state=xyz", redacted)
        self.assertTrue(
            redacted.startswith("https://e2e.invalid/callback?"), redacted)

    def test_error_redirect_preserved(self):
        location = ("https://e2e.invalid/callback?error=invalid_request"
                    "&error_description=Unsupported+code_challenge_method"
                    "&state=xyz")
        redacted = e2e_client.redact_location(location)
        self.assertIn("error=invalid_request", redacted)
        self.assertIn("state=xyz", redacted)

    def test_all_credential_params_redacted(self):
        location = ("https://e2e.invalid/callback?code=c-1&access_token=a-1"
                    "&refresh_token=r-1&id_token=i-1&state=xyz")
        redacted = e2e_client.redact_location(location)
        for value in ("c-1", "a-1", "r-1", "i-1"):
            self.assertNotIn(value, redacted)
        self.assertEqual(redacted.count("<redacted>"), 4)
        self.assertIn("state=xyz", redacted)

    def test_location_without_query_unchanged(self):
        location = "https://e2e.invalid/callback"
        self.assertEqual(e2e_client.redact_location(location), location)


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


class _LoginFixtureHandler(http.server.BaseHTTPRequestHandler):
    """Loopback stand-in for Django's login view.

    GET renders a form with a CSRF token and a hidden next; POST returns
    302 plus a session cookie for the correct password and re-renders the
    form with 200 and an error message for a wrong one.
    """

    CSRF = "csrf-login-xyz"
    NEXT = "/oauth/authorize/?client_id=e2e"
    USERNAME = "admin"
    PASSWORD = "correct-password"
    ERROR = "Please enter a correct username and password."

    def log_message(self, *args):
        pass

    def _form(self, error=""):
        markup = ('<form method="post">'
                  '<input type="hidden" name="csrfmiddlewaretoken" value="%s">'
                  '<input type="hidden" name="next" value="%s">'
                  % (self.CSRF, self.NEXT))
        if error:
            markup += '<p class="error">%s</p>' % error
        markup += ('<input type="text" name="username">'
                   '<input type="password" name="password">'
                   '</form>')
        return markup

    def _reply(self, status, body, extra_headers=()):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(payload)))
        for key, value in extra_headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.server.requests.append(("GET", self.path, dict(self.headers), ""))
        if self.path.split("?")[0] == "/user/login/":
            self._reply(200, self._form())
        else:
            self._reply(404, "not found")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        self.server.requests.append(("POST", self.path, dict(self.headers),
                                     body))
        fields = {k: v[0] for k, v in urllib.parse.parse_qs(body).items()}
        if fields.get("csrfmiddlewaretoken") != self.CSRF:
            self._reply(403, "CSRF verification failed")
            return
        if (fields.get("username") == self.USERNAME
                and fields.get("password") == self.PASSWORD):
            self._reply(302, "", extra_headers=[
                ("Location", fields.get("next") or "/"),
                ("Set-Cookie", "sessionid=session-abc; Path=/"),
            ])
        else:
            self._reply(200, self._form(error=self.ERROR))


class AdminLoginTest(unittest.TestCase):
    """admin_login must expose both outcomes without judging them: a wrong
    password re-renders the form with 200 and an error, the correct one
    redirects with 302 and establishes a session cookie."""

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0),
                                            _LoginFixtureHandler)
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

    def test_wrong_password_returns_form_with_error(self):
        status, _, body = e2e_client.admin_login(
            self.client, "admin", "wrong-password")
        self.assertEqual(status, 200)
        self.assertIn(_LoginFixtureHandler.ERROR, body)
        self.assertIn("csrfmiddlewaretoken", body)
        cookies = {c.name: c.value for c in self.client.cookie_jar}
        self.assertNotIn("sessionid", cookies)

    def test_correct_password_establishes_session(self):
        status, headers, _ = e2e_client.admin_login(
            self.client, "admin", "correct-password")
        self.assertEqual(status, 302)
        self.assertEqual(headers.get("location"), _LoginFixtureHandler.NEXT)
        cookies = {c.name: c.value for c in self.client.cookie_jar}
        self.assertEqual(cookies.get("sessionid"), "session-abc")

    def test_posts_scraped_csrf_and_next(self):
        e2e_client.admin_login(self.client, "admin", "correct-password")
        posts = [r for r in self.server.requests if r[0] == "POST"]
        self.assertEqual(len(posts), 1)
        fields = urllib.parse.parse_qs(posts[0][3])
        self.assertEqual(fields["csrfmiddlewaretoken"],
                         [_LoginFixtureHandler.CSRF])
        self.assertEqual(fields["next"], [_LoginFixtureHandler.NEXT])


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


class B64urlDecodeTest(unittest.TestCase):
    def test_decodes_unpadded_segment(self):
        # "hello" base64url-encoded without padding.
        self.assertEqual(e2e_client.b64url_decode("aGVsbG8"), b"hello")

    def test_decodes_urlsafe_alphabet(self):
        raw = bytes([0xfb, 0xff, 0xfe])
        segment = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
        self.assertEqual(e2e_client.b64url_decode(segment), raw)


class JwksKeySelectionTest(unittest.TestCase):
    """The ID token header carries a kid; the matching JWKS key must be
    selected even when the document publishes several keys."""

    JWKS = {"keys": [
        {"kty": "RSA", "kid": "old-key", "n": "AQAB", "e": "AQAB"},
        {"kty": "RSA", "kid": "current-key", "n": "sXchDaQebHnPiG0w",
         "e": "AQAB"},
        {"kty": "EC", "kid": "ec-key", "crv": "P-256"},
    ]}

    def test_selects_matching_kid(self):
        key = e2e_client.select_jwks_key(self.JWKS, "current-key")
        self.assertEqual(key["kid"], "current-key")
        self.assertEqual(key["n"], "sXchDaQebHnPiG0w")

    def test_unknown_kid_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.select_jwks_key(self.JWKS, "no-such-kid")

    def test_duplicate_kid_rejected(self):
        jwks = {"keys": [
            {"kty": "RSA", "kid": "dup", "n": "AQAB", "e": "AQAB"},
            {"kty": "RSA", "kid": "dup", "n": "sXch", "e": "AQAB"},
        ]}
        with self.assertRaises(ValueError):
            e2e_client.select_jwks_key(jwks, "dup")

    def test_missing_keys_list_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.select_jwks_key({}, "current-key")


# RFC 7515 Appendix A.2: a complete RS256 JWS with its public JWK. Used to
# prove the pow()-based verifier without any crypto dependency.
RFC7515_A2_SIGNING_INPUT = (
    "eyJhbGciOiJSUzI1NiJ9."
    "eyJpc3MiOiJqb2UiLA0KICJleHAiOjEzMDA4MTkzODAsDQogImh0dHA6Ly9leGFt"
    "cGxlLmNvbS9pc19yb290Ijp0cnVlfQ")
RFC7515_A2_SIGNATURE = (
    "cC4hiUPoj9Eetdgtv3hF80EGrhuB__dzERat0XF9g2VtQgr9PJbu3XOiZj5RZmh7"
    "AAuHIm4Bh-0Qc_lF5YKt_O8W2Fp5jujGbds9uJdbF9CUAr7t1dnZcAcQjbKBYNX4"
    "BAynRFdiuB--f_nZLgrnbyTyWzO75vRK5h6xBArLIARNPvkSjtQBMHlb1L07Qe7K"
    "0GarZRmB_eSN9383LcOLn6_dO--xi12jzDwusC-eOkHWEsqtFZESc6BfI7noOPqv"
    "hJ1phCnvWh6IeYI2w9QOYEUipUTI8np6LbgGY9Fs98rqVt5AXLIhWkWywlVmtVrB"
    "p0igcN_IoypGlUPQGe77Rw")
RFC7515_A2_N = (
    "ofgWCuLjybRlzo0tZWJjNiuSfb4p4fAkd_wWJcyQoTbji9k0l8W26mPddxHmfHQp-"
    "Vaw-4qPCJrcS2mJPMEzP1Pt0Bm4d4QlL-yRT-SFd2lZS-pCgNMsD1W_YpRPEwOWvG"
    "6b32690r2jZ47soMZo9wGzjb_7OMg0LOL-bSf63kpaSHSXndS5z5rexMdbBYUsLA9"
    "e-KXBdQOS-UTo7WTBEMa2R2CapHg665xsmtdVMTBQY4uDZlxvb3qCo5ZwKh9kG4LT"
    "6_I5IhlJH7aGhyxXFvUK-DWNmoudF8NAco9_h9iaGNj8q2ethFkMLs91kzk2PAcDT"
    "W9gb54h4FRWyuXpoQ")
RFC7515_A2_E = "AQAB"


class Rs256VerifyTest(unittest.TestCase):
    def test_rfc7515_a2_vector_verifies(self):
        self.assertTrue(e2e_client.verify_rs256(
            RFC7515_A2_SIGNING_INPUT.encode("ascii"),
            e2e_client.b64url_decode(RFC7515_A2_SIGNATURE),
            RFC7515_A2_N, RFC7515_A2_E))

    def test_tampered_signing_input_rejected(self):
        tampered = RFC7515_A2_SIGNING_INPUT[:-1] + (
            "R" if RFC7515_A2_SIGNING_INPUT[-1] != "R" else "S")
        self.assertFalse(e2e_client.verify_rs256(
            tampered.encode("ascii"),
            e2e_client.b64url_decode(RFC7515_A2_SIGNATURE),
            RFC7515_A2_N, RFC7515_A2_E))

    def test_tampered_signature_rejected(self):
        signature = bytearray(e2e_client.b64url_decode(RFC7515_A2_SIGNATURE))
        signature[-1] ^= 0x01
        self.assertFalse(e2e_client.verify_rs256(
            RFC7515_A2_SIGNING_INPUT.encode("ascii"), bytes(signature),
            RFC7515_A2_N, RFC7515_A2_E))

    def test_wrong_modulus_rejected(self):
        # A different same-length modulus must fail the full-block
        # comparison, not merely a length check.
        other_n = ("p" if RFC7515_A2_N[0] != "p" else "q") + RFC7515_A2_N[1:]
        self.assertFalse(e2e_client.verify_rs256(
            RFC7515_A2_SIGNING_INPUT.encode("ascii"),
            e2e_client.b64url_decode(RFC7515_A2_SIGNATURE),
            other_n, RFC7515_A2_E))

    def test_short_signature_rejected(self):
        self.assertFalse(e2e_client.verify_rs256(
            RFC7515_A2_SIGNING_INPUT.encode("ascii"), b"\x01\x02",
            RFC7515_A2_N, RFC7515_A2_E))


class JwtPartsTest(unittest.TestCase):
    JWS = RFC7515_A2_SIGNING_INPUT + "." + RFC7515_A2_SIGNATURE

    def test_splits_header_claims_and_signature(self):
        header, claims, signing_input, signature = e2e_client.jwt_parts(self.JWS)
        self.assertEqual(header, {"alg": "RS256"})
        self.assertEqual(claims["iss"], "joe")
        self.assertEqual(claims["exp"], 1300819380)
        self.assertEqual(signing_input,
                         RFC7515_A2_SIGNING_INPUT.encode("ascii"))
        self.assertEqual(signature,
                         e2e_client.b64url_decode(RFC7515_A2_SIGNATURE))

    def test_malformed_token_rejected(self):
        for bad in ("", "a.b", "a.b.c.d"):
            with self.assertRaises(ValueError):
                e2e_client.jwt_parts(bad)


class TokenListTest(unittest.TestCase):
    """GET /user/tokens must expose exactly the redacted serializer keys."""

    ITEM = {
        "id": 42,
        "application": "e2e",
        "expires": "2027-01-01T00:00:00Z",
        "scope": "openid profile email",
        "created": "2026-12-05T00:00:00Z",
        "updated": "2026-12-05T00:00:00Z",
    }

    def test_exact_key_set_constant(self):
        self.assertEqual(e2e_client.TOKEN_LIST_KEYS,
                         {"id", "application", "expires", "scope",
                          "created", "updated"})

    def test_redacted_item_accepted(self):
        e2e_client.check_token_item_keys(self.ITEM)

    def test_raw_token_field_rejected(self):
        item = dict(self.ITEM, token="raw-token-value")
        with self.assertRaises(ValueError):
            e2e_client.check_token_item_keys(item)

    def test_missing_field_rejected(self):
        item = {k: v for k, v in self.ITEM.items() if k != "scope"}
        with self.assertRaises(ValueError):
            e2e_client.check_token_item_keys(item)

    def test_paginated_results_extracted(self):
        doc = {"count": 1, "next": None, "previous": None,
               "results": [self.ITEM]}
        self.assertEqual(e2e_client.token_list_items(doc), [self.ITEM])

    def test_bare_list_extracted(self):
        self.assertEqual(e2e_client.token_list_items([self.ITEM]),
                         [self.ITEM])

    def test_other_shapes_rejected(self):
        for bad in ({"error": "nope"}, {"results": "not-a-list"}, "text", 7):
            with self.assertRaises(ValueError):
                e2e_client.token_list_items(bad)


class StripSecretDocumentTest(unittest.TestCase):
    """The chart regenerates passport-creds random keys on every render, so
    the re-render diff must drop exactly that Secret document and keep all
    other documents byte-for-byte."""

    CREDS = ("apiVersion: v1\n"
             "kind: Secret\n"
             "metadata:\n"
             "  name: passport-creds\n"
             "data:\n"
             "  oidc-rsa-private-key: cmFuZG9t\n")
    CONFIG = ("apiVersion: v1\n"
              "kind: ConfigMap\n"
              "metadata:\n"
              "  name: passport-config\n"
              "data:\n"
              "  key: value\n")
    OTHER_SECRET = ("apiVersion: v1\n"
                    "kind: Secret\n"
                    "metadata:\n"
                    "  name: other-creds\n"
                    "data:\n"
                    "  key: dmFsdWU=\n")

    def test_drops_only_the_named_secret(self):
        manifest = "---\n" + self.CONFIG + "---\n" + self.CREDS \
            + "---\n" + self.OTHER_SECRET
        stripped = e2e_client.strip_secret_document(manifest, "passport-creds")
        self.assertNotIn("passport-creds", stripped)
        self.assertIn("name: passport-config", stripped)
        self.assertIn("name: other-creds", stripped)
        self.assertIn("key: value", stripped)

    def test_same_name_non_secret_kept(self):
        manifest = "---\n" + self.CONFIG.replace("passport-config",
                                                 "passport-creds")
        stripped = e2e_client.strip_secret_document(manifest, "passport-creds")
        self.assertIn("kind: ConfigMap", stripped)
        self.assertIn("name: passport-creds", stripped)

    def test_empty_input_yields_empty_output(self):
        self.assertEqual(e2e_client.strip_secret_document("", "passport-creds"),
                         "")

    def test_manifest_without_the_secret_unchanged(self):
        manifest = "---\n" + self.CONFIG
        self.assertEqual(
            e2e_client.strip_secret_document(manifest, "passport-creds"),
            manifest)


class UpgradeJobSelectionTest(unittest.TestCase):
    """The upgrade Job carries a .Release.Revision suffix; the latest Job
    must be picked numerically, never lexicographically."""

    @staticmethod
    def _job(name):
        return {"metadata": {"name": name}, "status": {}}

    def test_picks_highest_numeric_revision(self):
        items = [self._job("drycc-passport-job-upgrade-9"),
                 self._job("drycc-passport-job-upgrade-10"),
                 self._job("drycc-passport-job-upgrade-2")]
        latest = e2e_client.select_latest_upgrade_job(items)
        self.assertEqual(latest["metadata"]["name"],
                         "drycc-passport-job-upgrade-10")

    def test_revision_parsed_from_suffix(self):
        self.assertEqual(
            e2e_client.upgrade_job_revision(
                self._job("drycc-passport-job-upgrade-12")), 12)

    def test_empty_list_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.select_latest_upgrade_job([])

    def test_name_without_revision_rejected(self):
        with self.assertRaises(ValueError):
            e2e_client.select_latest_upgrade_job(
                [self._job("drycc-passport-job-upgrade")])


class MailpitMessagesTest(unittest.TestCase):
    """Mailpit GET /api/v1/messages returns {"total", "unread", "messages":
    [...]} with the newest message first; the mail scenarios select a
    message by subject (and optionally recipient) from that listing."""

    DOC = {
        "total": 2,
        "unread": 2,
        "tags": [],
        "messages": [
            {"ID": "new-id", "Subject": "[System] e2e message", "Size": 900,
             "From": {"Name": "", "Address": "e2e@example.test"},
             "To": [{"Name": "", "Address": "admin@email.com"}]},
            {"ID": "old-id", "Subject": "Activate your account.", "Size": 500,
             "From": {"Name": "", "Address": "e2e@example.test"},
             "To": [{"Name": "", "Address": "e2euser@example.test"}]},
        ],
        "messages_count": 2,
        "start": 0,
    }

    def test_extracts_message_summaries(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        self.assertEqual([m["ID"] for m in items], ["new-id", "old-id"])

    def test_newest_first_order_preserved(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        self.assertEqual(items[0]["Subject"], "[System] e2e message")

    def test_empty_messages_list_accepted(self):
        doc = {"total": 0, "unread": 0, "messages": [], "messages_count": 0}
        self.assertEqual(e2e_client.mailpit_message_items(doc), [])

    def test_other_shapes_rejected(self):
        for bad in ({}, {"messages": "not-a-list"}, {"error": "nope"},
                    [], "text", 7):
            with self.assertRaises(ValueError):
                e2e_client.mailpit_message_items(bad)

    def test_item_without_id_rejected(self):
        doc = {"messages": [{"Subject": "no id"}]}
        with self.assertRaises(ValueError):
            e2e_client.mailpit_message_items(doc)

    def test_select_by_subject(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        item = e2e_client.select_mailpit_message(items, "e2e message")
        self.assertEqual(item["ID"], "new-id")

    def test_select_by_subject_and_recipient(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        item = e2e_client.select_mailpit_message(
            items, "Activate your account.",
            to_address="e2euser@example.test")
        self.assertEqual(item["ID"], "old-id")

    def test_select_recipient_mismatch_rejected(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        with self.assertRaises(ValueError):
            e2e_client.select_mailpit_message(
                items, "Activate your account.",
                to_address="someone-else@example.test")

    def test_select_no_match_rejected(self):
        items = e2e_client.mailpit_message_items(self.DOC)
        with self.assertRaises(ValueError):
            e2e_client.select_mailpit_message(items, "no such subject")


class FirstUrlTest(unittest.TestCase):
    """The activation email carries its link on a line of its own; the
    scenario replays the URL path against the port-forward, so extraction
    must be exact and must fail loudly when no URL exists."""

    def test_activation_link_on_own_line(self):
        text = ("Hi e2euser,\n\n"
                "Please click on the link below to confirm your registration:"
                "\n\nhttp://drycc.example.test/user/activate/MQ/abc-123/\n")
        self.assertEqual(
            e2e_client.first_url(text),
            "http://drycc.example.test/user/activate/MQ/abc-123/")

    def test_first_of_multiple_urls(self):
        text = ("visit https://a.example.test/first then "
                "https://b.example.test/second")
        self.assertEqual(e2e_client.first_url(text),
                         "https://a.example.test/first")

    def test_trailing_sentence_punctuation_stripped(self):
        text = "Confirm at http://drycc.example.test/user/activate/MQ/tok/."
        self.assertEqual(
            e2e_client.first_url(text),
            "http://drycc.example.test/user/activate/MQ/tok/")

    def test_no_url_rejected(self):
        for bad in ("", "no links here", None):
            with self.assertRaises(ValueError):
                e2e_client.first_url(bad)


class FrontendAssetPathsTest(unittest.TestCase):
    """The built index.html shell references hashed /assets/... files; the
    frontend scenario fetches one of them through the same Host header."""

    SHELL = ('<!doctype html><html><head>'
             '<script type="module" crossorigin '
             'src="/assets/index-Bx7k2pQa.js"></script>'
             '<link rel="stylesheet" crossorigin '
             'href="/assets/index-D9rLm3xY.css">'
             '</head><body><div id="app"></div></body></html>')

    def test_extracts_hashed_assets(self):
        self.assertEqual(e2e_client.frontend_asset_paths(self.SHELL),
                         ["/assets/index-Bx7k2pQa.js",
                          "/assets/index-D9rLm3xY.css"])

    def test_ignores_non_asset_references(self):
        markup = ('<script src="/src/main.ts"></script>'
                  '<a href="https://example.test/page">x</a>'
                  '<img src="/logo.png">')
        self.assertEqual(e2e_client.frontend_asset_paths(markup), [])

    def test_empty_shell_yields_empty_list(self):
        self.assertEqual(e2e_client.frontend_asset_paths(""), [])


if __name__ == "__main__":
    unittest.main()
