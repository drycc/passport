import hashlib

from django.db import migrations


BATCH_SIZE = 1000


def redact_existing_token_values(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    for model_name in ('AccessToken', 'RefreshToken'):
        model = apps.get_model('oauth2_provider', model_name)
        tokens = model._default_manager.using(db_alias)
        batch = []
        pending_tokens = tokens.exclude(token='').only(
            'pk', 'token', 'token_checksum',
        ).order_by('pk')
        for token in pending_tokens.iterator(chunk_size=BATCH_SIZE):
            if not token.token_checksum:
                token.token_checksum = hashlib.sha256(
                    token.token.encode('utf-8'),
                ).hexdigest()
            token.token = ''
            batch.append(token)
            if len(batch) >= BATCH_SIZE:
                tokens.bulk_update(
                    batch, ['token', 'token_checksum'], batch_size=BATCH_SIZE,
                )
                batch = []
        if batch:
            tokens.bulk_update(
                batch, ['token', 'token_checksum'], batch_size=BATCH_SIZE,
            )


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0007_application_allowed_scopes_default'),
        ('oauth2_provider', '0012_add_token_checksum'),
        ('oauth2_provider', '0015_refreshtoken_token_checksum'),
    ]

    operations = [
        migrations.RunPython(
            redact_existing_token_values,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
