from django.urls import path

from library.documents import views

# config/urls.py가 api/v1/organizations/<org_id>/documents/ 아래에 붙인다.
urlpatterns = [
    path("<str:document_id>/file/", views.DocumentFile.as_view()),
]
