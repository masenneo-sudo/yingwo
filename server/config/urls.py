from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.http import FileResponse
from django.views.generic import TemplateView


def editorial(request):
    return FileResponse((settings.BASE_DIR / "samples/0.png").open("rb"), content_type="image/png")


urlpatterns = [
    path("", TemplateView.as_view(template_name="home.html", extra_context={"demo": settings.AI_MODE == "demo"})),
    path("editorial.png", editorial),
    path("admin/", admin.site.urls),
    path("v1/", include("studio.urls")),
]

if settings.LOCAL:
    from django.contrib.staticfiles.views import serve

    urlpatterns.append(path("static/<path:path>", serve, {"insecure": True}))
