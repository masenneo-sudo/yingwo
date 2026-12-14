import hashlib
import json
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import provider
from .models import (
    Challenge,
    Entry,
    Frame,
    Invite,
    Job,
    Pipeline,
    Portrait,
    Receipt,
    Wallet,
)
from .services import active_pipeline, cancel_jobs, discard, erase_inputs, ledger


def require(ok, message):
    if not ok:
        raise s.ValidationError(message)


def login(user):
    require(user.is_active and not user.is_staff, "此账号不可用")
    return Response({"token": Token.objects.get_or_create(user=user)[0].key})


def register(email="", credits=10):
    user = User.objects.create_user(username=uuid.uuid4().hex, email=email)
    Wallet.objects.create(user=user, credits=credits)
    Entry.objects.create(owner=user, delta=credits, reason="激活")
    return user


def current_mode():
    pipeline = Pipeline.objects.first()
    return pipeline.mode if pipeline else settings.AI_MODE


@api_view(["GET"])
@permission_classes([AllowAny])
def status(request):
    mode = current_mode()
    return Response(
        {
            "mode": mode,
            "preview": settings.LOCAL and mode == "demo",
            "manual_codes": settings.MANUAL_CODES,
        }
    )


@api_view(["POST"])
@permission_classes([AllowAny])
def session(request):
    if settings.LOCAL and current_mode() == "demo" and request.data.get("preview") is True:
        with transaction.atomic():
            return login(register())
    email = s.EmailField(max_length=254).run_validation(request.data.get("email")).lower()
    pin = request.data.get("code")
    if settings.MANUAL_CODES and not pin:
        return Response({"sent": False, "manual": True})
    with transaction.atomic():
        if pin:
            challenge = Challenge.objects.select_for_update().filter(email=email).first()
            require(challenge is not None, "验证码无效或已过期")
        else:
            challenge, _ = Challenge.objects.select_for_update().get_or_create(
                email=email, defaults={"digest": ""}
            )
        age = timezone.now() - challenge.sent
        if not pin:
            require(not challenge.digest or age > timedelta(seconds=60), "请稍后再申请验证码")
            code = f"{secrets.randbelow(1000000):06d}"
            challenge.digest, challenge.sent, challenge.tries = (
                make_password(code),
                timezone.now(),
                0,
            )
            challenge.save()
            send_mail(
                "映时登录", f"验证码 {code}，10 分钟内有效。", settings.DEFAULT_FROM_EMAIL, [email]
            )
            return Response({"sent": True})
        require(
            challenge.digest and age < timedelta(minutes=10) and challenge.tries < 5,
            "验证码无效或已过期",
        )
        if not check_password(str(pin), challenge.digest):
            challenge.tries += 1
            challenge.save()
            return Response({"detail": "验证码不正确"}, status=400)
        user = User.objects.filter(email__iexact=email).first()
        if not user:
            invite = (
                Invite.objects.select_for_update()
                .filter(code=request.data.get("invite"), remaining__gt=0)
                .first()
            )
            require(
                invite and (not invite.expires or invite.expires > timezone.now()),
                "请输入有效邀请码",
            )
            invite.remaining -= 1
            invite.save()
            user = register(email, invite.credits)
        challenge.delete()
        return login(user)


def consent(request, action, pipeline):
    mode = pipeline.mode
    require(mode == "demo" or bool(request.user.email), "使用真实模型前请退出演示并用邮箱登录")
    version = pipeline.consent_version
    require(request.data.get("consent") == version, "请重新确认照片用途和接收方")
    Receipt.objects.create(
        owner=request.user,
        action=action,
        version=version,
        mode=mode,
        recipient=pipeline.relay.recipient if pipeline.relay_id else mode,
    )


@api_view(["POST"])
def analyze(request):
    require("photo" in request.FILES, "请选择参考图")
    data = provider.sanitize(request.FILES["photo"])
    with transaction.atomic():
        pipeline = Pipeline.objects.select_for_update().filter(enabled=True).first()
        require(pipeline, "工作室暂时停止接单")
        if pipeline.relay_id:
            require(pipeline.relay.analyzer, "当前中转站未设置解析模型，请手填风格")
        if pipeline.mode in ("gemini", "relay"):
            attempts = Receipt.objects.filter(
                action="analysis", mode__in=("gemini", "relay"), created__date=timezone.now().date()
            ).count()
            require(attempts < pipeline.daily_limit, "今日参考图解析额度已用完，可手填风格")
        consent(request, "analysis", pipeline)
    try:
        return Response(provider.analyze(pipeline, data))
    except Exception:  # noqa: BLE001 - Never return upstream errors or private inputs.
        return Response({"detail": "解析暂不可用，请手填或稍后再试"}, status=502)


@api_view(["GET", "DELETE"])
def me(request):
    user = request.user
    if request.method == "DELETE":
        require(request.headers.get("X-Confirm") == "delete", "请确认注销")
        with transaction.atomic():
            Wallet.objects.select_for_update().get(user=user)
            for item in Frame.objects.filter(job__owner=user):
                discard(item.photo)
            erase_inputs(user.portrait_set.all())
            user.delete()
        return Response({"ok": True})
    wallet = Wallet.objects.get(user=user)
    pipeline = Pipeline.objects.select_related("relay").first()
    site = pipeline.relay if pipeline else None
    return Response(
        {
            "credits": wallet.credits,
            "movements": [
                {
                    "id": e.pk,
                    "delta": e.delta,
                    "created": e.created.isoformat(),
                    "reason": "管理员补发"
                    if e.reason.startswith("管理员补发")
                    else e.reason,
                }
                for e in Entry.objects.filter(owner=user).order_by("-pk")[:15]
            ],
            "email": user.email,
            "mode": pipeline.mode if pipeline else settings.AI_MODE,
            "relay": {
                "recipient": site.recipient,
                "version": site.consent_version,
                "model": site.generator,
                "canAnalyze": bool(site.analyzer),
                "maxImages": 4 if site.protocol == "gemini" else 5,
            }
            if site
            else None,
            "profiles": [
                {"id": str(p.id), "role": p.role} for p in user.portrait_set.filter(saved=True)
            ],
        }
    )


@api_view(["POST", "DELETE"])
@transaction.atomic
def profiles(request):
    user = request.user
    Wallet.objects.select_for_update().get(user=user)
    if request.method == "DELETE":
        cancel_jobs(user)
        erase_inputs(user.portrait_set.all())
        return Response({"ok": True})
    role = s.ChoiceField(choices=["face", "body", "left", "right", "side"]).run_validation(
        request.data.get("role")
    )
    saved = request.data.get("saved") == "true"
    pipeline = active_pipeline()
    require(
        not settings.MANUAL_CODES or pipeline.mode in ("gemini", "relay"),
        "线上样片体验无需上传本人照",
    )
    consent(request, "save" if saved else "once", pipeline)
    require("photo" in request.FILES, "请补充本人照")
    data = provider.sanitize(request.FILES["photo"])
    existing = user.portrait_set.filter(role=role, saved=saved)
    require(
        not existing.filter(job__frames__state__in=["queued", "running", "checking"]).exists(),
        "生成完成后再替换照片",
    )
    erase_inputs(existing)
    photo = Portrait(owner=user, role=role, saved=saved)
    photo.photo.save(uuid.uuid4().hex + ".jpg", ContentFile(data))
    return Response({"id": str(photo.id), "role": role}, status=201)


class Generation(s.Serializer):
    key = s.UUIDField()
    profiles = s.ListField(child=s.UUIDField(), max_length=5)
    crop = s.ChoiceField(choices=["half", "full"])
    style = s.DictField(child=s.CharField(max_length=220))
    edit = s.CharField(max_length=400, allow_blank=True)
    consent = s.CharField()

    def validate_style(self, style):
        require(set(style).issubset(provider.FIELDS), "未知风格字段")
        return style


def render_job(job):
    return {
        "id": str(job.id),
        "mode": job.mode,
        "created": job.created.isoformat(),
        "crop": job.parameters["crop"],
        "style": job.parameters["style"],
        "edit": job.parameters["edit"],
        "frames": [
            {"id": str(f.id), "state": f.state, "feedback": f.feedback} for f in job.frames.all()
        ],
    }


@api_view(["GET", "POST"])
def generations(request):
    user = request.user
    if request.method == "GET":
        jobs = user.job_set.order_by("-created").prefetch_related("frames")[:100]
        return Response(
            [render_job(j) for j in jobs if any(f.state != "deleted" for f in j.frames.all())]
        )
    payload = Generation(data=request.data)
    payload.is_valid(raise_exception=True)
    value = payload.validated_data
    digest = hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()
    with transaction.atomic():
        Wallet.objects.select_for_update().get(user=user)
        previous = user.job_set.filter(key=value["key"]).first()
        if previous:
            require(previous.fingerprint == digest, "重复提交的内容不一致")
            return Response(render_job(previous))
        pipeline = Pipeline.objects.select_for_update().get(pk=active_pipeline().pk)
        require(pipeline.enabled, "模型已暂停")
        consent(request, "generation", pipeline)
        require(
            Frame.objects.filter(job__created__date=timezone.now().date()).count() + 2
            <= pipeline.daily_limit,
            "今日工作室额度已用完",
        )
        photos = list(user.portrait_set.filter(id__in=value["profiles"]))
        roles = {p.role for p in photos}
        require(len(photos) == len(roles) == len(value["profiles"]), "请重新选择本人照片")
        require(
            all(p.saved or not p.job_set.exists() for p in photos), "单次照片已使用，请重新上传"
        )
        if pipeline.mode != "demo" or photos:
            require("face" in roles, "请补充正脸照")
            require(value["crop"] == "half" or "body" in roles, "全身写真需要本人全身照")
        parameters = {k: value[k] for k in ("crop", "style", "edit")}
        if pipeline.relay_id:
            parameters.update(route=pipeline.consent_version, recipient=pipeline.relay.recipient)
        job = Job.objects.create(
            owner=user,
            key=value["key"],
            fingerprint=digest,
            mode=pipeline.mode,
            generator=pipeline.image_model,
            template=pipeline.template,
            parameters=parameters,
        )
        job.inputs.set(photos)
        ledger(user, -2, "预占两张", job.id)
        Frame.objects.bulk_create([Frame(job=job, number=i) for i in range(2)])
        return Response(render_job(job), status=202)


@api_view(["GET", "DELETE", "PATCH"])
def work(request, pk):
    with transaction.atomic():
        item = get_object_or_404(
            Frame.objects.select_for_update(), pk=pk, job__owner=request.user, state="done"
        )
        if request.method == "GET":
            response = FileResponse(item.photo.open("rb"), content_type="image/png")
            response["Cache-Control"] = "private, no-store"
            return response
        if request.method == "DELETE":
            discard(item.photo)
            item.photo, item.state = "", "deleted"
        else:
            item.feedback = s.ChoiceField(
                choices=["愿意保存", "脸不像", "身形不对", "穿搭偏差", "姿势不对", "手部异常"]
            ).run_validation(request.data.get("feedback"))
        item.save()
        return Response({"ok": True})
