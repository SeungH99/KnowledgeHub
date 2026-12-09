"""목록 페이지네이션(API 명세서 1절): page(1부터), page_size, 응답 count·next·previous·results."""

import json

import pytest
from django.test import Client

pytestmark = pytest.mark.urls("tests.api_urls")


def get(path):
    response = Client().get(path)
    return response, json.loads(response.content)


def test_first_page_uses_the_default_size_of_50():
    response, body = get("/items/")

    assert response.status_code == 200
    assert body["count"] == 120
    assert body["previous"] is None
    assert body["next"] == 2
    assert body["results"] == list(range(1, 51))


def test_last_page_has_the_rest_and_no_next():
    _, body = get("/items/?page=3")

    assert body["results"] == list(range(101, 121))
    assert body["next"] is None
    assert body["previous"] == 2


def test_page_size_is_used():
    _, body = get("/items/?page=2&page_size=10")

    assert body["results"] == list(range(11, 21))
    assert (body["previous"], body["next"]) == (1, 3)


def test_page_size_up_to_100_is_allowed():
    _, body = get("/items/?page_size=100")

    assert len(body["results"]) == 100


def test_empty_collection_returns_one_empty_page():
    response, body = get("/no-items/")

    assert response.status_code == 200
    assert body == {"count": 0, "next": None, "previous": None, "results": []}


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5", "", "101", "1" * 40, " 5"])
def test_invalid_page_size_is_a_400_with_the_field(value):
    response, body = get(f"/items/?page_size={value}")

    assert response.status_code == 400
    assert body["code"] == "INVALID_INPUT"
    assert [error["field"] for error in body["errors"]] == ["/page_size"]


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5", "", "4", "1" * 40])
def test_invalid_or_out_of_range_page_is_a_400_with_the_field(value):
    response, body = get(f"/items/?page={value}")

    assert response.status_code == 400
    assert body["code"] == "INVALID_INPUT"
    assert [error["field"] for error in body["errors"]] == ["/page"]


def test_page_and_page_size_errors_are_reported_together():
    _, body = get("/items/?page=0&page_size=0")

    assert sorted(error["field"] for error in body["errors"]) == ["/page", "/page_size"]
