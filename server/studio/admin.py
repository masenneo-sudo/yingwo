import secrets
from django import forms
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import path
from django.utils import timezone
from .models import Challenge
from django.contrib import admin, messages
from django.db import transaction
from .models import Entry, Frame, Invite, Job, Pipeline, Wallet

admin.site.site_header = "映时  ·  STILL"
admin.site.site_title = "映时管理"
admin.site.index_title = "工作室管理"


class CodeForm(forms.Form):
    email = forms.EmailField(label="用户邮箱", max_length=254)


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    def get_urls(self):
        return [path("issue/", self.admin_site.admin_view(self.issue), name="still_code")] + super().get_urls()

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
            Challenge.objects.update_or_create(email=email,defaults={
                "digest": make_password(code), "sent":timezone.now(), "tries":0,
            })
            context.update(email=email, code=code)
        return render(request, "admin/studio/invite/issue.html", context)

    list_display = ("code", "remaining", "credits", "expires")


@admin.register(Pipeline)
class PipelineAdmin(admin.ModelAdmin):
    list_display = ("name", "enabled", "analyzer", "generator", "daily_limit")

    def has_add_permission(self, request):
        return not Pipeline.objects.exists() and super().has_add_permission(request)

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
    list_display = fields = ("id", "owner", "mode", "generator", "created", "cancelled")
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
    actions = ["grant"]

    @admin.action(description="给选中用户各补发 10 张额度", permissions=["grant"])
    @transaction.atomic
    def grant(self, request, queryset):
        for wallet in queryset.select_for_update():
            wallet.credits += 10
            wallet.save()
            Entry.objects.create(owner=wallet.user, delta=10, reason=f"管理员补发 · {request.user.pk}")
        self.message_user(request, "已记录额度流水", messages.SUCCESS)

    def has_grant_permission(self, request):
        return request.user.is_superuser
