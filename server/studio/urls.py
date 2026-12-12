from django.urls import path
from . import views

urlpatterns = [
    path("status", views.status),
    path("sessions", views.session),
    path("me", views.me),
    path("analyses", views.analyze),
    path("profiles", views.profiles),
    path("generations", views.generations),
    path("works/<uuid:pk>", views.work),
]
