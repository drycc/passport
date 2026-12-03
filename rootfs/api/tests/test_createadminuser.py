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


class CreateAdminUserTestCase(TestCase):
    def _create_existing(self):
        return User.objects.create_superuser(
            username='existing-admin',
            email='existing-admin@example.com',
            password=OLD_PASSWORD,
        )

    def _call(self, username, rotate=False):
        out = StringIO()
        args = ['--username', username, '--noinput', '--email',
                '%s@example.com' % username]
        if rotate:
            args.append('--rotate-password')
        call_command('createadminuser', *args, stdout=out)
        return out.getvalue()

    def test_creates_superuser_with_password_from_environment(self):
        with mock.patch.dict(os.environ, {
            'DJANGO_SUPERUSER_PASSWORD': BOOTSTRAP_PASSWORD,
        }):
            self._call('bootstrap-admin')
        user = User.objects.get(username='bootstrap-admin')
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertTrue(check_password(BOOTSTRAP_PASSWORD, user.password))

    def test_skips_existing_user_without_rotation(self):
        self._create_existing()
        with mock.patch.dict(os.environ, {
            'DJANGO_SUPERUSER_PASSWORD': NEW_PASSWORD,
        }):
            output = self._call('existing-admin')
        self.assertIn('That username is already created', output)
        user = User.objects.get(username='existing-admin')
        self.assertTrue(check_password(OLD_PASSWORD, user.password))
        self.assertFalse(check_password(NEW_PASSWORD, user.password))

    def test_rotates_password_when_requested(self):
        self._create_existing()
        with mock.patch.dict(os.environ, {
            'DJANGO_SUPERUSER_PASSWORD': NEW_PASSWORD,
        }):
            self._call('existing-admin', rotate=True)
        user = User.objects.get(username='existing-admin')
        self.assertTrue(check_password(NEW_PASSWORD, user.password))
        self.assertFalse(check_password(OLD_PASSWORD, user.password))

    def test_create_rejects_empty_password_noninteractive(self):
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_PASSWORD': ''}):
            with self.assertRaisesMessage(
                    CommandError, 'DJANGO_SUPERUSER_PASSWORD'):
                self._call('empty-password-admin')
        self.assertFalse(
            User.objects.filter(username='empty-password-admin').exists())

    def test_create_requires_password_noninteractive(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('DJANGO_SUPERUSER_PASSWORD', None)
            with self.assertRaisesMessage(
                    CommandError, 'DJANGO_SUPERUSER_PASSWORD'):
                self._call('no-password-admin')
        self.assertFalse(
            User.objects.filter(username='no-password-admin').exists())

    def test_rotation_requires_password(self):
        self._create_existing()
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_PASSWORD': ''}):
            with self.assertRaisesMessage(
                    CommandError, 'DJANGO_SUPERUSER_PASSWORD'):
                self._call('existing-admin', rotate=True)
        user = User.objects.get(username='existing-admin')
        self.assertTrue(check_password(OLD_PASSWORD, user.password))
