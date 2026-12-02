from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import TestCase

from api.models import Application


class OAuthScopeTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='oauth-scope-user',
            email='oauth-scope-user@example.com',
            password='password123',
        )

    def _create_application(self, name, **overrides):
        values = {
            'name': name,
            'client_type': 'confidential',
            'client_id': '%s-client-id' % name,
            'client_secret': 'test-client-secret',
            'authorization_grant_type': 'client-credentials',
            'user': self.user,
        }
        values.update(overrides)
        return Application.objects.create(**values)

    def _request_token(self, application, scope):
        return self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'client_credentials',
                'client_id': application.client_id,
                'client_secret': 'test-client-secret',
                'scope': scope,
            }),
            content_type='application/x-www-form-urlencoded',
        )

    def test_application_defaults_to_basic_scopes(self):
        application = self._create_application('default-scopes')

        self.assertEqual(application.allowed_scopes, 'openid email profile')

    def test_blank_scopes_allow_basic_scopes(self):
        application = self._create_application('blank-basic', allowed_scopes='')

        response = self._request_token(application, 'openid email profile')

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()['scope'], 'openid email profile')

    def test_blank_scopes_cannot_acquire_service_scope(self):
        application = self._create_application('blank-service', allowed_scopes='')

        response = self._request_token(application, 'passport:message')

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'invalid_scope')

    def test_explicit_service_scope_can_acquire_token(self):
        application = self._create_application(
            'explicit-service', allowed_scopes='passport:message',
        )

        response = self._request_token(application, 'passport:message')

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()['scope'], 'passport:message')
