from django.urls import path

from answers import views

# config/urls.py가 api/v1/organizations/<org_id>/ 아래에 붙인다.
urlpatterns = [
    path("queries/", views.QueryCreate.as_view()),
    path("seed-questions/", views.SeedQuestionList.as_view()),
]
