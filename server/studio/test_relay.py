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

from . import provider, relay
from .models import Frame, Pipeline, Receipt, Relay
from .services import run_once
from .views import register


@override_settings(
    LOCAL=False,
    SECURE_SSL_REDIRECT=False,
    AI_MODE="demo",
    MANUAL_CODES=True,
    GEMINI_API_KEY="official-google",
    API_KEY="official-openai",
)
class RelayTests(TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=folder))
        self.api = APIClient()
        self.api.force_authenticate(register("person@example.com"))
        self.site = self.make_site("a")
        self.pipeline = Pipeline.objects.create(relay=self.site)
        buf = io.BytesIO()
        Image.new("RGB", (180, 240), "navy").save(buf, "JPEG")
        self.image = buf.getvalue()
        self.code = base64.b64encode(self.image).decode()
        self.requests = []
        self.responses = []

        def serve(req):
            self.requests.append(req)
            return self.responses.pop(0)

        self.enterContext(
            patch(
                "studio.relay.socket.getaddrinfo",
                return_value=[(None, None, None, None, ("93.184.216.34", 443))],
            )
        )
        cls = httpx.Client
        self.enterContext(
            patch(
                "studio.relay.httpx.Client",
                side_effect=lambda **kw: cls(transport=httpx.MockTransport(serve), **kw),
            )
        )

    def make_site(self, name):
        url = "https://" + name + ".example.com/v1"
        return Relay.objects.create(
            name=name,
            base_url=url,
            generator="brand/model-v2",
            secret=relay.cipher(url).encrypt(b"only-relay").decode(),
        )

    def upload(self, role="face", endpoint="profiles", version=None):
        return self.api.post(
            "/v1/" + endpoint,
            {
                "role": role,
                "photo": SimpleUploadedFile("photo.jpg", self.image),
                "consent": version or self.site.consent_version,
            },
        )

    def submit(self, roles=("face",)):
        ids = [self.upload(role=r).json()["id"] for r in roles]
        response = self.api.post(
            "/v1/generations",
            {
                "key": str(uuid.uuid4()),
                "crop": "half",
                "style": {"pose": "smile"},
                "profiles": ids,
                "edit": "",
                "consent": self.site.consent_version,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 202, response.content)

    def test_openai_multi_image_and_url(self):
        self.submit(("body", "face"))
        self.responses = [
            httpx.Response(
                200,
                json={
                    "data": [{"b64_json": self.code}],
                    "usage": {"total_tokens": 77, "secret": "drop"},
                },
            ),
            httpx.Response(
                200, json={"data": [{"url": "https://cdn.example.com/result?signature=abc"}]}
            ),
            httpx.Response(200, content=self.image),
        ]
        run_once()
        run_once()
        self.assertEqual(Frame.objects.filter(state="done").count(), 2)
        self.assertEqual(Frame.objects.first().usage, {"total_tokens": 77})
        req, _, download = self.requests
        self.assertEqual(req.url.path, "/v1/images/edits")
        self.assertEqual(req.headers["authorization"], "Bearer only-relay")
        self.assertEqual(req.headers["host"], "a.example.com")
        self.assertEqual(req.extensions["sni_hostname"], "a.example.com")
        self.assertEqual(req.url.host, "93.184.216.34")
        self.assertEqual(req.content.count(b'name="image[]"'), 2)
        self.assertLess(req.content.index(b"face.jpg"), req.content.index(b"body.jpg"))
        self.assertNotIn(self.site.consent_version.encode(), req.content)
        self.assertIn(b"brand/model-v2", req.content)
        self.assertNotIn("authorization", download.headers)
        self.assertEqual(download.headers["host"], "cdn.example.com")
        self.assertEqual(download.url.query, b"signature=abc")
        self.assertEqual(Receipt.objects.last().recipient, self.site.recipient)

    def test_gemini(self):
        self.site.protocol = "gemini"
        self.site.generator = "image-new"
        self.site.analyzer = "vision"
        self.site.save()
        self.responses = [
            httpx.Response(
                200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [part]}}]}
            )
            for part in [
                {"text": json.dumps(provider.SAMPLE)},
                {"inlineData": {"mimeType": "image/jpeg", "data": self.code}},
            ]
        ]
        self.assertEqual(self.upload(endpoint="analyses").json(), provider.SAMPLE)
        self.submit(("face", "left", "right", "body", "side"))
        run_once()
        self.assertEqual(Frame.objects.first().state, "done")
        req = self.requests[1]
        self.assertEqual(req.url.path, "/v1/models/image-new:generateContent")
        self.assertEqual(req.headers["x-goog-api-key"], "only-relay")
        self.assertNotIn("authorization", req.headers)
        self.assertEqual(req.content.count(b'"inlineData"'), 4)
        self.assertEqual(self.requests[0].url.path, "/v1/models/vision:generateContent")
        self.site.bearer = True
        self.responses.append(httpx.Response(200, json={"models": [{"name": "models/image-new"}]}))
        self.assertTrue(relay.check(self.site))
        self.assertEqual(self.requests[-1].headers["authorization"], "Bearer only-relay")

    def test_chat_optional(self):
        self.assertEqual(self.upload(endpoint="analyses").status_code, 400)
        self.assertFalse(self.requests)
        self.site.analyzer = "vision"
        self.site.save()
        self.responses = [
            httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps(provider.SAMPLE)}}]}
            )
        ]
        self.assertEqual(self.upload(endpoint="analyses").json(), provider.SAMPLE)
        self.assertEqual(self.requests[0].url.path, "/v1/chat/completions")

    def test_switch_and_consent(self):
        me = self.api.get("/v1/me").json()
        self.assertEqual(me["relay"]["recipient"], self.site.recipient)
        self.assertNotIn("only-relay", str(me))
        self.assertNotIn(self.site.secret, str(me))
        for version in ("v1-relay", "v2-gemini", "v1-openai"):
            self.assertEqual(self.upload(version=version).status_code, 400)
        self.submit()
        self.pipeline.relay = self.make_site("b")
        self.pipeline.save()
        self.assertEqual(self.upload(version=me["relay"]["version"]).status_code, 400)
        run_once()
        run_once()
        self.assertEqual(self.api.get("/v1/me").json()["credits"], 10)
        self.assertFalse(self.requests)

    def test_untrusted_destinations_and_response_limits(self):
        for url in (
            "http://example.com",
            "https://10.0.0.1",
            "https://localhost",
            "https://name@relay.example.com",
            "https://host.example.com?key=a",
            "https://a.example.com:5000",
            "https://a.example.com/v1/images/edits",
        ):
            with self.assertRaises(ValueError):
                relay.normalize(url, "openai")
        with patch(
            "studio.relay.socket.getaddrinfo",
            return_value=[(None, None, None, None, ("127.0.0.1", 443))],
        ), self.assertRaises(relay.RelayError):
            relay.check(self.site)
        self.assertFalse(self.requests)
        self.responses = [
            httpx.Response(302, headers={"location": "https://other.example.com"}),
            httpx.Response(200, content=b"1234"),
        ]
        with self.assertRaises(httpx.HTTPStatusError):
            relay.check(self.site)
        with self.assertRaises(relay.RelayError):
            relay.fetch(self.site.base_url, limit=3)
        self.assertEqual(len(self.requests), 2)

    def test_admin_credentials_and_switch(self):
        url = "/admin/studio/relay/"
        self.client.force_login(User.objects.create_user("staff", is_staff=True))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(User.objects.create_superuser("manager"))
        self.assertContains(self.client.get("/admin/studio/pipeline/"), "新增中转站")
        data = {
            "name": "test",
            "generator": "custom-model",
            "protocol": "openai",
            "base_url": "https://test.example.com",
            "api_key": "third-only",
        }
        self.responses = [httpx.Response(200, json={"data": [{"id": "custom-model"}]})]
        response = self.client.post(url + "add/", data | {"test_connection": "on"})
        self.assertEqual(response.status_code, 302)
        obj = Relay.objects.get(name="test")
        self.assertEqual(obj.base_url, "https://test.example.com/v1")
        self.assertNotIn("third-only", obj.secret)
        self.assertNotContains(self.client.get(url + str(obj.pk) + "/change/"), "third-only")
        self.assertContains(
            self.client.post(
                url + str(obj.pk) + "/change/",
                data | {"api_key": "", "base_url": "https://other.example.com"},
            ),
            "对应的中转站密钥",
        )
        self.assertEqual(len(self.requests), 1)
        purl = f"/admin/studio/pipeline/{self.pipeline.pk}/change/"
        fields = {
            k: getattr(self.pipeline, k)
            for k in (
                "name",
                "generator",
                "analyzer",
                "template",
                "daily_limit",
                "enabled",
                "google_model",
            )
        }
        fields["relay"] = obj.pk
        self.assertContains(self.client.post(purl, fields), "请核对中转站身份")
        self.assertContains(
            self.client.post(purl, fields | {"confirm_live": True, "use_google": True}),
            "请关闭 Google",
        )
        self.assertEqual(self.client.post(purl, fields | {"confirm_live": True}).status_code, 302)
        self.assertEqual(self.api.get("/v1/me").json()["relay"]["version"], obj.consent_version)
        self.assertContains(
            self.client.post(url + str(obj.pk) + "/change/", data | {"generator": "other"}),
            "该站正在使用",
        )
