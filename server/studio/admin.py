import secrets
from copy import copy
from typing import ClassVar

import httpx
from cryptography.fernet import InvalidToken
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.views.decorators.debug import sensitive_post_parameters
from rest_framework.authtoken.admin import TokenAdmin
from rest_framework.authtoken.models import Token, TokenProxy

from . import gemini, relay
from .models import Challenge, Entry, Frame, Invite, Job, Pipeline, Relay, Wallet

admin.site.site_title = "映时管理"
admin.site.index_title = "工作室概览"
admin.site.site_url = None
admin.site.site_header = "映时"
admin.site.unregister(TokenProxy)


def identity(user):
    if "@" in user.email:
        local, domain = user.email.rsplit("@", 1)
        return f"{local[:2]}••@{domain}"
    return f"访客 #{user.pk}"


admin.site.unregister(User)


@admin.register(User)
class Accounts(UserAdmin):
    list_display = ("member", "is_active", "is_staff", "last_login")
    search_fields = ("username", "email")

    @admin.display(description="账号")
    def member(self, obj):
        return obj.username if obj.is_staff else identity(obj)

    def get_deleted_objects(self, objs, request):
        # Django includes the string representation of related tokens in its cascade preview.
        users = list(objs)
        keys = set(Token.objects.filter(user__in=users).values_list("key", flat=True))
        rows, counts, permissions, protected = super().get_deleted_objects(users, request)

        def redact(items):
            return [
                redact(v)
                if isinstance(v, list)
                else "App 登录凭据（将撤销）"
                if any(key in str(v) for key in keys)
                else v
                for v in items
            ]

        return redact(rows), counts, permissions, redact(protected)


@admin.register(TokenProxy)
class Sessions(TokenAdmin):
    # Use the user ID for every URL. Do not expose token __str__, even in confirmation pages.
    list_display = ("account", "suffix", "issued")
    list_display_links = None
    search_fields = ("user__email",)
    search_help_text = "按邮箱查找。撤销后，用户需要重新登录。"

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    has_delete_permission = has_change_permission

    def get_actions(self, request):
        return {}

    def get_urls(self):
        return [
            path(
                "<int:uid>/revoke/",
                self.admin_site.admin_view(self.revoke),
                name="still_revoke",
            ),
            *super().get_urls(),
        ]

    def get_object(self, request, object_id, from_field=None):
        # The default detail/history views interpolate the complete credential.
        raise PermissionDenied

    @admin.display(description="用户")
    def account(self, obj):
        return identity(obj.user)

    @admin.display(description="登录凭据")
    def suffix(self, obj):
        return "••••" + obj.key[-4:]

    @admin.display(description="签发时间 · UTC")
    def issued(self, obj):
        return format_html(
            '{}　<a href="{}">撤销登录</a>',
            obj.created.strftime("%Y-%m-%d %H:%M"),
            reverse("admin:still_revoke", args=[obj.user_id]),
        )

    @transaction.atomic
    def revoke(self, request, uid):
        if not request.user.is_superuser:
            raise PermissionDenied

        token = get_object_or_404(TokenProxy.objects.select_for_update(), user_id=uid)
        fingerprint = salted_hmac("still-revoke", token.key).hexdigest()
        if request.method == "POST":
            try:
                approved = signing.loads(
                    request.POST.get("approval", ""), salt="still-revoke", max_age=600
                )
            except signing.BadSignature as exc:
                raise PermissionDenied from exc
            if approved != [uid, fingerprint]:
                raise PermissionDenied
            self.log_change(request, token.user, "撤销 App 登录")
            self.delete_model(request, token)
            self.message_user(request, "已撤销该用户的 App 登录")
            return HttpResponseRedirect(reverse("admin:authtoken_tokenproxy_changelist"))
        return render(
            request,
            "admin/studio/revoke.html",
            {
                **self.admin_site.each_context(request),
                "title": "撤销登录",
                "identity": identity(token.user),
                "approval": signing.dumps([uid, fingerprint], salt="still-revoke"),
            },
        )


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
        initial = {}
        if request.GET.get("member", "").isdecimal() and len(request.GET["member"]) <= 10:
            member = User.objects.filter(pk=request.GET["member"], is_staff=False).first()
            if member:
                initial["email"] = member.email
        form = CodeForm(request.POST if request.method == "POST" else None, initial=initial)
        context = {
            **self.admin_site.each_context(request),
            "form": form,
            "title": "App 登录码",
        }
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

    list_display = ("invitation", "availability", "left", "initial", "deadline")

    @admin.display(description="邀请码")
    def invitation(self, obj):
        return obj.code

    @admin.display(description="剩余次数")
    def left(self, obj):
        return obj.remaining

    @admin.display(description="初始额度")
    def initial(self, obj):
        return f"{obj.credits} 张"

    @admin.display(description="有效期 · UTC")
    def deadline(self, obj):
        return obj.expires or "长期"

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        labels = {
            "code": "邀请码",
            "remaining": "剩余次数",
            "credits": "初始额度",
            "expires": "过期时间",
        }
        if db_field.name in labels:
            kwargs["label"] = labels[db_field.name]
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    search_fields = ("code",)

    @admin.display(description="状态")
    def availability(self, obj):
        if obj.expires and obj.expires <= timezone.now():
            return "已过期"
        return "可邀请" if obj.remaining else "已用完"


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
                    "test_connection",
                    "无法读取模型列表。请核对公网 HTTPS 地址、网络和返回格式。",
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
        (
            "OpenAI 图片编辑选项",
            {"classes": ("collapse",), "fields": ("repeat_image", "size")},
        ),
    )

    @admin.display(description="渠道状态")
    def in_use(self, obj):
        return "使用中" if obj.pipeline_set.exists() else "未选用"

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
    channel = forms.ChoiceField(
        label="选择生图渠道",
        required=False,
        widget=forms.RadioSelect,
        choices=[
            ("demo", "演示样片"),
            ("gemini", "Google 官方"),
            ("openai", "OpenAI 官方"),
            ("relay", "第三方中转站"),
        ],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # ModelForm validation mutates instance before the invalid form is rendered.
        self.live = copy(self.instance)
        self.initial["channel"] = self.instance.mode
        self.fields["relay"].help_text = "只在选择第三方中转站时向该站发送照片。"
        self.fields["use_google"].widget = forms.HiddenInput()
        self.fields["use_google"].help_text = ""
        self.fields["channel"].help_text = (
            "服务器基础模式为演示样片。启用 OpenAI 官方需要在服务器配置密钥及邮箱登录。"
            if settings.AI_MODE == "demo"
            else "服务器基础模式为 OpenAI 官方。演示样片需在服务器开启。"
        )
        if self.is_bound and self.data.get("channel"):
            self.data = self.data.copy()
            if "_prepare" in self.data and self.instance.mode != "gemini":
                self.data["channel"] = self.instance.mode
                for field in (
                    "enabled",
                    "name",
                    "daily_limit",
                    "template",
                    "analyzer",
                    "generator",
                ):
                    if field == "enabled" and not self.instance.enabled:
                        self.data.pop("enabled", None)
                    else:
                        self.data[field] = str(getattr(self.instance, field))
                self.data["relay"] = str(self.instance.relay_id or "")
            channel = self.data.get("channel")
            self.data["use_google"] = "True" if channel == "gemini" else "False"
            if channel != "relay":
                self.data["relay"] = ""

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
        label="确认切换渠道或模型",
        required=False,
        help_text="切换前请确认付费项目、可用地区、数据处理与预算。仅为核验过身份的受邀用户签发登录码。",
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
        channel = values.get("channel")
        if channel and channel not in (settings.AI_MODE, "gemini", "relay"):
            self.add_error("channel", "该渠道尚未在服务器启用。")
        if channel == "relay" and not site:
            self.add_error("relay", "请选择已保存的第三方中转站。")
        if (
            channel
            and (
                (self.instance.mode != channel and channel not in ("relay", "gemini"))
                or (active and self.instance.google_model != model)
                or (channel == "openai" and self.instance.generator != values.get("generator"))
            )
            and not values.get("confirm_live")
        ):
            self.add_error("confirm_live", "请核对切换前后的渠道、费用与接收方。")
        if site and active:
            self.add_error("use_google", "请关闭 Google 官方开关，或将第三方中转站留空。")
        if site and self.instance.relay_id != site.pk and not values.get("confirm_live"):
            self.add_error(
                "confirm_live",
                "请核对中转站身份、照片留存规则和费用，确认开启真实调用。",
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
        "config_name",
        "accepting",
        "mode_label",
        "relay",
        "model_label",
        "key_status",
        "daily_limit",
    )
    readonly_fields = ("mode_label", "key_status")
    fieldsets = (
        (None, {"fields": ("enabled", "channel", "use_google")}),
        (
            "第三方中转站",
            {
                "description": "第三方渠道会接收用户授权的本人照和描述。使用前请核对中转站隐私政策、上游服务商、价格与多图编辑能力。可点击下方加号新建配置。",
                "fields": ("relay",),
                "classes": ("for-relay",),
            },
        ),
        (
            "Google Gemini",
            {
                "classes": ("for-gemini",),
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
        ("OpenAI", {"classes": ("for-openai",), "fields": ("analyzer", "generator")}),
        (
            "工作室设置",
            {"fields": ("daily_limit", "name", "template"), "classes": ("collapse",)},
        ),
        (None, {"fields": ("confirm_live",)}),
    )

    @admin.display(description="配置名称")
    def config_name(self, obj):
        return obj.name

    @admin.display(description="接单状态")
    def accepting(self, obj):
        return "接单中" if obj.enabled else "已暂停"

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
        return super().changeform_view(
            request, object_id, form_url, {"base_mode": settings.AI_MODE}
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if form.checked:
            self.message_user(
                request,
                "Google 生图与解析模型均可查询。未发送照片或发起生图。",
                messages.SUCCESS,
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


MODES = {
    "demo": "演示样片",
    "gemini": "Google 官方",
    "openai": "OpenAI 官方",
    "relay": "第三方中转站",
}
STATES = {
    "queued": "排队中",
    "running": "生成中",
    "checking": "待核实",
    "done": "已完成",
    "failed": "失败 · 已返还",
    "cancelled": "已取消",
    "deleted": "已删除",
}


def summary(frames):
    states = [f.state for f in frames]
    if "checking" in states:
        return "待核实"
    if "failed" in states:
        return f"失败 {states.count('failed')} 张 · 已退"
    if "cancelled" in states:
        return "已取消"
    if "running" in states or "queued" in states:
        return f"生成中 · {states.count('done')}/{len(states)}"
    return "已完成" if states else "暂无结果"


class ModeFilter(admin.SimpleListFilter):
    title = "渠道"
    parameter_name = "mode"

    def lookups(self, request, model_admin):
        return list(MODES.items())

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(mode=self.value())
        return queryset


class ResultFilter(admin.SimpleListFilter):
    title = "出片结果"
    parameter_name = "result"

    def lookups(self, request, model_admin):
        return [
            ("checking", "待核实"),
            ("failed", "有失败"),
            ("running", "生成中"),
            ("cancelled", "已取消"),
        ]

    def queryset(self, request, queryset):
        state = self.value()
        if state:
            return queryset.filter(
                frames__state__in=[state, "queued"] if state == "running" else [state]
            ).distinct()
        return queryset


@admin.register(Job)
class Jobs(ReadOnly):
    list_display = ("number", "member", "result", "channel", "time")
    list_select_related = ("owner",)
    list_filter = (ResultFilter, ModeFilter)
    search_fields = ("id", "owner__email", "owner__username")
    search_help_text = "搜索任务编号或用户邮箱"
    ordering = ("-created",)
    list_per_page = 30

    def get_search_results(self, request, queryset, search_term):
        return super().get_search_results(request, queryset, search_term.removeprefix("#"))

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("frames")

    @admin.display(description="任务编号")
    def number(self, obj):
        return "#" + str(obj.pk)[:8]

    @admin.display(description="用户")
    def member(self, obj):
        return identity(obj.owner)

    @admin.display(description="出片结果")
    def result(self, obj):
        return summary(obj.frames.all())

    @admin.display(description="渠道与模型")
    def channel(self, obj):
        return MODES.get(obj.mode, obj.mode) + (" · " + obj.generator if obj.mode != "demo" else "")

    @admin.display(description="发起时间 · UTC", ordering="created")
    def time(self, obj):
        return obj.created.strftime("%m-%d %H:%M")

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        if not obj or not self.has_view_permission(request, obj):
            raise PermissionDenied
        frames = [(f, STATES.get(f.state, f.state)) for f in obj.frames.all()]
        entries = (
            Entry.objects.filter(job_id=obj.pk, owner=obj.owner).order_by("pk")
            if request.user.has_perm("studio.view_entry")
            else None
        )
        return render(
            request,
            "admin/studio/job/detail.html",
            {
                **self.admin_site.each_context(request),
                "title": "创作任务 " + self.number(obj),
                "job": obj,
                "member": identity(obj.owner),
                "channel": self.channel(obj),
                "result": self.result(obj),
                "frames": frames,
                "entries": entries,
                "can_view_frames": request.user.has_perm("studio.view_frame"),
                "back": reverse("admin:studio_job_changelist")
                + "?"
                + request.GET.get("_changelist_filters", ""),
            },
        )


@admin.register(Frame)
class Frames(ReadOnly):
    list_display = ("short_id", "task", "status", "started", "feedback")
    fields = ("id", "task", "status", "started", "error", "feedback", "usage")
    readonly_fields = ("task", "status")
    list_filter = ("state", "feedback")
    search_fields = ("id", "job__id", "job__owner__email")
    ordering = ("-job__created", "number")

    @admin.display(description="出片编号")
    def short_id(self, obj):
        return "#" + str(obj.id)[:8]

    @admin.display(description="所属任务")
    def task(self, obj):
        return task_link(obj.job_id)

    @admin.display(description="状态")
    def status(self, obj):
        return STATES.get(obj.state, obj.state)


def task_link(pk):
    if pk:
        return format_html(
            '<a href="{}">#{}</a>',
            reverse("admin:studio_job_change", args=[pk]),
            str(pk)[:8],
        )
    return "—"


@admin.register(Entry)
class Entries(ReadOnly):
    list_display = ("member", "amount", "description", "task", "created")
    fields = ("member", "amount", "description", "task", "created")
    readonly_fields = fields
    list_select_related = ("owner",)
    search_fields = ("owner__email", "job_id")
    ordering = ("-pk",)

    @admin.display(description="用户")
    def member(self, obj):
        return identity(obj.owner)

    @admin.display(description="变动", ordering="delta")
    def amount(self, obj):
        return f"{obj.delta:+} 张"

    @admin.display(description="原因")
    def description(self, obj):
        return obj.reason.split(" · 批次")[0]

    @admin.display(description="任务")
    def task(self, obj):
        return task_link(obj.job_id)


@admin.register(Wallet)
class Wallets(ReadOnly):
    list_display = ("member", "balance", "recent")

    def change_view(self, request, object_id, form_url="", extra_context=None):
        item = self.get_object(request, object_id)
        if not item or not self.has_view_permission(request, item):
            raise PermissionDenied
        return render(
            request,
            "admin/studio/wallet/detail.html",
            {
                **self.admin_site.each_context(request),
                "title": "用户与额度",
                "wallet": item,
                "member": identity(item.user),
                "can_grant": self.has_grant_permission(request),
                "manual": request.user.is_superuser and settings.MANUAL_CODES,
                "entries": Entry.objects.filter(owner=item.user).order_by("-pk")[:10]
                if request.user.has_perm("studio.view_entry")
                else None,
            },
        )

    fields = ("member", "balance", "recent")
    readonly_fields = fields

    @admin.display(description="可用额度", ordering="credits")
    def balance(self, obj):
        return f"{obj.credits} 张"

    actions = ("grant",)
    search_fields = ("user__email", "user__username")
    list_select_related = ("user",)

    @admin.display(description="用户")
    def member(self, obj):
        return identity(obj.user)

    @admin.display(description="任务")
    def recent(self, obj):
        return format_html(
            '<a href="{}?owner__id__exact={}">查看任务</a>',
            reverse("admin:studio_job_changelist"),
            obj.user_id,
        )

    @admin.action(description="补发额度 · 每人 10 张", permissions=["grant"])
    @transaction.atomic
    def grant(self, request, queryset):
        ids = sorted(queryset.values_list("pk", flat=True))
        if not ids:
            return
        ticket = request.POST.get("ticket")
        if not ticket:
            return render(
                request,
                "admin/studio/wallet/grant.html",
                {
                    **self.admin_site.each_context(request),
                    "title": "确认补发额度",
                    "wallets": [
                        (w.pk, w.user.email or identity(w.user))
                        for w in queryset.select_related("user")
                    ],
                    "total": len(ids) * 10,
                    "ticket": signing.dumps(
                        [request.user.pk, ids, secrets.token_hex(12)], salt="grant"
                    ),
                },
            )
        try:
            actor, approved, batch = signing.loads(ticket, salt="grant", max_age=600)
        except signing.BadSignature as exc:
            raise PermissionDenied from exc
        if approved != ids or actor != request.user.pk:
            raise PermissionDenied
        wallets = list(Wallet.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
        marker = " · 批次" + batch
        if (
            len(wallets) != len(ids)
            or Entry.objects.filter(owner_id=wallets[0].user_id, reason__endswith=marker).exists()
        ):
            self.message_user(request, "本批次已处理或名单有变，未重复发放。", messages.WARNING)
            return
        reason = request.POST.get("reason", "").strip()[:24] or "内测补发"
        for wallet in wallets:
            wallet.credits += 10
            wallet.save(update_fields=["credits"])
            Entry.objects.create(
                owner_id=wallet.user_id,
                delta=10,
                reason=f"管理员补发 · {actor} · {reason}{marker}",
            )
            self.log_change(request, wallet, f"补发 10 张 · {reason}")
        self.message_user(request, f"已为 {len(ids)} 人补发 {len(ids) * 10} 张，已记录流水。")

    def has_grant_permission(self, request):
        return request.user.is_superuser
