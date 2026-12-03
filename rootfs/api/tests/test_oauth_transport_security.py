import json
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from oauth2_provider.models import AccessToken, Grant

from api.models import Application, Message


class OAuthTransportSecurityTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='oauth-transport-user',
            email='oauth-transport-user@example.com',
            password='test-password-123',
        )
        self.client.force_login(self.user)

    def _create_application(self, name, grant_type='authorization-code', **overrides):
        values = {
            'name': name,
            'client_type': 'confidential',
            'client_id': '%s-client-id' % name,
            'client_secret': 'test-client-secret',
            'authorization_grant_type': grant_type,
            'allowed_scopes': 'openid email profile passport:message',
            'redirect_uris': 'https://client.example/callback',
            'skip_authorization': True,
            'user': self.user,
        }
        values.update(overrides)
        return Application.objects.create(**values)

    def _authorize(self, application, **overrides):
        params = {
            'client_id': application.client_id,
            'redirect_uri': 'https://client.example/callback',
            'response_type': 'code',
            'scope': 'profile',
            'state': 'expected-state',
        }
        params.update(overrides)
        return self.client.get('/oauth/authorize/', data=params, secure=True)

    def _redirect_parameters(self, response):
        redirect = urlsplit(response['Location'])
        return parse_qs(redirect.query), parse_qs(redirect.fragment)

    def _client_credentials_token(self, application):
        response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'client_credentials',
                'client_id': application.client_id,
                'client_secret': 'test-client-secret',
                'scope': 'passport:message',
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['access_token']

    def _message_data(self):
        return {
            'username': self.user.username,
            'category': 'alert',
            'title': 'Transport security test',
            'content': 'Created with a bearer token',
            'full_content': 'Created with a bearer token',
            'severity': 'warning',
            'is_read': False,
            'action_link': '/messages',
            'action_text': 'Open',
        }

    def _register_application(self, client_id, redirect_uri):
        return self.client.post('/oauth/applications/register/', data={
            'name': client_id,
            'client_id': client_id,
            'client_secret': 'registration-client-secret',
            'client_type': 'confidential',
            'authorization_grant_type': 'authorization-code',
            'redirect_uris': redirect_uri,
            'post_logout_redirect_uris': '',
            'allowed_origins': '',
            'algorithm': '',
        })

    def test_implicit_grant_is_rejected_without_issuing_a_token(self):
        application = self._create_application('implicit', grant_type='implicit')

        response = self._authorize(application, response_type='token')

        self.assertEqual(response.status_code, 302, response.content)
        query, fragment = self._redirect_parameters(response)
        self.assertEqual(query.get('error'), ['unauthorized_client'])
        self.assertNotIn('access_token', query)
        self.assertNotIn('access_token', fragment)
        self.assertEqual(AccessToken.objects.count(), 0)

    def test_plain_pkce_is_rejected_without_creating_a_grant(self):
        application = self._create_application('plain-pkce')

        response = self._authorize(
            application,
            code_challenge='a' * 43,
            code_challenge_method='plain',
        )

        self.assertEqual(response.status_code, 302, response.content)
        query, fragment = self._redirect_parameters(response)
        self.assertEqual(query.get('error'), ['invalid_request'])
        self.assertNotIn('code', query)
        self.assertNotIn('code', fragment)
        self.assertEqual(Grant.objects.count(), 0)

    def test_query_token_is_rejected_while_authorization_header_is_accepted(self):
        application = self._create_application(
            'token-transport', grant_type='client-credentials', redirect_uris='',
        )
        self.client.logout()
        access_token = self._client_credentials_token(application)
        message_data = json.dumps(self._message_data())

        query_response = self.client.post(
            '/messages/?%s' % urlencode({'access_token': access_token}),
            data=message_data,
            content_type='application/json',
        )

        self.assertEqual(query_response.status_code, 403, query_response.content)
        self.assertEqual(Message.objects.count(), 0)

        header_response = self.client.post(
            '/messages/',
            data=message_data,
            content_type='application/json',
            HTTP_AUTHORIZATION='Bearer %s' % access_token,
        )

        self.assertEqual(header_response.status_code, 201, header_response.content)
        self.assertEqual(Message.objects.count(), 1)

    def test_authorization_response_has_issuer_and_usable_code_and_state(self):
        application = self._create_application('authorization-code')
        code_verifier = 'dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'

        response = self._authorize(
            application,
            code_challenge='E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM',
            code_challenge_method='S256',
        )

        self.assertEqual(response.status_code, 302, response.content)
        query, _ = self._redirect_parameters(response)
        self.assertEqual(query.get('iss'), ['https://testserver/oauth'])
        self.assertEqual(query.get('state'), ['expected-state'])
        self.assertIn('code', query)

        token_response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'authorization_code',
                'client_id': application.client_id,
                'client_secret': 'test-client-secret',
                'redirect_uri': 'https://client.example/callback',
                'code': query['code'][0],
                'code_verifier': code_verifier,
            }),
            content_type='application/x-www-form-urlencoded',
        )

        self.assertEqual(token_response.status_code, 200, token_response.content)
        self.assertIn('access_token', token_response.json())

    def test_http_redirect_uri_is_rejected_by_application_registration(self):
        response = self._register_application(
            'http-redirect-client', 'http://client.example/callback',
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('redirect_uris', response.context['form'].errors)
        self.assertFalse(Application.objects.filter(client_id='http-redirect-client').exists())

    def test_https_redirect_uri_is_accepted_by_application_registration(self):
        response = self._register_application(
            'https-redirect-client', 'https://client.example/callback',
        )

        self.assertEqual(response.status_code, 302, response.content)
        application = Application.objects.get(client_id='https-redirect-client')
        self.assertEqual(application.redirect_uris, 'https://client.example/callback')
