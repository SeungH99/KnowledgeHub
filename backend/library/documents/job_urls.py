from django.urls import path

from library.documents import job_views

# config/urls.py가 api/v1/organizations/<org_id>/jobs/ 아래에 붙인다.
urlpatterns = [
    path("", job_views.JobCollection.as_view()),
    path("<str:job_id>/", job_views.JobDetail.as_view()),
    path("<str:job_id>/retry/", job_views.JobRetry.as_view()),
]
