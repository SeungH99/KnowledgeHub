from django.urls import path

from library.documents.views import FolderDocuments
from library.folders import views

# config/urls.py가 api/v1/organizations/<org_id>/folders/ 아래에 붙인다.
urlpatterns = [
    path("", views.FolderCollection.as_view()),
    path("<str:folder_id>/", views.FolderDetail.as_view()),
    path("<str:folder_id>/move/", views.FolderMove.as_view()),
    path("<str:folder_id>/documents/", FolderDocuments.as_view()),
]
