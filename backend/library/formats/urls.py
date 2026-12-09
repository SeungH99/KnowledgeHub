from django.urls import path

from library.formats import views

# config/urls.py가 api/v1/organizations/<org_id>/formats/ 아래에 붙인다.
urlpatterns = [
    path("", views.FormatCollection.as_view()),
]
