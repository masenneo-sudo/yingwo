import secrets
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from studio.models import Pipeline, Invite


class Command(BaseCommand):
    def handle(self, **kwargs):
        if not settings.LOCAL:
            raise CommandError("Local preview only")
        Pipeline.objects.get_or_create(pk=1)
        if not User.objects.filter(username="studio").exists():
            password = secrets.token_urlsafe(18)
            User.objects.create_superuser("studio", "", password)
            self.stdout.write(f"Administrator: studio\nPassword: {password}")
        if not Invite.objects.exists():
            invite = Invite.objects.create(code=secrets.token_hex(6), remaining=5)
            self.stdout.write(f"Invite: {invite.code}")
