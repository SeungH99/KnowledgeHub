from django.urls import path

from library.viewer import chunk_views

# config/urls.py가 api/v1/organizations/<org_id>/chunks/ 아래에 붙인다.
urlpatterns = [path("<str:chunk_id>/", chunk_views.ChunkDetail.as_view())]
