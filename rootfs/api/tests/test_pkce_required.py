import hashlib
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from oauth2_provider.models import Grant, RefreshToken

from api.models import Application


class AuthorizationCodeFlowMixin:
    client_secret = 'test-client-secret'
    # RFC 7636 appendix B verifier and its independently specified S256 challenge.
    code_verifier = 'dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'
    code_challenge = 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM'

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='oauth-flow-user',
            email='oauth-flow-user@example.com',
            password='test-password-123',
        )
        self.application = Application.objects.create(
            name='oauth-flow-application',
            client_type='confidential',
            client_id='oauth-flow-client-id',
            client_secret=self.client_secret,
            authorization_grant_type='authorization-code',
            allowed_scopes='profile',
            redirect_uris='https://client.example/callback',
            skip_authorization=True,
            user=self.user,
        )

    def _authorize(self, **overrides):
        params = {
            'client_id': self.application.client_id,
            'redirect_uri': 'https://client.example/callback',
            'response_type': 'code',
            'scope': 'profile',
            'state': 'expected-state',
        }
        params.update(overrides)
        self.client.force_login(self.user)
        return self.client.get('/oauth/authorize/', data=params, secure=True)

    def _post_token(self, data):
        return self.client.post(
            '/oauth/token/',
            data=urlencode(data),
            content_type='application/x-www-form-urlencoded',
        )

    def _issue_authorization_code_tokens(self):
        authorization_response = self._authorize(
            code_challenge=self.code_challenge,
            code_challenge_method='S256',
        )
        self.assertEqual(
            authorization_response.status_code, 302, authorization_response.content,
        )
        query = parse_qs(urlsplit(authorization_response['Location']).query)
        self.assertEqual(query.get('state'), ['expected-state'])
        self.assertIn('code', query)

        token_response = self._post_token({
            'grant_type': 'authorization_code',
            'client_id': self.application.client_id,
            'client_secret': self.client_secret,
            'redirect_uri': 'https://client.example/callback',
            'code': query['code'][0],
            'code_verifier': self.code_verifier,
        })
        self.client.logout()
        self.assertEqual(token_response.status_code, 200, token_response.content)
        payload = token_response.json()
        self.assertTrue(payload['access_token'])
        self.assertTrue(payload['refresh_token'])
        return payload

    def _refresh(self, refresh_token):
        return self._post_token({
            'grant_type': 'refresh_token',
            'client_id': self.application.client_id,
            'client_secret': self.client_secret,
            'refresh_token': refresh_token,
        })

    def _refresh_token_record(self, raw_token):
        checksum = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
        return RefreshToken.objects.get(token_checksum=checksum)

    def _assert_access_token_works(self, access_token):
        response = self.client.get(
            '/user/tokens/',
            HTTP_AUTHORIZATION='Bearer %s' % access_token,
        )
        self.assertEqual(response.status_code, 200, response.content)


class PKCERequiredTests(AuthorizationCodeFlowMixin, TestCase):

    def test_missing_code_challenge_is_rejected_without_creating_a_grant(self):
        response = self._authorize()

        self.assertEqual(response.status_code, 302, response.content)
        query = parse_qs(urlsplit(response['Location']).query)
        self.assertEqual(query.get('error'), ['invalid_request'])
        self.assertNotIn('code', query)
        self.assertEqual(Grant.objects.count(), 0)

    def test_plain_code_challenge_is_rejected_without_creating_a_grant(self):
        response = self._authorize(
            code_challenge=self.code_verifier,
            code_challenge_method='plain',
        )

        self.assertEqual(response.status_code, 302, response.content)
        query = parse_qs(urlsplit(response['Location']).query)
        self.assertEqual(query.get('error'), ['invalid_request'])
        self.assertNotIn('code', query)
        self.assertEqual(Grant.objects.count(), 0)

    def test_s256_authorization_code_round_trip_issues_working_tokens(self):
        payload = self._issue_authorization_code_tokens()

        self._assert_access_token_works(payload['access_token'])
        refresh_response = self._refresh(payload['refresh_token'])

        self.assertEqual(refresh_response.status_code, 200, refresh_response.content)
        refreshed_payload = refresh_response.json()
        self.assertTrue(refreshed_payload['access_token'])
        self.assertTrue(refreshed_payload['refresh_token'])
        self._assert_access_token_works(refreshed_payload['access_token'])
