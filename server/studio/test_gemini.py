import base64
import io
import json
import tempfile
import uuid
from unittest.mock import patch

import httpx
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from . import gemini, provider
from .models import Frame, Job, Pipeline, Portrait, Receipt
from .services import run_once
from .views import register


def reply(parts):
    return httpx.Response(
        200,
        request=httpx.Request("POST", gemini.ENDPOINT),
        json={
            "candidates": [{"finishReason": "STOP", "content": {"parts": parts}}],
            "usageMetadata": {"totalTokenCount": 567},
        },
    )


@override_settings(AI_MODE="demo", LOCAL=True, MANUAL_CODES=True, GEMINI_API_KEY="fake-key")
class GoogleTests(TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=folder))
        self.user = register("google@example.com")
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.pipeline = Pipeline.objects.create(use_google=True)
        self.post = self.enterContext(patch("studio.gemini.httpx.post"))
        buf = io.BytesIO()
        Image.new("RGB", (150, 200), "blue").save(buf, "JPEG")
        self.data = buf.getvalue()

    def upload(self, role="face", consent="v2-gemini", endpoint="profiles"):
        return self.api.post(
            "/v1/" + endpoint,
            {"role": role, "consent": consent, "photo": SimpleUploadedFile("input.jpg", self.data)},
        )

    def submit(self, roles=("face",)):
        ids = [self.upload(r).json()["id"] for r in roles]
        return self.api.post(
            "/v1/generations",
            {
                "profiles": ids,
                "consent": "v2-gemini",
                "style": {"pose": "回眸"},
                "crop": "half",
                "key": str(uuid.uuid4()),
                "edit": "",
            },
            format="json",
        )

    def test_consent_and_analysis(self):
        self.assertEqual(self.api.get("/v1/me").json()["mode"], "gemini")
        self.assertFalse(self.api.get("/v1/status").json()["preview"])
        for wrong in ("v1-gemini", "v1-demo", "v1-openai"):
            self.assertEqual(self.upload(consent=wrong).status_code, 400)
            self.assertEqual(self.upload(consent=wrong, endpoint="analyses").status_code, 400)
        self.post.assert_not_called()
        self.assertFalse(Portrait.objects.exists())
        self.post.return_value = reply([{"text": json.dumps(provider.SAMPLE)}])
        self.assertEqual(self.upload(endpoint="analyses").json(), provider.SAMPLE)
        self.assertIn(gemini.ANALYZER, self.post.call_args.args[0])
        config = self.post.call_args.kwargs["json"]["generationConfig"]
        self.assertEqual(config["responseJsonSchema"]["required"], provider.FIELDS)
        self.assertEqual(Receipt.objects.get().version, "v2-gemini")
        self.post.return_value = reply([{"text": "{}"}])
        self.assertEqual(self.upload(endpoint="analyses").status_code, 502)

    def test_analysis_limit(self):
        Pipeline.objects.update(daily_limit=1)
        self.post.return_value = reply([{"text": json.dumps(provider.SAMPLE)}])
        self.assertEqual(self.upload(endpoint="analyses").status_code, 200)
        self.assertEqual(self.upload(endpoint="analyses").status_code, 400)
        self.post.assert_called_once()

    def test_generate_and_refund(self):
        self.assertEqual(self.submit(gemini.ROLES).status_code, 202)
        self.assertEqual(Job.objects.get().generator, "gemini-nano-banana-3")
        self.post.return_value = reply(
            [
                {"thought": True, "inlineData": {"mimeType": "image/jpeg", "data": "bad"}},
                {
                    "inlineData": {
                        "mimeType": "image/jpeg",
                        "data": base64.b64encode(self.data).decode(),
                    }
                },
            ]
        )
        run_once()
        args, kwargs = self.post.call_args
        self.assertEqual(args[0], gemini.ENDPOINT + "gemini-nano-banana-3:generateContent")
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "fake-key")
        parts = kwargs["json"]["contents"][0]["parts"]
        self.assertEqual(sum("inlineData" in p for p in parts), 4)
        self.assertIn("body", parts[3]["text"])
        self.assertNotIn("fake-key", str(kwargs["json"]))
        frame = Frame.objects.first()
        self.assertEqual(frame.state, "done")
        self.assertEqual(frame.usage["totalTokenCount"], 567)
        with frame.photo.open("rb") as file:
            self.assertEqual(file.read(8), b"\x89PNG\r\n\x1a\n")
        self.post.return_value = reply([])
        run_once()
        self.assertEqual(self.api.get("/v1/me").json()["credits"], 9)
        self.assertFalse(Portrait.objects.exists())

    def test_switch_never_forwards_or_retries(self):
        self.submit()
        Pipeline.objects.update(use_google=False)
        run_once()
        run_once()
        self.post.assert_not_called()
        self.assertEqual(self.api.get("/v1/me").json()["credits"], 10)
        self.assertEqual(self.upload(consent="v1-demo").status_code, 400)

    def test_safety_and_transport(self):
        self.submit()
        self.post.side_effect = [
            httpx.Response(
                200,
                request=httpx.Request("POST", gemini.ENDPOINT),
                json={"promptFeedback": {"blockReason": "SAFETY"}},
            ),
            httpx.ReadTimeout("no response"),
        ]
        run_once()
        run_once()
        self.assertFalse(run_once())
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(Frame.objects.first().error, "GoogleBlocked")
        self.assertEqual(Frame.objects.last().state, "checking")

    @override_settings(GEMINI_API_KEY="")
    @patch("studio.gemini.httpx.get")
    def test_admin_key_and_activation(self, get):
        Pipeline.objects.update(use_google=False)
        self.client.force_login(User.objects.create_superuser("manager"))
        url = f"/admin/studio/pipeline/{self.pipeline.pk}/change/"
        data = {
            f: getattr(self.pipeline, f)
            for f in (
                "name",
                "analyzer",
                "generator",
                "daily_limit",
                "enabled",
                "template",
                "google_model",
            )
        }
        self.assertContains(self.client.get(url), "Nano Banana 3")
        live = data | {"use_google": True, "confirm_live": True}
        self.assertContains(self.client.post(url, live), "请先配置")
        secret = "example-never-expose"
        get.return_value = httpx.Response(403, request=httpx.Request("GET", gemini.ENDPOINT))
        denied = self.client.post(url, live | {"google_key": secret})
        self.assertContains(denied, "HTTP 403")
        self.assertNotContains(denied, secret)
        self.pipeline.refresh_from_db()
        self.assertFalse(self.pipeline.use_google)
        get.return_value = httpx.Response(
            200,
            request=httpx.Request("GET", gemini.ENDPOINT),
            json={"supportedGenerationMethods": ["generateContent"]},
        )
        self.assertEqual(self.client.post(url, data | {"google_key": secret}).status_code, 302)
        self.pipeline.refresh_from_db()
        self.assertNotIn(secret, self.pipeline.google_secret)
        self.assertEqual(gemini.key_for(self.pipeline), secret)
        self.assertFalse(self.pipeline.use_google)
        self.assertNotContains(self.client.get(url), secret)
        self.assertEqual(self.client.post(url, live).status_code, 302)
        self.assertEqual(self.api.get("/v1/me").json()["mode"], "gemini")
        self.assertEqual(self.client.post(url, data | {"remove_key": True}).status_code, 302)
        self.pipeline.refresh_from_db()
        self.assertFalse(self.pipeline.google_secret)
        self.post.assert_not_called()
