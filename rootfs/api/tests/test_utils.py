import socket
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from social_django.models import UserSocialAuth
from rest_framework.exceptions import ValidationError

from api.models import Message
from api.utils import (
    get_local_host,
    get_oauth_callback,
    get_user_socials,
    send_activation_email,
    send_email_notification,
    send_webhook_notification,
    timestamp2datetime,
    validate_reserved_names,
    validate_webhook_url,
)

User = get_user_model()


def dns_result(address):
    if ':' in address:
        return (socket.AF_INET6, socket.SOCK_STREAM, 6, '', (address, 443, 0, 0))
    return (socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))


def http_response(status_code, url):
    response = requests.Response()
    response.status_code = status_code
    response.url = url
    response._content = b''
    return response


class WebhookURLValidationTestCase(SimpleTestCase):
    def test_validate_webhook_url_rejects_non_global_literal_ips(self):
        urls = (
            'http://127.0.0.1/webhook',
            'http://10.0.0.1/webhook',
            'http://169.254.169.254/webhook',
            'http://[::1]/webhook',
            'http://[fe80::1]/webhook',
        )

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(ValidationError):
                    validate_webhook_url(url)

    @patch('socket.getaddrinfo')
    def test_validate_webhook_url_rejects_mixed_public_and_private_dns(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = [
            dns_result('8.8.8.8'),
            dns_result('10.0.0.1'),
        ]

        with self.assertRaises(ValidationError):
            validate_webhook_url('https://public.example.com/webhook')

    @patch('socket.getaddrinfo')
    def test_validate_webhook_url_rejects_invalid_scheme_userinfo_and_missing_host(
        self, mock_getaddrinfo
    ):
        urls = (
            'ftp://public.example.com/webhook',
            'https://user:secret@public.example.com/webhook',
            'https:///webhook',
        )

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(ValidationError):
                    validate_webhook_url(url)
        mock_getaddrinfo.assert_not_called()

    @patch('socket.getaddrinfo')
    def test_validate_webhook_url_rejects_dns_resolution_failure(self, mock_getaddrinfo):
        mock_getaddrinfo.side_effect = socket.gaierror(socket.EAI_NONAME, 'not found')

        with self.assertRaises(ValidationError):
            validate_webhook_url('https://missing.example.com/webhook')

    @patch('socket.getaddrinfo')
    def test_validate_webhook_url_rejects_empty_dns_results(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = []

        with self.assertRaises(ValidationError):
            validate_webhook_url('https://empty.example.com/webhook')

    @patch('socket.getaddrinfo')
    def test_validate_webhook_url_accepts_public_dns(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = [
            dns_result('8.8.8.8'),
            dns_result('2606:4700:4700::1111'),
        ]
        url = 'https://public.example.com:8443/webhook?token=keep'

        self.assertEqual(validate_webhook_url(url), url)


class UtilsTestCase(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create_user(
            username='util-user',
            email='util@example.com',
            password='password123',
        )
        self.message = Message.objects.create(
            user=self.user,
            category='security',
            title='Utility message',
            content='Utility content',
            full_content='Utility content full',
            severity='warning',
        )

    def test_timestamp2datetime(self):
        dt = timestamp2datetime(0)
        self.assertEqual(dt.year, 1970)

    def test_account_tokens_are_invalidated_by_password_change(self):
        from api.utils import activation_token_generator, account_update_token_generator

        generators = (activation_token_generator, account_update_token_generator)
        tokens = [generator.make_token(self.user) for generator in generators]
        self.user.set_password('new-password123')
        self.user.save()

        for generator, token in zip(generators, tokens):
            self.assertFalse(generator.check_token(self.user, token))

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    def test_get_local_host(self):
        request = self.factory.get('/user/info', secure=True, HTTP_HOST='example.com')
        self.assertEqual(get_local_host(request), 'https://example.com')

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    @override_settings(SOCIAL_AUTH_LOGIN_CALLBACK_URL='/oauth/callback')
    def test_get_oauth_callback(self):
        request = self.factory.get('/user/login', secure=True, HTTP_HOST='example.com')
        callback = get_oauth_callback(request, 'linked', 'feishu')
        self.assertEqual(
            callback,
            'https://example.com/oauth/callback?status=linked&provider=feishu'
        )

    @override_settings(RESERVED_NAME_PATTERNS=[r'^admin$', r'^root$'])
    def test_validate_reserved_names_rejects_reserved(self):
        with self.assertRaises(ValidationError):
            validate_reserved_names('admin')

    @override_settings(RESERVED_NAME_PATTERNS=[r'^admin$', r'^root$'])
    def test_validate_reserved_names_accepts_normal_name(self):
        validate_reserved_names('normal-user')

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    @override_settings(EMAIL_HOST='smtp.example.com')
    @patch('api.utils.render_to_string', return_value='rendered body')
    def test_send_activation_email(self, mock_render):
        request = self.factory.get('/user/registration', secure=True, HTTP_HOST='example.com')
        with patch.object(self.user, 'email_user') as mock_email_user:
            send_activation_email(request, self.user)

        mock_render.assert_called_once()
        mock_email_user.assert_called_once()

    @override_settings(EMAIL_HOST='smtp.example.com')
    @patch('api.utils.render_to_string', return_value='<b>Hello</b>')
    def test_send_email_notification(self, mock_render):
        with patch.object(self.user, 'email_user') as mock_email_user:
            send_email_notification(self.message)

        mock_render.assert_called_once()
        mock_email_user.assert_called_once()

    @patch('socket.getaddrinfo')
    @patch('api.utils.requests.Session.send', autospec=True)
    def test_send_webhook_notification_disables_environment_and_redirects(
        self, mock_send, mock_getaddrinfo
    ):
        url = 'https://public.example.com/webhook'
        mock_getaddrinfo.return_value = [dns_result('8.8.8.8')]
        mock_send.return_value = http_response(200, url)

        send_webhook_notification(self.message, url)

        mock_send.assert_called_once()
        session, request = mock_send.call_args.args
        self.assertIsInstance(session, requests.Session)
        self.assertFalse(session.trust_env)
        self.assertEqual(request.method, 'POST')
        self.assertEqual(request.url, url)
        self.assertEqual(mock_send.call_args.kwargs['timeout'], 10)
        self.assertFalse(mock_send.call_args.kwargs['allow_redirects'])

    @patch('socket.getaddrinfo')
    @patch('api.utils.requests.Session.send', autospec=True)
    def test_send_webhook_notification_rejects_redirect_response(
        self, mock_send, mock_getaddrinfo
    ):
        url = 'https://public.example.com/webhook'
        mock_getaddrinfo.return_value = [dns_result('8.8.8.8')]
        mock_send.return_value = http_response(302, url)

        with self.assertRaises(requests.HTTPError):
            send_webhook_notification(self.message, url)

    @patch('api.utils.requests.Session.send', autospec=True)
    def test_send_webhook_notification_revalidates_stored_private_url(self, mock_send):
        with self.assertRaises(ValidationError):
            send_webhook_notification(self.message, 'http://127.0.0.1/webhook')

        mock_send.assert_not_called()

    @patch('socket.getaddrinfo')
    @patch('api.utils.requests.Session.send', autospec=True)
    def test_send_webhook_notification_logs_only_hostname(
        self, mock_send, mock_getaddrinfo
    ):
        url = 'https://public.example.com/private/webhook?token=super-secret'
        mock_getaddrinfo.return_value = [dns_result('8.8.8.8')]
        mock_send.return_value = http_response(200, url)

        with self.assertLogs('api.utils', level='INFO') as logs:
            send_webhook_notification(self.message, url)

        self.assertEqual(
            logs.output,
            [
                'INFO:api.utils:Webhook notification sent for message '
                f'{self.message.id} to public.example.com'
            ],
        )
        self.assertNotIn('super-secret', ''.join(logs.output))
        self.assertNotIn('/private/webhook', ''.join(logs.output))

    @patch('api.apps_extra.social_core.backends.__all__', new=[])
    def test_get_user_socials_without_backend_metadata(self):
        UserSocialAuth.objects.create(
            user=self.user,
            provider='feishu',
            uid='uid-1',
            extra_data={'email': 'social@example.com'},
        )

        results = get_user_socials(self.user)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['email'], 'social@example.com')
