from django.urls import path

from config import health

urlpatterns = [
    path("api/v1/health/live/", health.live),
    path("api/v1/health/ready/", health.ready),
]
