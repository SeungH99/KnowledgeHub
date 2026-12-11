from django.urls import path

from search import views

# config/urls.py가 api/v1/organizations/<org_id>/access-check/ 아래에 붙인다.
urlpatterns = [
    path("", views.AccessCheck.as_view()),
    path("users/", views.AccessCheckUsers.as_view()),
    path("documents/", views.AccessCheckDocuments.as_view()),
]
