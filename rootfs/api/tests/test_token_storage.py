import hashlib
import json
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from oauth2_provider.models import AccessToken, RefreshToken

from api.models import Application, Message


class TokenStorageTests(TestCase):
    client_secret = 'test-client-secret'
    code_verifier = 'dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'
    code_challenge = 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM'

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='token-storage-user',
            email='token-storage-user@example.com',
            password='test-password-123',
        )

    def _create_application(self, name, grant_type='authorization-code'):
        return Application.objects.create(
            name=name,
            client_type='confidential',
            client_id='%s-client-id' % name,
            client_secret=self.client_secret,
            authorization_grant_type=grant_type,
            allowed_scopes='profile passport:message',
            redirect_uris=(
                'https://client.example/callback'
                if grant_type == 'authorization-code' else ''
            ),
            skip_authorization=True,
            user=self.user,
        )

    def _post_token(self, data):
        return self.client.post(
            '/oauth/token/',
            data=urlencode(data),
            content_type='application/x-www-form-urlencoded',
        )

    def _issue_authorization_code_tokens(self, application):
        self.client.force_login(self.user)
        authorization_response = self.client.get('/oauth/authorize/', data={
            'client_id': application.client_id,
            'redirect_uri': 'https://client.example/callback',
            'response_type': 'code',
            'scope': 'profile passport:message',
            'state': 'token-storage-state',
            'code_challenge': self.code_challenge,
            'code_challenge_method': 'S256',
        }, secure=True)
        self.assertEqual(
            authorization_response.status_code, 302, authorization_response.content,
        )
        query = parse_qs(urlsplit(authorization_response['Location']).query)
        self.assertEqual(query.get('state'), ['token-storage-state'])

        token_response = self._post_token({
            'grant_type': 'authorization_code',
            'client_id': application.client_id,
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

    def _assert_access_token_redacted(self, raw_token):
        checksum = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
        token = AccessToken.objects.get(token_checksum=checksum)
        self.assertEqual(token.token, '')
        return token

    def _assert_refresh_token_redacted(self, raw_token):
        checksum = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
        token = RefreshToken.objects.get(token_checksum=checksum, revoked=None)
        self.assertEqual(token.token, '')
        return token

    def _assert_token_pair_redacted(self, payload):
        access_token = self._assert_access_token_redacted(payload['access_token'])
        refresh_token = self._assert_refresh_token_redacted(payload['refresh_token'])
        return access_token, refresh_token

    def test_new_access_and_refresh_tokens_are_hashed_and_redacted(self):
        application = self._create_application('token-storage')

        payload = self._issue_authorization_code_tokens(application)

        access_token, refresh_token = self._assert_token_pair_redacted(payload)
        self.assertEqual(access_token.application, application)
        self.assertEqual(refresh_token.application, application)
        self.assertEqual(refresh_token.access_token, access_token)

    def test_redacted_tokens_work_for_bearer_introspection_and_refresh(self):
        application = self._create_application('token-storage-controls')
        payload = self._issue_authorization_code_tokens(application)
        self._assert_token_pair_redacted(payload)

        bearer_response = self.client.get(
            '/user/tokens/',
            HTTP_AUTHORIZATION='Bearer %s' % payload['access_token'],
        )
        self.assertEqual(bearer_response.status_code, 200, bearer_response.content)

        introspection_response = self.client.post(
            '/oauth/introspect/',
            data=urlencode({
                'token': payload['access_token'],
                'client_id': application.client_id,
                'client_secret': self.client_secret,
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(
            introspection_response.status_code, 200, introspection_response.content,
        )
        self.assertIs(introspection_response.json()['active'], True)
        self.assertEqual(
            introspection_response.json()['client_id'], application.client_id,
        )

        refresh_response = self._post_token({
            'grant_type': 'refresh_token',
            'client_id': application.client_id,
            'client_secret': self.client_secret,
            'refresh_token': payload['refresh_token'],
        })
        self.assertEqual(refresh_response.status_code, 200, refresh_response.content)
        refreshed_payload = refresh_response.json()
        self.assertTrue(refreshed_payload['access_token'])
        self.assertTrue(refreshed_payload['refresh_token'])
        self._assert_token_pair_redacted(refreshed_payload)

    def test_redacted_client_credentials_token_can_create_service_message(self):
        application = self._create_application(
            'token-storage-service', grant_type='client-credentials',
        )
        token_response = self._post_token({
            'grant_type': 'client_credentials',
            'client_id': application.client_id,
            'client_secret': self.client_secret,
            'scope': 'passport:message',
        })
        self.assertEqual(token_response.status_code, 200, token_response.content)
        raw_token = token_response.json()['access_token']
        self.assertTrue(raw_token)
        self._assert_access_token_redacted(raw_token)

        response = self.client.post(
            '/messages/',
            data=json.dumps({
                'username': self.user.username,
                'category': 'alert',
                'title': 'Redacted token service message',
                'content': 'Created with a redacted token',
                'full_content': 'Created with a redacted token',
                'severity': 'warning',
                'is_read': False,
                'action_link': '/messages',
                'action_text': 'Open',
            }),
            content_type='application/json',
            HTTP_AUTHORIZATION='Bearer %s' % raw_token,
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(
            Message.objects.filter(title='Redacted token service message').exists(),
        )
