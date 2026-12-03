import os

from django.contrib.auth.management.commands import createsuperuser
from django.core.management import CommandError


class Command(createsuperuser.Command):
    help = 'Create a superuser idempotently from the native ' \
           'DJANGO_SUPERUSER_USERNAME/EMAIL/PASSWORD environment'

    def handle(self, *args, **options):
        # Mirror the parent command's username fallback so the idempotency
        # check works for both --username and DJANGO_SUPERUSER_USERNAME.
        username = options.get('username') or os.environ.get(
            'DJANGO_SUPERUSER_' + self.UserModel.USERNAME_FIELD.upper())
        if username:
            user = self.UserModel._default_manager.db_manager(
                options.get('database')).filter(username=username)
            if user:
                self.stdout.write('That username is already created')
                return
        # The parent consumes DJANGO_SUPERUSER_PASSWORD verbatim whenever
        # the key is present, including an empty string, and silently falls
        # back to an unusable password when it is absent. Refuse both.
        if not options.get('interactive') and \
                not os.environ.get('DJANGO_SUPERUSER_PASSWORD'):
            raise CommandError(
                'DJANGO_SUPERUSER_PASSWORD is required when creating a '
                'superuser non-interactively')
        super(Command, self).handle(*args, **options)
