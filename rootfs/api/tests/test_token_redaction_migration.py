import hashlib
import os
import uuid
from datetime import timedelta
from unittest import skipUnless
from urllib.parse import urlencode

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TransactionTestCase, override_settings
from django.utils import timezone


class TokenRedactionMigrationTests(TransactionTestCase):
    client_secret = 'migration-client-secret'
    migrate_from = (
        ('api', '0007_application_allowed_scopes_default'),
        ('oauth2_provider', '0022_refreshtoken_token_family_index'),
    )
    migrate_to = ('api', '0008_redact_existing_token_values')

    def setUp(self):
        super().setUp()
        with override_settings(MIGRATION_MODULES={}):
            try:
                MigrationLoader(connection).get_migration(*self.migrate_to)
            except KeyError:
                self.fail('The 0008 token redaction migration is missing')
            executor = MigrationExecutor(connection)
            # The normal test database is built from current model state with
            # migrations disabled. Fake only the pre-0008 schema history, then
            # execute the real data migration against historical models below.
            executor.migrate(list(self.migrate_from), fake=True)
            self.old_apps = executor.loader.project_state(
                list(self.migrate_from),
            ).apps
        self._create_application()

    def _create_application(self):
        User = self.old_apps.get_model('api', 'User')
        Application = self.old_apps.get_model('api', 'Application')
        self.user = User.objects.create_user(
            username='migration-token-user',
            email='migration-token-user@example.com',
            password='test-password-123',
        )
        self.application = Application.objects.create(
            name='migration-token-application',
            client_type='confidential',
            client_id='migration-token-client-id',
            client_secret=self.client_secret,
            authorization_grant_type='authorization-code',
            allowed_scopes='profile passport:message',
            redirect_uris='https://client.example/callback',
            skip_authorization=True,
            user=self.user,
        )

    def _checksum(self, raw_token):
        return hashlib.sha256(raw_token.encode('utf-8')).hexdigest()

    def _create_token_pair(
        self, raw_access_token, raw_refresh_token, *, expires=None, revoked=None,
        missing_checksums=False, resource=None,
    ):
        AccessToken = self.old_apps.get_model('oauth2_provider', 'AccessToken')
        RefreshToken = self.old_apps.get_model('oauth2_provider', 'RefreshToken')
        if resource is None:
            resource = ['https://resource.example/api']
        access_token = AccessToken.objects.create(
            user=self.user,
            application=self.application,
            token=raw_access_token,
            token_checksum=self._checksum(raw_access_token),
            expires=expires or timezone.now() + timedelta(hours=1),
            scope='profile passport:message',
            resource=resource,
        )
        refresh_token = RefreshToken.objects.create(
            user=self.user,
            application=self.application,
            access_token=access_token,
            token=raw_refresh_token,
            token_checksum=self._checksum(raw_refresh_token),
            token_family=uuid.uuid4(),
            revoked=revoked,
            resource=resource,
        )
        if missing_checksums:
            AccessToken.objects.filter(pk=access_token.pk).update(token_checksum='')
            RefreshToken.objects.filter(pk=refresh_token.pk).update(token_checksum='')
        return access_token.pk, refresh_token.pk

    def _migrate(self, targets):
        with override_settings(MIGRATION_MODULES={}):
            executor = MigrationExecutor(connection)
            executor.migrate(list(targets))

    def _migrate_to_redaction(self):
        self._migrate((self.migrate_to,))

    def _snapshot(self, model_name, pk):
        model = self.old_apps.get_model('oauth2_provider', model_name)
        return model.objects.values().get(pk=pk)

    def _assert_metadata_preserved(self, model_name, pk, before):
        after = self._snapshot(model_name, pk)
        metadata_fields = set(before) - {'token', 'token_checksum'}
        self.assertEqual(
            {field: after[field] for field in metadata_fields},
            {field: before[field] for field in metadata_fields},
        )
        return after

    def test_redacts_raw_values_backfills_checksums_and_preserves_metadata(self):
        existing_pks = self._create_token_pair(
            'existing-access-token', 'existing-refresh-token',
        )
        backfill_pks = self._create_token_pair(
            'backfill-access-token', 'backfill-refresh-token',
            missing_checksums=True,
        )
        before = {
            pk_pair: (
                self._snapshot('AccessToken', pk_pair[0]),
                self._snapshot('RefreshToken', pk_pair[1]),
            )
            for pk_pair in (existing_pks, backfill_pks)
        }

        self._migrate_to_redaction()

        for access_pk, refresh_pk in (existing_pks, backfill_pks):
            access_after = self._assert_metadata_preserved(
                'AccessToken', access_pk, before[(access_pk, refresh_pk)][0],
            )
            refresh_after = self._assert_metadata_preserved(
                'RefreshToken', refresh_pk, before[(access_pk, refresh_pk)][1],
            )
            self.assertEqual(access_after['token'], '')
            self.assertEqual(refresh_after['token'], '')
            self.assertEqual(
                access_after['token_checksum'],
                self._checksum(before[(access_pk, refresh_pk)][0]['token']),
            )
            self.assertEqual(
                refresh_after['token_checksum'],
                self._checksum(before[(access_pk, refresh_pk)][1]['token']),
            )

        AccessToken = self.old_apps.get_model('oauth2_provider', 'AccessToken')
        RefreshToken = self.old_apps.get_model('oauth2_provider', 'RefreshToken')
        self.assertFalse(AccessToken.objects.exclude(token='').exists())
        self.assertFalse(RefreshToken.objects.exclude(token='').exists())

    def test_redaction_is_idempotent_when_migration_is_rerun(self):
        pks = self._create_token_pair(
            'idempotent-access-token', 'idempotent-refresh-token',
            missing_checksums=True,
        )
        self._migrate_to_redaction()
        first_pass = (
            self._snapshot('AccessToken', pks[0]),
            self._snapshot('RefreshToken', pks[1]),
        )

        self._migrate(self.migrate_from)
        self._migrate_to_redaction()

        second_pass = (
            self._snapshot('AccessToken', pks[0]),
            self._snapshot('RefreshToken', pks[1]),
        )
        self.assertEqual(second_pass, first_pass)
        self.assertEqual(second_pass[0]['token'], '')
        self.assertEqual(second_pass[1]['token'], '')

    def test_unexpired_existing_tokens_can_authenticate_and_refresh(self):
        self._create_token_pair(
            'live-access-token', 'live-refresh-token', resource=[],
        )
        self._migrate_to_redaction()

        bearer_response = self.client.get(
            '/user/tokens/', HTTP_AUTHORIZATION='Bearer live-access-token',
        )
        self.assertEqual(bearer_response.status_code, 200, bearer_response.content)

        refresh_response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'refresh_token',
                'client_id': self.application.client_id,
                'client_secret': self.client_secret,
                'refresh_token': 'live-refresh-token',
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(refresh_response.status_code, 200, refresh_response.content)
        self.assertTrue(refresh_response.json()['access_token'])
        self.assertTrue(refresh_response.json()['refresh_token'])

    def test_expired_and_revoked_tokens_remain_invalid_and_preserved(self):
        revoked_at = timezone.now() - timedelta(minutes=30)
        pks = self._create_token_pair(
            'expired-access-token',
            'revoked-refresh-token',
            expires=timezone.now() - timedelta(hours=1),
            revoked=revoked_at,
            missing_checksums=True,
        )
        access_before = self._snapshot('AccessToken', pks[0])
        refresh_before = self._snapshot('RefreshToken', pks[1])

        self._migrate_to_redaction()

        access_after = self._assert_metadata_preserved(
            'AccessToken', pks[0], access_before,
        )
        refresh_after = self._assert_metadata_preserved(
            'RefreshToken', pks[1], refresh_before,
        )
        self.assertEqual(access_after['expires'], access_before['expires'])
        self.assertEqual(refresh_after['revoked'], revoked_at)

        bearer_response = self.client.get(
            '/user/tokens/', HTTP_AUTHORIZATION='Bearer expired-access-token',
        )
        self.assertEqual(bearer_response.status_code, 403, bearer_response.content)

        refresh_response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'refresh_token',
                'client_id': self.application.client_id,
                'client_secret': self.client_secret,
                'refresh_token': 'revoked-refresh-token',
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(refresh_response.status_code, 400, refresh_response.content)
        self.assertEqual(refresh_response.json()['error'], 'invalid_grant')
        refresh_after_rejection = self._snapshot('RefreshToken', pks[1])
        self.assertEqual(refresh_after_rejection['token'], '')
        self.assertEqual(refresh_after_rejection['revoked'], revoked_at)


@skipUnless(
    os.environ.get('PASSPORT_RUN_REAL_POSTGRES_MIGRATIONS') == '1',
    'set PASSPORT_RUN_REAL_POSTGRES_MIGRATIONS=1 with PostgreSQL settings',
)
class RealPostgresTokenRedactionMigrationTests(TransactionTestCase):
    migrate_from = TokenRedactionMigrationTests.migrate_from
    migrate_to = TokenRedactionMigrationTests.migrate_to

    def setUp(self):
        super().setUp()
        self.assertEqual(connection.vendor, 'postgresql')
        self.assertEqual(settings.MIGRATION_MODULES, {})
        executor = MigrationExecutor(connection)
        executor.migrate(list(self.migrate_from))
        self.old_apps = executor.loader.project_state(
            list(self.migrate_from),
        ).apps

        User = self.old_apps.get_model('api', 'User')
        Application = self.old_apps.get_model('api', 'Application')
        self.user = User.objects.create_user(
            username='real-migration-token-user',
            email='real-migration-token-user@example.com',
            password='test-password-123',
        )
        self.client_secret = 'real-migration-client-secret'
        self.application = Application.objects.create(
            name='real-migration-token-application',
            client_type='confidential',
            client_id='real-migration-token-client-id',
            client_secret=self.client_secret,
            authorization_grant_type='authorization-code',
            allowed_scopes='profile passport:message',
            redirect_uris='https://client.example/callback',
            skip_authorization=True,
            user=self.user,
        )

    def test_real_pre_0008_schema_redacts_and_preserves_live_credentials(self):
        AccessToken = self.old_apps.get_model('oauth2_provider', 'AccessToken')
        RefreshToken = self.old_apps.get_model('oauth2_provider', 'RefreshToken')

        def create_pair(raw_access_token, raw_refresh_token, with_checksums):
            access_token = AccessToken.objects.create(
                user=self.user,
                application=self.application,
                token=raw_access_token,
                token_checksum=(
                    hashlib.sha256(raw_access_token.encode('utf-8')).hexdigest()
                    if with_checksums else ''
                ),
                expires=timezone.now() + timedelta(hours=1),
                scope='profile passport:message',
                resource=[],
            )
            refresh_token = RefreshToken.objects.create(
                user=self.user,
                application=self.application,
                access_token=access_token,
                token=raw_refresh_token,
                token_checksum=(
                    hashlib.sha256(raw_refresh_token.encode('utf-8')).hexdigest()
                    if with_checksums else ''
                ),
                token_family=uuid.uuid4(),
                revoked=None,
                resource=[],
            )
            return access_token.pk, refresh_token.pk

        seeded = []
        for raw_access_token, raw_refresh_token, with_checksums in (
            ('real-existing-access-token', 'real-existing-refresh-token', True),
            ('real-live-access-token', 'real-live-refresh-token', False),
        ):
            access_pk, refresh_pk = create_pair(
                raw_access_token, raw_refresh_token, with_checksums,
            )
            seeded.append((
                raw_access_token,
                raw_refresh_token,
                AccessToken.objects.values().get(pk=access_pk),
                RefreshToken.objects.values().get(pk=refresh_pk),
            ))

        executor = MigrationExecutor(connection)
        plan = executor.migration_plan([self.migrate_to])
        self.assertEqual(
            [
                (migration.app_label, migration.name, backwards)
                for migration, backwards in plan
            ],
            [('api', '0008_redact_existing_token_values', False)],
        )
        executor.migrate([self.migrate_to])

        for (
            raw_access_token, raw_refresh_token, access_before, refresh_before,
        ) in seeded:
            access_after = AccessToken.objects.values().get(pk=access_before['id'])
            refresh_after = RefreshToken.objects.values().get(
                pk=refresh_before['id'],
            )
            self.assertEqual(access_after['token'], '')
            self.assertEqual(refresh_after['token'], '')
            self.assertEqual(
                access_after['token_checksum'],
                hashlib.sha256(raw_access_token.encode('utf-8')).hexdigest(),
            )
            self.assertEqual(
                refresh_after['token_checksum'],
                hashlib.sha256(raw_refresh_token.encode('utf-8')).hexdigest(),
            )
            for before, after in (
                (access_before, access_after), (refresh_before, refresh_after),
            ):
                metadata_fields = set(before) - {'token', 'token_checksum'}
                self.assertEqual(
                    {field: after[field] for field in metadata_fields},
                    {field: before[field] for field in metadata_fields},
                )

        self.assertFalse(AccessToken.objects.exclude(token='').exists())
        self.assertFalse(RefreshToken.objects.exclude(token='').exists())

        bearer_response = self.client.get(
            '/user/tokens/', HTTP_AUTHORIZATION='Bearer real-live-access-token',
        )
        self.assertEqual(bearer_response.status_code, 200, bearer_response.content)

        refresh_response = self.client.post(
            '/oauth/token/',
            data=urlencode({
                'grant_type': 'refresh_token',
                'client_id': self.application.client_id,
                'client_secret': self.client_secret,
                'refresh_token': 'real-live-refresh-token',
            }),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(refresh_response.status_code, 200, refresh_response.content)
        self.assertTrue(refresh_response.json()['access_token'])
        self.assertTrue(refresh_response.json()['refresh_token'])
