from django.urls import path

from library.documents import job_views, views
from library.editing import views as editing_views
from library.viewer import file_views, view_views

# config/urls.py가 api/v1/organizations/<org_id>/documents/ 아래에 붙인다.
urlpatterns = [
    path("", views.DocumentCollection.as_view()),
    path("<str:document_id>/", views.DocumentDetail.as_view()),
    path("<str:document_id>/file/", views.DocumentFile.as_view()),
    path("<str:document_id>/versions/", views.DocumentVersions.as_view()),
    path("<str:document_id>/reindex/", views.DocumentReindex.as_view()),
    path("<str:document_id>/discard/", views.DocumentDiscard.as_view()),
    path("<str:document_id>/edit-lease/", editing_views.EditLease.as_view()),
    path("<str:document_id>/draft/", editing_views.Draft.as_view()),
    path("<str:document_id>/draft/conflict-copy/", editing_views.ConflictCopy.as_view()),
    path("<str:document_id>/save/", editing_views.Save.as_view()),
    path("<str:document_id>/conflict-copy/", editing_views.ConflictCopyRead.as_view()),
    path("<str:document_id>/view/", view_views.DocumentView.as_view()),
    path("<str:document_id>/view/content/", view_views.DocumentViewContent.as_view()),
    path("<str:document_id>/versions/<str:version_id>/file/", file_views.VersionFile.as_view()),
    path("<str:document_id>/jobs/", job_views.DocumentJobList.as_view()),
]
