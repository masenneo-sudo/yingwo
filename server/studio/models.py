import hashlib
import json
import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from . import gemini


class Invite(models.Model):
    code = models.CharField(max_length=64, unique=True)
    remaining = models.PositiveIntegerField(default=1)
    credits = models.PositiveIntegerField(default=10)
    expires = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "邀请码"


class Challenge(models.Model):
    email = models.EmailField(unique=True)
    digest = models.CharField(max_length=128)
    sent = models.DateTimeField(default=timezone.now)
    tries = models.PositiveIntegerField(default=0)


class Wallet(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    credits = models.PositiveIntegerField(default=10)

    class Meta:
        verbose_name_plural = "用户额度"


class Relay(models.Model):
    name = models.CharField(
        "中转站名称", max_length=64, help_text="使用真实服务商名称，用户授权时会显示名称和域名。"
    )
    protocol = models.CharField(
        "接口格式",
        max_length=12,
        choices=[("openai", "OpenAI 兼容 · 图片编辑"), ("gemini", "Gemini 兼容 · generateContent")],
        default="openai",
    )
    base_url = models.URLField(
        "Base URL",
        max_length=255,
        help_text="例如 https://api.example.com/v1 或 https://api.example.com/v1beta。填写完整接口前缀，勿含密钥。",
    )
    generator = models.CharField(
        "生图模型 ID", max_length=80, help_text="按中转站文档填写，Gemini 请省略 models/。"
    )
    analyzer = models.CharField(
        "参考图解析模型 ID",
        max_length=80,
        blank=True,
        help_text="可留空，用户手填风格。启用时使用本站的 chat/completions 或 generateContent。",
    )
    secret = models.TextField(editable=False)
    bearer = models.BooleanField(
        "Gemini 使用 Bearer 认证",
        default=False,
        help_text="Gemini 默认使用 x-goog-api-key。OpenAI 始终使用 Bearer。",
    )
    repeat_image = models.BooleanField(
        "多图重复使用 image 字段",
        default=False,
        help_text="OpenAI 多图默认使用 image[]，单图使用 image。",
    )
    size = models.CharField(
        "OpenAI 输出尺寸",
        max_length=12,
        choices=[(s, s) for s in ("1024x1536", "1024x1024", "960x1280", "auto")],
        blank=True,
        help_text="留空使用中转站默认值。Gemini 固定请求 3∶4、1K。",
    )

    class Meta:
        verbose_name = verbose_name_plural = "第三方生图中转站"

    @property
    def recipient(self):
        return f"{self.name}（{urlsplit(self.base_url).hostname}）"

    @property
    def consent_version(self):
        snapshot = [
            self.pk,
            self.name,
            self.protocol,
            self.base_url,
            self.generator,
            self.analyzer,
            self.secret,
            self.bearer,
            self.repeat_image,
            self.size,
        ]
        digest = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
        return "r1-" + digest[:29]

    def __str__(self):
        return f"{self.recipient} · {self.generator}"


class Pipeline(models.Model):
    relay = models.ForeignKey(
        Relay,
        verbose_name="第三方生图中转站",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="留空使用原有官方或演示配置。选择中转站时请关闭下方的 Google 官方开关。",
    )
    name = models.CharField(max_length=64, default="默认写真")
    enabled = models.BooleanField(default=True)
    use_google = models.BooleanField(
        "启用 Google Gemini",
        default=False,
        help_text="同时切换参考图解析和写真生成。关闭后恢复服务器默认模式。",
    )
    google_model = models.CharField(
        "Google 生图模型",
        max_length=64,
        choices=list(gemini.MODELS.items()),
        default="gemini-nano-banana-3",
    )
    google_secret = models.TextField(editable=False, blank=True, default="")
    analyzer = models.CharField(max_length=64, default="gpt-5.4-mini")
    generator = models.CharField(
        max_length=64,
        choices=[(m, m) for m in ("gpt-image-2.6-flare", "gpt-image-2.6-sunburst")],
        default="gpt-image-2.6-flare",
    )
    template = models.TextField(default="自然摄影风格。保留真实皮肤质感，光线可信，避免过度磨皮。")
    daily_limit = models.PositiveIntegerField("每日最多出片项（含失败）", default=100)

    @property
    def mode(self):
        if self.relay_id:
            return "relay"
        return "gemini" if self.use_google else settings.AI_MODE

    @property
    def image_model(self):
        if self.relay_id:
            return self.relay.generator
        return self.google_model if self.use_google else self.generator

    @property
    def consent_version(self):
        if self.relay_id:
            return self.relay.consent_version
        return "v2-gemini" if self.use_google else "v1-" + self.mode

    class Meta:
        verbose_name_plural = "模型与提示词配置"

    def __str__(self):
        return self.name


class Portrait(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=16)
    photo = models.FileField(upload_to="profiles/")
    saved = models.BooleanField()
    created = models.DateTimeField(auto_now_add=True)


class Job(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    mode = models.CharField(max_length=12)
    generator = models.CharField(max_length=80)
    template = models.TextField()
    parameters = models.JSONField()
    inputs = models.ManyToManyField(Portrait)
    created = models.DateTimeField(auto_now_add=True)
    cancelled = models.BooleanField(default=False)

    class Meta:
        constraints = (models.UniqueConstraint(fields=["owner", "key"], name="one_job_per_key"),)
        verbose_name_plural = "创作任务"


class Frame(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="frames")
    number = models.PositiveSmallIntegerField()
    state = models.CharField(max_length=16, default="queued", db_index=True)
    started = models.DateTimeField(null=True)
    photo = models.FileField(upload_to="works/", blank=True)
    usage = models.JSONField(default=dict)
    feedback = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["number"]  # noqa: RUF012
        verbose_name_plural = "出片明细与反馈"


class Entry(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    delta = models.IntegerField()
    reason = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)
    job_id = models.UUIDField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "额度流水"


class Receipt(models.Model):
    recipient = models.CharField(max_length=340, blank=True, null=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    action = models.CharField(max_length=24)
    mode = models.CharField(max_length=16)
    version = models.CharField(max_length=32)
    created = models.DateTimeField(auto_now_add=True)


class Disposal(models.Model):
    path = models.CharField(max_length=512, unique=True)
    created = models.DateTimeField(auto_now_add=True)
