from django import template
from django.conf import settings
from django.utils import timezone

from studio.admin import MODES, identity, summary
from studio.models import Frame, Job, Pipeline

register = template.Library()


@register.simple_tag
def workspace(user):
    info = {"manual": user.is_superuser and settings.MANUAL_CODES}
    if user.has_perm("studio.view_pipeline"):
        pipeline = Pipeline.objects.select_related("relay").first()
        info["pipeline"] = pipeline
        if pipeline:
            info["route"] = MODES[pipeline.mode]
            info["model"] = pipeline.image_model if pipeline.mode != "demo" else "固定样片"
    if user.has_perm("studio.view_job"):
        jobs = Job.objects.select_related("owner").prefetch_related("frames").order_by("-created")
        info["jobs"] = [
            (j, identity(j.owner), summary(j.frames.all()), MODES.get(j.mode, j.mode))
            for j in jobs[:7]
        ]
        info["today"] = Frame.objects.filter(job__created__date=timezone.now().date()).count()
        info["check"] = Frame.objects.filter(state="checking").count()
        info["failed"] = Frame.objects.filter(
            job__created__date=timezone.now().date(), state="failed"
        ).count()
    return info


@register.simple_tag
def workspace_title(title, opts, cl):
    if not opts:
        return title
    labels = {
        "pipeline": "生图渠道",
        "frame": "出片与反馈",
        "entry": "额度流水",
        "wallet": "用户与额度",
        "job": "创作任务",
        "invite": "邀请码",
        "tokenproxy": "登录凭据",
    }
    name = labels.get(opts.model_name, opts.verbose_name_plural)
    if cl:
        return name
    return (
        str(title).replace(str(opts.verbose_name), str(name))
        if opts.model_name in labels
        else title
    )
