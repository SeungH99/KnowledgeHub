from django.http import HttpResponse
from django.urls import path


def echo(request):
    return HttpResponse("posted")


# 시험 전용 URLconf. CSRF 검사를 받는 POST 엔드포인트가 아직 없어서 하나 둔다.
urlpatterns = [path("echo/", echo)]
