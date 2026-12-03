import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.management import CommandError, call_command
from django.test import TestCase

User = get_user_model()

OLD_PASSWORD = 'old-password-123'
NEW_PASSWORD = 'new-password-456'
BOOTSTRAP_PASSWORD = 'bootstrap-pass-123'
ENV = {
    'DJANGO_SUPERUSER_USERNAME': 'env-admin',
    'DJANGO_SUPERUSER_EMAIL': 'env-admin@example.com',
    'DJANGO_SUPERUSER_PASSWORD': BOOTSTRAP_PASSWORD,
}


class CreateAdminUserTestCase(TestCase):
    def _call(self):
        out = StringIO()
        call_command('createadminuser', '--noinput', stdout=out)
        return out.getvalue()

    def test_creates_superuser_from_environment(self):
        with mock.patch.dict(os.environ, ENV):
            self._call()
        user = User.objects.get(username='env-admin')
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertEqual(user.email, 'env-admin@example.com')
        self.assertTrue(check_password(BOOTSTRAP_PASSWORD, user.password))

    def test_skips_existing_user_without_password_change(self):
        User.objects.create_superuser(
            username='env-admin',
            email='env-admin@example.com',
            password=OLD_PASSWORD,
        )
        with mock.patch.dict(
                os.environ, dict(ENV, DJANGO_SUPERUSER_PASSWORD=NEW_PASSWORD)):
            output = self._call()
        self.assertIn('That username is already created', output)
        user = User.objects.get(username='env-admin')
        self.assertTrue(check_password(OLD_PASSWORD, user.password))
        self.assertFalse(check_password(NEW_PASSWORD, user.password))

    def test_create_rejects_empty_password_noninteractive(self):
        with mock.patch.dict(
                os.environ, dict(ENV, DJANGO_SUPERUSER_PASSWORD='')):
            with self.assertRaisesMessage(
                    CommandError, 'DJANGO_SUPERUSER_PASSWORD'):
                self._call()
        self.assertFalse(User.objects.filter(username='env-admin').exists())

    def test_create_requires_password_noninteractive(self):
        env = {k: v for k, v in ENV.items()
               if k != 'DJANGO_SUPERUSER_PASSWORD'}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop('DJANGO_SUPERUSER_PASSWORD', None)
            with self.assertRaisesMessage(
                    CommandError, 'DJANGO_SUPERUSER_PASSWORD'):
                self._call()
        self.assertFalse(User.objects.filter(username='env-admin').exists())
