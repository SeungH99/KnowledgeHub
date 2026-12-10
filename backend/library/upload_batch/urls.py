from django.urls import path

from library.upload_batch import views

# config/urls.py가 api/v1/organizations/<org_id>/upload-batches/ 아래에 붙인다.
urlpatterns = [
    path("", views.UploadBatchCollection.as_view()),
]
