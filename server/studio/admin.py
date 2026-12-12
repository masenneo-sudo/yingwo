import secrets
from typing import ClassVar

import httpx
from cryptography.fernet import InvalidToken
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import render
from django.urls import path
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters

from . import gemini, relay
from .models import Challenge, Entry, Frame, Invite, Job, Pipeline, Relay, Wallet

admin.site.site_header = "映时  ·  STILL"
admin.site.site_title = "映时管理"
admin.site.index_title = "工作室管理"


class CodeForm(forms.Form):
    email = forms.EmailField(label="用户邮箱", max_length=254)


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    def get_urls(self):
        return [
            path("issue/", self.admin_site.admin_view(self.issue), name="still_code")
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, {"manual_codes": settings.MANUAL_CODES})

    def issue(self, request):
        if not request.user.is_superuser or not settings.MANUAL_CODES:
            raise PermissionDenied
        form = CodeForm(request.POST if request.method == "POST" else None)
        context = {**self.admin_site.each_context(request), "form": form, "title": "App 登录码"}
        if form.is_valid():
            email = form.cleaned_data["email"].lower()
            if User.objects.filter(email__iexact=email, is_staff=True).exists():
                raise PermissionDenied
            code = f"{secrets.randbelow(100000000):08d}"
            Challenge.objects.update_or_create(
                email=email,
                defaults={
                    "digest": make_password(code),
                    "sent": timezone.now(),
                    "tries": 0,
                },
            )
            context.update(email=email, code=code)
        return render(request, "admin/studio/invite/issue.html", context)

    list_display = ("code", "remaining", "credits", "expires")


class RelayForm(forms.ModelForm):
    api_key = forms.CharField(
        label="中转站专用 API Key",
        required=False,
        max_length=512,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "size": 46}),
        help_text="仅使用该站签发的密钥。加密保存，编辑时留空保留。更换地址必须重新填写。",
    )
    test_connection = forms.BooleanField(
        label="保存时查询模型列表",
        required=False,
        help_text="向该域名发送本站密钥并查询 GET /models，不上传照片。仅支持生图的站点可不勾选。",
    )

    class Meta:
        model = Relay
        fields = "__all__"

    def clean(self):
        values = super().clean()
        site = self.instance
        if site.pk and site.pipeline_set.exists() and set(self.changed_data) - {"test_connection"}:
            raise forms.ValidationError(
                "该站正在使用。请先在模型配置中取消选择，或新建另一条配置后切换。"
            )
        for field in ("generator", "analyzer"):
            model = values.get(field)
            if model and (
                not relay.MODEL.fullmatch(model)
                or (values.get("protocol") == "gemini" and model.startswith("models/"))
            ):
                self.add_error(field, "请填写有效的模型 ID，Gemini 请去掉 models/。")
        if self.errors:
            return values
        try:
            base = values["base_url"] = relay.normalize(values["base_url"], values["protocol"])
        except ValueError:
            self.add_error(
                "base_url",
                "请填写公网 HTTPS 接口前缀，例如 https://api.example.com/v1，不含具体方法、参数或密钥。",
            )
            return values
        key = values.get("api_key")
        if key:
            if not key.isascii() or not key.isprintable() or " " in key:
                self.add_error("api_key", "密钥格式无效。")
                return values
            site.secret = relay.cipher(base).encrypt(key.encode()).decode()
        elif not site.secret or site.base_url != base:
            self.add_error("api_key", "请为该地址填写对应的中转站密钥。")
            return values
        self.listed = None
        if values.get("test_connection"):
            candidate = Relay(
                **{f: values[f] for f in ("base_url", "protocol", "generator", "bearer")},
                secret=site.secret,
            )
            try:
                self.listed = relay.check(candidate)
            except httpx.HTTPStatusError as exc:
                self.add_error(
                    "test_connection",
                    f"模型查询返回 HTTP {exc.response.status_code}。请核对地址、密钥和接口权限。",
                )
            except (InvalidToken, ValueError, httpx.RequestError, TypeError):
                self.add_error(
                    "test_connection", "无法读取模型列表。请核对公网 HTTPS 地址、网络和返回格式。"
                )
        return values


@admin.register(Relay)
class RelayAdmin(admin.ModelAdmin):
    form = RelayForm
    list_display = ("name", "protocol", "base_url", "generator", "analyzer", "in_use")
    list_filter = ("protocol",)
    fieldsets = (
        (
            "服务与模型",
            {
                "description": "可为同一站点保存多组模型。保存后到「模型与提示词配置」选择一组启用。",
                "fields": ("name", "protocol", "base_url", "generator", "analyzer"),
            },
        ),
        ("认证与验证", {"fields": ("api_key", "bearer", "test_connection")}),
        ("OpenAI 图片编辑选项", {"classes": ("collapse",), "fields": ("repeat_image", "size")}),
    )

    @admin.display(boolean=True, description="已选用")
    def in_use(self, obj):
        return obj.pipeline_set.exists()

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    has_view_permission = has_change_permission

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and (not obj or not obj.pipeline_set.exists())

    @method_decorator(sensitive_post_parameters("api_key"))
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if form.listed is not None:
            self.message_user(
                request,
                "已查询到该生图模型，尚未验证出图。"
                if form.listed
                else "已连接，但列表中未找到所填模型，请核对模型 ID 和权限。",
                messages.SUCCESS if form.listed else messages.WARNING,
            )


class PipelineForm(forms.ModelForm):
    google_key = forms.CharField(
        label="Gemini API Key",
        required=False,
        max_length=512,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "size": 44}),
        help_text="仅提交新密钥时填写。加密保存，留空保留原值。保存新密钥时会向 Google 查询模型，不传照片。",
    )
    remove_key = forms.BooleanField(
        label="清除后台保存的密钥",
        required=False,
        help_text="请先关闭 Gemini。服务器环境变量不受影响。",
    )
    confirm_live = forms.BooleanField(
        label="确认开启真实调用",
        required=False,
        help_text="首次启用时勾选。我已确认付费项目、可用地区、数据处理与预算。仅为核验过身份的受邀用户签发登录码。",
    )
    check_google = forms.BooleanField(
        label="保存时测试 Google 连接",
        required=False,
        help_text="检查生图和解析模型的访问权限，不生成图片，不校验付费额度。",
    )

    class Meta:
        model = Pipeline
        fields = "__all__"
        labels: ClassVar = {
            "enabled": "允许接单",
            "name": "配置名称",
            "template": "写真提示词",
            "analyzer": "OpenAI 解析模型",
            "generator": "OpenAI 生图模型",
        }

    def clean(self):
        values = super().clean()
        key = values.get("google_key")
        active = values.get("use_google")
        model = values.get("google_model")
        site = values.get("relay")
        if site and active:
            self.add_error("use_google", "请关闭 Google 官方开关，或将第三方中转站留空。")
        if site and self.instance.relay_id != site.pk and not values.get("confirm_live"):
            self.add_error(
                "confirm_live", "请核对中转站身份、照片留存规则和费用，确认开启真实调用。"
            )
        switching = active and not self.instance.use_google
        if switching and not values.get("confirm_live"):
            self.add_error("confirm_live", "请先确认付费项目和用户授权条件。")
        if values.get("remove_key"):
            if key or active:
                self.add_error("remove_key", "清除前请先关闭 Gemini 并留空密钥。")
            else:
                self.instance.google_secret = ""
        elif key:
            if not key.isascii() or not key.isprintable() or " " in key:
                self.add_error("google_key", "密钥格式无效。")
            else:
                self.instance.google_secret = gemini.cipher().encrypt(key.encode()).decode()
        self.checked = False
        if not self.errors and (
            key
            or values.get("check_google")
            or switching
            or (active and model != self.instance.google_model)
        ):
            try:
                credential = gemini.key_for(self.instance)
                if not credential:
                    self.add_error("google_key", "请先配置 Gemini API Key。")
                else:
                    gemini.check_models(model, credential)
                    self.checked = True
            except httpx.HTTPStatusError as exc:
                self.add_error(
                    "google_key",
                    f"Google 返回 HTTP {exc.response.status_code}，请检查密钥、模型权限和服务地区。未保存更改。",
                )
            except (ValueError, InvalidToken, httpx.RequestError, KeyError, TypeError):
                self.add_error("google_key", "Google 模型检查失败。请核对密钥和网络，未保存更改。")
        return values


@admin.register(Pipeline)
class PipelineAdmin(admin.ModelAdmin):
    form = PipelineForm
    list_display = (
        "name",
        "enabled",
        "mode_label",
        "relay",
        "model_label",
        "key_status",
        "daily_limit",
    )
    readonly_fields = ("mode_label", "key_status")
    fieldsets = (
        (None, {"fields": ("name", "enabled", "mode_label", "daily_limit", "template")}),
        (
            "生图渠道",
            {
                "description": "第三方渠道会接收用户授权的本人照和描述。使用前请核对中转站隐私政策、上游服务商、价格与多图编辑能力。可点击下方加号新建配置。",
                "fields": ("relay", "use_google", "confirm_live"),
            },
        ),
        (
            "Google Gemini",
            {
                "description": f"参考图由 {gemini.ANALYZER} 解析。每组生成两张 3∶4 竖图，每张最多使用四张本人照。每日解析次数与出片张数共用上限值，分别计数。先保存密钥，再按需启用。关闭后恢复 {settings.AI_MODE}。",
                "fields": (
                    "google_model",
                    "key_status",
                    "google_key",
                    "check_google",
                    "remove_key",
                ),
            },
        ),
        ("OpenAI", {"classes": ("collapse",), "fields": ("analyzer", "generator")}),
    )

    @admin.display(description="运行模式")
    def mode_label(self, obj):
        return {
            "demo": "演示样片",
            "openai": "OpenAI",
            "gemini": "Google Gemini",
            "relay": "第三方中转站",
        }[obj.mode]

    @admin.display(description="当前生图模型")
    def model_label(self, obj):
        return "固定样片" if obj.mode == "demo" else obj.image_model

    @admin.display(description="Google 密钥")
    def key_status(self, obj):
        if obj.google_secret:
            return "已加密保存"
        return "使用服务器配置" if settings.GEMINI_API_KEY else "未配置"

    @method_decorator(sensitive_post_parameters("google_key"))
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if form.checked:
            self.message_user(
                request, "Google 生图与解析模型均可查询。未发送照片或发起生图。", messages.SUCCESS
            )

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser and not Pipeline.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Job)
class Jobs(ReadOnly):
    list_display = fields = (
        "id",
        "owner",
        "mode",
        "recipient",
        "generator",
        "created",
        "cancelled",
    )

    @admin.display(description="接收方")
    def recipient(self, obj):
        return obj.parameters.get("recipient", obj.mode)

    list_filter = ("mode", "generator", "created")
    search_fields = ("id", "owner__username")


@admin.register(Frame)
class Frames(ReadOnly):
    list_display = ("id", "job_id", "state", "started", "error", "feedback")
    fields = (*list_display, "usage")
    list_filter = ("state", "feedback")


@admin.register(Entry)
class Entries(ReadOnly):
    list_display = ("owner", "delta", "created", "reason", "job_id")


@admin.register(Wallet)
class Wallets(ReadOnly):
    list_display = ("user", "credits")
    actions = ("grant",)

    @admin.action(description="给选中用户各补发 10 张额度", permissions=["grant"])
    @transaction.atomic
    def grant(self, request, queryset):
        for wallet in queryset.select_for_update():
            wallet.credits += 10
            wallet.save()
            Entry.objects.create(
                owner=wallet.user, delta=10, reason=f"管理员补发 · {request.user.pk}"
            )
        self.message_user(request, "已记录额度流水", messages.SUCCESS)

    def has_grant_permission(self, request):
        return request.user.is_superuser
