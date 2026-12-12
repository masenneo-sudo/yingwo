import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from studio.services import housekeeping, run_once


class Command(BaseCommand):
    def handle(self, **kwargs):
        last = 0
        while True:
            close_old_connections()
            if time.monotonic() - last > 10:
                housekeeping()
                last = time.monotonic()
            if not run_once():
                time.sleep(0.6)
