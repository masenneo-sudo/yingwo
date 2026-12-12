import uuid
import tempfile
import re
from unittest.mock import patch
from datetime import timedelta
import httpx
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from . import provider
from .models import Wallet, Frame, Invite, Job, Pipeline, Portrait, Disposal
from .views import register
from .services import finish, housekeeping, run_once


@override_settings(
    LOCAL=True,
    AI_MODE="demo",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class StudioTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=tmp.name))
        self.user = register("member@example.com")
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.pipeline = Pipeline.objects.create()
        self.payload = {
            "key": str(uuid.uuid4()),
            "profiles": [],
            "style": {"pose": "回眸"},
            "crop": "half",
            "edit": "",
            "consent": "v1-demo",
        }

    def post(self, **kwargs):
        return self.api.post("/v1/generations", self.payload | kwargs, format="json")

    def credits(self):
        return self.api.get("/v1/me").json()["credits"]

    def upload(self, saved=False):
        from django.conf import settings

        image = SimpleUploadedFile(
            "profile.png", (settings.BASE_DIR / "samples" / "0.png").read_bytes()
        )
        return self.api.post(
            "/v1/profiles",
            {
                "role": "face",
                "photo": image,
                "saved": str(saved).lower(),
                "consent": "v1-" + settings.AI_MODE,
            },
        )

    def test_idempotent_and_private(self):
        self.assertEqual(self.post().status_code, 202)
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.post(edit="另一个").status_code, 400)
        self.assertEqual(self.credits(), 8)
        self.assertTrue(run_once())
        self.assertTrue(run_once())
        self.assertFalse(run_once())
        url = "/v1/works/" + str(Frame.objects.first().pk)
        self.assertEqual(self.api.get(url).status_code, 200)
        self.api.force_authenticate(register())
        self.assertEqual(self.api.get(url).status_code, 404)
        self.assertEqual(self.api.delete(url).status_code, 404)
        self.assertEqual(self.api.get("/v1/generations").json(), [])
        self.api.force_authenticate(self.user)
        self.assertEqual(self.api.delete(url).status_code, 200)
        self.assertEqual(self.api.get(url).status_code, 404)
        housekeeping()
        self.assertFalse(Disposal.objects.exists())

    def test_partial_refund_and_duplicate_failure(self):
        self.post()
        run_once()
        with patch.object(provider, "generate", side_effect=ValueError()):
            run_once()
        finish(Frame.objects.last().id, "failed")
        self.assertEqual(self.credits(), 9)

    def test_timeout_no_resubmit(self):
        self.post()
        with patch.object(provider, "generate", side_effect=httpx.ReadTimeout("timeout")):
            run_once()
        item = Frame.objects.first()
        self.assertEqual(item.state, "checking")
        Frame.objects.filter(pk=item.pk).update(started=timezone.now() - timedelta(minutes=11))
        housekeeping()
        self.assertEqual(self.credits(), 9)

    def test_cancel_while_running(self):
        photo = self.upload(True).json()
        self.post(profiles=[photo["id"]])
        frame = Frame.objects.first()
        frame.state = "running"
        frame.save()
        self.api.delete("/v1/profiles")
        finish(frame.pk, "done", "late.png")
        self.assertEqual(self.credits(), 10)
        self.assertFalse(Portrait.objects.exists())
        self.assertFalse(Frame.objects.filter(state="done").exists())
        self.assertTrue(Disposal.objects.filter(path="late.png").exists())

    def test_single_use(self):
        photo = self.upload().json()
        self.assertEqual(self.post(profiles=[photo["id"]], crop="full").status_code, 400)
        self.assertEqual(self.post(profiles=[photo["id"]]).status_code, 202)
        self.assertEqual(self.post(profiles=[photo["id"]], key=str(uuid.uuid4())).status_code, 400)
        run_once()
        run_once()
        self.assertFalse(Portrait.objects.exists())

    def test_consent_and_budget(self):
        self.assertEqual(self.post(consent="v1-openai").status_code, 400)
        self.pipeline.daily_limit = 1
        self.pipeline.save()
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.credits(), 10)
        self.assertFalse(Job.objects.exists())

    @override_settings(AI_MODE="openai")
    def test_live_contract_with_fake_transport(self):
        import base64
        from django.conf import settings

        self.assertEqual(self.post(consent="v1-openai").status_code, 400)
        photo = self.upload().json()
        self.assertEqual(self.post(profiles=[photo["id"]], consent="v1-openai").status_code, 202)
        result = {
            "data": [
                {
                    "b64_json": base64.b64encode(
                        (settings.BASE_DIR / "samples" / "1.png").read_bytes()
                    ).decode()
                }
            ]
        }
        with patch.object(provider, "call", return_value=result) as call:
            run_once()
            self.assertEqual(call.call_args.args[0], "images/edits")
            self.assertEqual(len(call.call_args.kwargs["files"]), 1)
            self.assertNotIn("outfit", call.call_args.kwargs["data"]["prompt"])
        self.assertEqual(Frame.objects.first().state, "done")

    def test_code_invite_and_deletion(self):
        self.api.force_authenticate(None)
        invite = Invite.objects.create(code="test")
        fields = {"email": "test@example.com"}
        self.api.post("/v1/sessions", fields, format="json")
        fields["code"] = re.search(r"\d{6}", mail.outbox[0].body).group()
        self.assertEqual(self.api.post("/v1/sessions", fields, format="json").status_code, 400)
        token = self.api.post("/v1/sessions", fields | {"invite": "test"}, format="json").json()[
            "token"
        ]
        invite.refresh_from_db()
        self.assertEqual(invite.remaining, 0)
        self.api.credentials(HTTP_AUTHORIZATION="Token " + token)
        self.assertEqual(self.api.delete("/v1/me", HTTP_X_CONFIRM="delete").status_code, 200)
        self.assertEqual(self.api.get("/v1/me").status_code, 401)


from django.test import TransactionTestCase, skipUnlessDBFeature
from concurrent.futures import ThreadPoolExecutor
from django.db import connections
from threading import Barrier


@skipUnlessDBFeature("has_select_for_update_skip_locked")
@override_settings(AI_MODE="demo")
class ParallelCredits(TransactionTestCase):
    def setUp(self):
        self.user = register(credits=2)
        Pipeline.objects.create()

    def simultaneous(self, keys):
        barrier = Barrier(2)

        def submit(key):
            try:
                api = APIClient()
                api.force_authenticate(self.user)
                barrier.wait(timeout=10)
                response = api.post(
                    "/v1/generations",
                    {
                        "key": key,
                        "profiles": [],
                        "style": {"pose": "回眸"},
                        "crop": "half",
                        "edit": "",
                        "consent": "v1-demo",
                    },
                    format="json",
                )
                return response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(submit, keys))

    def test_last_two_credits_cannot_be_overspent(self):
        self.assertEqual(self.simultaneous([str(uuid.uuid4()), str(uuid.uuid4())]), [202, 400])
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(Wallet.objects.get(user=self.user).credits, 0)

    def test_concurrent_replay_creates_one_job(self):
        self.assertEqual(self.simultaneous([str(uuid.uuid4())] * 2), [200, 202])
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(Frame.objects.count(), 2)
