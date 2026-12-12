import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from studio.models import Invite, Pipeline


class Command(BaseCommand):
    @transaction.atomic
    def handle(self, **options):
        if settings.LOCAL or not settings.MANUAL_CODES:
            raise CommandError("Only for a new private demo instance")
        if User.objects.exists() or Invite.objects.exists() or Pipeline.objects.exists():
            raise CommandError("Deployment is already initialized")
        password = secrets.token_urlsafe(28)
        name = "studio_" + secrets.token_hex(4)
        User.objects.create_superuser(name, "", password)
        Pipeline.objects.create()
        invite = Invite.objects.create(code=secrets.token_hex(10), remaining=5)
        self.stdout.write("Admin: https://pic.groux.space/admin/")
        self.stdout.write(f"Username: {name}\nPassword: {password}\nInvite: {invite.code}")
