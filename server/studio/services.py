from datetime import timedelta
import logging
import uuid

import httpx
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import provider
from .models import Disposal, Entry, Frame, Job, Pipeline, Portrait, Wallet

log = logging.getLogger("studio")
ACTIVE = ["queued", "running", "checking"]


def active_pipeline():
    pipeline = Pipeline.objects.filter(enabled=True).first()
    if not pipeline:
        raise ValidationError("工作室暂时停止接单")
    return pipeline


def ledger(owner, delta, reason, job=None):
    wallet = Wallet.objects.select_for_update().get(user=owner)
    if wallet.credits + delta < 0:
        raise ValidationError("可用额度不足两张")
    wallet.credits += delta
    wallet.save()
    Entry.objects.create(owner=owner, delta=delta, reason=reason, job_id=job)


def discard(photo):
    if photo:
        Disposal.objects.get_or_create(path=photo.name)


def erase_inputs(rows):
    for row in rows:
        discard(row.photo)
        row.delete()


def clear_transient(job):
    if not job.frames.filter(state__in=ACTIVE).exists():
        erase_inputs(job.inputs.filter(saved=False))


@transaction.atomic
def finish(frame_id, state, photo=None, usage=None, error=""):
    # Always acquire locks in the same order as account/profile deletion.
    info = Frame.objects.filter(pk=frame_id).values("job_id", "job__owner_id").first()
    if not info:
        if photo:
            Disposal.objects.get_or_create(path=photo)
        return
    Wallet.objects.select_for_update().filter(user_id=info["job__owner_id"]).first()
    job = Job.objects.select_for_update().filter(pk=info["job_id"]).first()
    item = Frame.objects.select_for_update().filter(pk=frame_id).first()
    if not job or not item or item.state not in ("running", "checking") or job.cancelled:
        if photo and (not item or photo != item.photo.name):
            Disposal.objects.get_or_create(path=photo)
        return
    item.state, item.error, item.usage = state, error, usage or {}
    item.photo = photo or ""
    item.save()
    if state == "failed":
        ledger(job.owner, 1, "生成失败退回", job.pk)
    clear_transient(job)


def cancel_jobs(user):
    for job in Job.objects.select_for_update().filter(owner=user, cancelled=False):
        count = job.frames.filter(state__in=ACTIVE).update(state="cancelled")
        if count:
            job.cancelled = True
            job.save()
            ledger(user, count, "取消退回", job.id)


def run_once():
    with transaction.atomic():
        frame = (
            Frame.objects.select_for_update(skip_locked=True, of=("self",))
            .filter(state="queued")
            .order_by("job__created", "number")
            .first()
        )
        if not frame:
            return False
        frame.state = "running"
        frame.started = timezone.now()
        frame.save()
    try:
        job = frame.job
        if (
            not job.owner.is_active
            or job.cancelled
            or not Pipeline.objects.filter(enabled=True).exists()
        ):
            raise ValueError("Disabled")
        data, usage = provider.generate(job, frame.number)
        name = default_storage.save("works/" + uuid.uuid4().hex + ".png", ContentFile(data))
    except (httpx.TimeoutException, httpx.NetworkError):
        finish(frame.id, "checking", error="连接中断，等待确认")
    except Exception as exc:
        finish(frame.id, "failed", error=type(exc).__name__)
    else:
        finish(frame.id, "done", name, usage)
    return True


def housekeeping():
    now = timezone.now()
    for item in Frame.objects.filter(
        state__in=["running", "checking"], started__lt=now - timedelta(minutes=10)
    ):
        finish(item.id, "failed", error="超时释放额度")
    with transaction.atomic():
        erase_inputs(
            Portrait.objects.filter(saved=False, created__lt=now - timedelta(hours=24), job=None)
        )
        for frame in Frame.objects.select_for_update().filter(
            state="done", job__created__lt=now - timedelta(days=30)
        ):
            discard(frame.photo)
            frame.photo = ""
            frame.state = "deleted"
            frame.save()
    for task in Disposal.objects.order_by("pk")[:100]:
        try:
            default_storage.delete(task.path)
            task.delete()
        except Exception as exc:
            log.warning("cleanup failed id=%s type=%s", task.pk, type(exc).__name__)
