from django.conf import settings
from django.contrib import admin
from django.http import FileResponse
from django.shortcuts import render
from django.urls import include, path
from studio.views import current_mode


def editorial(request):
    return FileResponse((settings.BASE_DIR / "samples/0.png").open("rb"), content_type="image/png")


urlpatterns = [
    path("", lambda request: render(request, "home.html", {"demo": current_mode() == "demo"})),
    path("editorial.png", editorial),
    path("admin/", admin.site.urls),
    path("v1/", include("studio.urls")),
]

if settings.LOCAL:
    from django.contrib.staticfiles.views import serve

    urlpatterns.append(path("static/<path:path>", serve, {"insecure": True}))
