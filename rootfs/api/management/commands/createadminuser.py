import os

from django.contrib.auth.management.commands import createsuperuser
from django.core.management import CommandError


class Command(createsuperuser.Command):
    help = 'Create a superuser, reading the password from ADMIN_PASSWORD'

    def add_arguments(self, parser):
        super(Command, self).add_arguments(parser)
        parser.add_argument(
            '--rotate-password', action='store_true', default=False,
            help='Reset the password of an existing user from '
                 'ADMIN_PASSWORD.',
        )

    def handle(self, *args, **options):
        username = options.get('username')
        database = options.get('database')
        rotate = options.get('rotate_password')
        interactive = options.get('interactive')
        password = os.environ.get('ADMIN_PASSWORD') or None
        user = self.UserModel._default_manager.db_manager(database).\
            filter(username=username)
        if user:
            if not rotate:
                self.stdout.write('That username is already created')
                return
            if not password:
                raise CommandError(
                    'ADMIN_PASSWORD is required when rotating a password')
            existing = user.get()
            existing.set_password(password)
            existing.save()
            self.stdout.write('Password rotated for %s' % username)
            return
        if not password and not interactive:
            raise CommandError(
                'ADMIN_PASSWORD is required when creating a superuser '
                'non-interactively')
        super(Command, self).handle(*args, **options)

        if password and not interactive:
            user = self.UserModel._default_manager.db_manager(database).\
                get(username=username)
            user.set_password(password)
            user.save()
