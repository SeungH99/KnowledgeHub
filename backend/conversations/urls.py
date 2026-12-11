from django.urls import path

from conversations import views

urlpatterns = [
    path("", views.ConversationCollection.as_view()),
    path("<str:conversation_id>/", views.ConversationDetail.as_view()),
]
