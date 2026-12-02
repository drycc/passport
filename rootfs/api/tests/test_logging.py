import os
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from gunicorn.glogging import Logger

from passport.gunicorn import config
from passport.gunicorn.logging import Logging


class AccessLogFormatTests(SimpleTestCase):
    def test_access_format_uses_method_and_path_without_query(self):
        self.assertIn('%(m)s', config.access_log_format)
        self.assertIn('%(U)s', config.access_log_format)
        self.assertNotIn('%(r)s', config.access_log_format)
        self.assertNotIn('%(q)s', config.access_log_format)


class LoggingAccessTests(SimpleTestCase):
    def setUp(self):
        self.logger = Logging.__new__(Logging)
        self.response = object()
        self.environ = {'REQUEST_METHOD': 'POST'}
        self.request_time = 0.123

    def call_access(self, path):
        request = SimpleNamespace(path=path)
        self.logger.access(
            self.response,
            request,
            self.environ,
            self.request_time,
        )
        return request

    def test_sensitive_path_prefixes_are_never_logged(self):
        paths = (
            '/user/activate/activation-token/',
            '/user/update/update-token/',
            '/user/reset/reset-token/',
            '/oauth/callback',
            '/oauth/callback/provider',
        )

        with patch.object(Logger, 'access') as base_access:
            for path in paths:
                with self.subTest(path=path):
                    self.call_access(path)
                    base_access.assert_not_called()

    def test_health_checks_remain_suppressed_without_debug(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(Logger, 'access') as base_access:
                for path in ('/readiness', '/healthz'):
                    with self.subTest(path=path):
                        self.call_access(path)
                        base_access.assert_not_called()

    def test_health_checks_are_logged_in_debug_mode(self):
        with patch.dict(os.environ, {'DEBUG': '1'}, clear=True):
            with patch.object(Logger, 'access') as base_access:
                request = self.call_access('/healthz')

        base_access.assert_called_once_with(
            self.logger,
            self.response,
            request,
            self.environ,
            self.request_time,
        )

    def test_ordinary_requests_preserve_access_log_arguments(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(Logger, 'access') as base_access:
                request = self.call_access('/user/login')

        base_access.assert_called_once_with(
            self.logger,
            self.response,
            request,
            self.environ,
            self.request_time,
        )
