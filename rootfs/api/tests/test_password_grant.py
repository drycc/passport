import json
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import TestCase
from oauth2_provider.models import AccessToken

from api.models import Application


class PasswordGrantTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='password-grant-user',
            email='password-grant-user@example.com',
            password='test-password-123',
        )

    def _create_application(self, grant_type):
        return Application.objects.create(
            name='%s-application' % grant_type,
            client_type='confidential',
            client_id='%s-client-id' % grant_type,
            client_secret='test-client-secret',
            authorization_grant_type=grant_type,
            allowed_scopes='openid email profile passport:message',
            user=self.user,
        )

    def _post_token(self, data):
        return self.client.post(
            '/oauth/token/',
            data=urlencode(data),
            content_type='application/x-www-form-urlencoded',
        )

    def _request_password_token(self, application):
        return self._post_token({
            'grant_type': 'password',
            'username': self.user.username,
            'password': 'test-password-123',
            'client_id': application.client_id,
            'client_secret': 'test-client-secret',
            'scope': 'openid',
        })

    def _assert_password_grant_rejected(self, grant_type):
        application = self._create_application(grant_type)

        response = self._request_password_token(application)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()['error'], 'unauthorized_client')
        self.assertEqual(AccessToken.objects.count(), 0)

    def test_password_application_cannot_use_password_grant(self):
        self._assert_password_grant_rejected('password')

    def test_internal_application_cannot_use_password_grant(self):
        self._assert_password_grant_rejected('internal')

    def test_metadata_does_not_advertise_password_grant(self):
        response = self.client.get('/oauth/.well-known/oauth-authorization-server')

        self.assertEqual(response.status_code, 200, response.content)
        grant_types = response.json()['grant_types_supported']
        self.assertNotIn('password', grant_types)
        self.assertIn('authorization_code', grant_types)
        self.assertIn('client_credentials', grant_types)

    def test_client_credentials_service_message_creation_is_preserved(self):
        application = self._create_application('client-credentials')
        token_response = self._post_token({
            'grant_type': 'client_credentials',
            'client_id': application.client_id,
            'client_secret': 'test-client-secret',
            'scope': 'passport:message',
        })
        self.assertEqual(token_response.status_code, 200, token_response.content)

        response = self.client.post(
            '/messages/',
            data=json.dumps({
                'username': self.user.username,
                'category': 'alert',
                'title': 'Service message',
                'content': 'Created with client credentials',
                'full_content': 'Created with client credentials',
                'severity': 'warning',
                'is_read': False,
                'action_link': '/messages',
                'action_text': 'Open',
            }),
            content_type='application/json',
            HTTP_AUTHORIZATION='Bearer %s' % token_response.json()['access_token'],
        )

        self.assertEqual(response.status_code, 201, response.content)
