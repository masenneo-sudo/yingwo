from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Entry, Frame, Job, Pipeline, Relay, Wallet
from .views import register


@override_settings(SECURE_SSL_REDIRECT=False, AI_MODE="demo")
class WorkspaceTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_superuser("owner")
        self.client.force_login(self.manager)
        self.user = register("visitor@example.com")
        self.other = register("another@example.com")
        self.pipeline = Pipeline.objects.create()
        self.site = Relay.objects.create(
            name="测试站",
            base_url="https://images.example.com/v1",
            generator="test",
            secret="placeholder",
        )

    def test_preview_signed_once_and_private(self):
        path = "/admin/studio/wallet/"
        data = {"action": "grant", "_selected_action": [self.user.wallet.pk, self.other.wallet.pk]}
        page = self.client.post(path, data)
        self.assertContains(page, "共 20 张")
        self.assertEqual(Wallet.objects.get(user=self.user).credits, 10)
        confirm = data | {"ticket": page.context["ticket"], "reason": "内部批次 A"}
        self.assertEqual(
            self.client.post(
                path, confirm | {"_selected_action": [self.user.wallet.pk]}
            ).status_code,
            403,
        )
        for _ in range(2):
            self.assertEqual(self.client.post(path, confirm).status_code, 302)
        self.assertEqual(Entry.objects.filter(delta=10, reason__startswith="管理员补发").count(), 2)
        api = APIClient()
        api.force_authenticate(self.user)
        me = api.get("/v1/me").json()
        self.assertEqual(me["credits"], 20)
        self.assertEqual([x["reason"] for x in me["movements"]], ["管理员补发", "激活"])
        self.assertEqual(
            self.client.get("/admin/studio/job/?owner__id__exact=" + str(self.user.pk)).status_code,
            200,
        )

    def test_token_never_shown_and_stale_revoke(self):
        path = "/admin/authtoken/tokenproxy/"
        key = Token.objects.create(user=self.user).key
        for url in [path, "/admin/", f"/admin/auth/user/{self.user.pk}/delete/"]:
            self.assertNotContains(self.client.get(url), key)
        for endpoint in ["change", "delete", "history"]:
            response = self.client.get(f"{path}{self.user.pk}/{endpoint}/")
            self.assertNotIn(key.encode(), response.content)
        revoke = f"{path}{self.user.pk}/revoke/"
        page = self.client.get(revoke)
        self.assertNotContains(page, key)
        Token.objects.filter(user=self.user).delete()
        Token.objects.create(user=self.user)
        self.assertEqual(
            self.client.post(revoke, {"approval": page.context["approval"]}).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                revoke, {"approval": self.client.get(revoke).context["approval"]}
            ).status_code,
            302,
        )
        self.assertFalse(Token.objects.filter(user=self.user).exists())

    @patch("studio.gemini.check_models")
    def test_route_preview_and_consent(self, check):
        path = f"/admin/studio/pipeline/{self.pipeline.pk}/change/"
        data = {
            k: getattr(self.pipeline, k)
            for k in [
                "name",
                "analyzer",
                "generator",
                "template",
                "daily_limit",
                "google_model",
                "enabled",
            ]
        }
        relay = data | {"channel": "relay", "relay": self.site.pk}
        blocked = self.client.post(path, relay)
        self.assertContains(blocked, 'data-current="demo"')
        self.assertContains(blocked, "请核对中转站身份")
        self.assertEqual(self.client.post(path, relay | {"confirm_live": "on"}).status_code, 302)
        self.assertEqual(Pipeline.objects.get().mode, "relay")
        self.assertContains(self.client.post(path, data | {"channel": "demo"}), "请核对切换")
        self.assertContains(
            self.client.post(path, data | {"channel": "openai", "confirm_live": "on"}),
            "尚未在服务器启用",
        )
        self.assertEqual(
            self.client.post(
                path,
                data
                | {"channel": "gemini", "google_key": "example", "_prepare": "1", "name": "未提交"},
            ).status_code,
            302,
        )
        check.assert_called_once()
        active = Pipeline.objects.get()
        self.assertEqual(active.mode, "relay")
        self.assertEqual(active.name, self.pipeline.name)
        self.assertFalse(active.use_google)

    def test_job_investigation(self):
        job = Job.objects.create(
            owner=self.user,
            key=uuid4(),
            fingerprint="fixture",
            mode="relay",
            parameters={"recipient": "测试站"},
        )
        Frame.objects.create(job=job, number=0, state="failed")
        Frame.objects.create(job=job, number=1, state="done", feedback="脸不像")
        Entry.objects.create(owner=self.user, delta=1, reason="生成失败退回", job_id=job.pk)
        path = "/admin/studio/job/"
        self.assertContains(
            self.client.get(path + "?result=failed&q=" + str(job.pk)[:8]), "失败 1 张"
        )
        view = self.client.get(path + str(job.pk) + "/change/")
        self.assertContains(view, "脸不像")
        self.assertContains(view, "生成失败退回")
        self.assertNotContains(view, self.user.email)
        self.client.force_login(User.objects.create_user("reader", is_staff=True))
        self.assertEqual(self.client.get(path + str(job.pk) + "/change/").status_code, 403)
        self.assertNotContains(self.client.get("/admin/"), "测试站")
