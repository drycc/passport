import importlib
import os
from contextlib import contextmanager
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from api.settings import production


@contextmanager
def isolated_production_settings(**environment):
    try:
        with patch.dict(os.environ, environment, clear=True):
            importlib.reload(production)
            yield production
    finally:
        importlib.reload(production)


class ProductionSettingsTests(SimpleTestCase):

    def test_platform_domain_configures_leading_dot_allowed_host(self):
        with isolated_production_settings(PLATFORM_DOMAIN='example.com') as settings:
            self.assertEqual(settings.ALLOWED_HOSTS, ['.example.com'])

    def test_local_hosts_are_used_without_platform_domain(self):
        with isolated_production_settings() as settings:
            self.assertEqual(
                settings.ALLOWED_HOSTS,
                ['localhost', '127.0.0.1', 'testserver'],
            )

    def test_cors_is_same_origin_by_default(self):
        with isolated_production_settings() as settings:
            self.assertFalse(settings.CORS_ALLOW_ALL_ORIGINS)
            self.assertEqual(getattr(settings, 'CORS_ALLOWED_ORIGINS', None), [])

    def test_cors_origins_are_trimmed_and_empty_entries_are_discarded(self):
        origins = ' https://dashboard.example.com, ,https://login.example.com, '
        with isolated_production_settings(CORS_ALLOWED_ORIGINS=origins) as settings:
            self.assertEqual(
                getattr(settings, 'CORS_ALLOWED_ORIGINS', None),
                ['https://dashboard.example.com', 'https://login.example.com'],
            )


class AllowedHostsTests(SimpleTestCase):

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    def test_platform_domain_accepts_bare_domain(self):
        response = self.client.get('/healthz', HTTP_HOST='example.com')

        self.assertEqual(response.status_code, 200)

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    def test_platform_domain_accepts_subdomain(self):
        response = self.client.get('/healthz', HTTP_HOST='sso.example.com')

        self.assertEqual(response.status_code, 200)

    @override_settings(ALLOWED_HOSTS=['.example.com'])
    def test_platform_domain_rejects_attacker_domain(self):
        response = self.client.get('/healthz', HTTP_HOST='attacker.example')

        self.assertEqual(response.status_code, 400)

    def test_testserver_is_allowed_by_default(self):
        response = self.client.get('/healthz')

        self.assertEqual(response.status_code, 200)


@override_settings(CORS_ALLOWED_ORIGINS=['https://dashboard.example.com'])
class CorsTests(SimpleTestCase):

    def test_credentialed_preflight_allows_exact_configured_origin(self):
        response = self.client.options(
            '/healthz',
            HTTP_ORIGIN='https://dashboard.example.com',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get('Access-Control-Allow-Origin'),
            'https://dashboard.example.com',
        )
        self.assertEqual(response.get('Access-Control-Allow-Credentials'), 'true')

    def test_credentialed_preflight_rejects_unconfigured_origin(self):
        response = self.client.options(
            '/healthz',
            HTTP_ORIGIN='https://attacker.example',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Access-Control-Allow-Origin', response)
