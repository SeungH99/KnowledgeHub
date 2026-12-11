from django.urls import include, path

from config import health

urlpatterns = [
    path("api/v1/auth/", include("organizations.urls")),
    path("api/v1/organizations/<str:org_id>/folders/", include("library.folders.urls")),
    path("api/v1/organizations/<str:org_id>/documents/", include("library.documents.urls")),
    path("api/v1/organizations/<str:org_id>/formats/", include("library.formats.urls")),
    path("api/v1/organizations/<str:org_id>/chunks/", include("library.viewer.chunk_urls")),
    path("api/v1/organizations/<str:org_id>/access-check/", include("search.urls")),
    path("api/v1/organizations/<str:org_id>/jobs/", include("library.documents.job_urls")),
    path("api/v1/organizations/<str:org_id>/upload-batches/", include("library.upload_batch.urls")),
    path("api/v1/organizations/<str:org_id>/conversations/", include("conversations.urls")),
    path("api/v1/organizations/<str:org_id>/", include("answers.urls")),
    path("api/v1/health/live/", health.live),
    path("api/v1/health/ready/", health.ready),
]

handler400 = "config.problems.bad_request"
handler404 = "config.problems.not_found"
handler500 = "config.problems.server_error"
