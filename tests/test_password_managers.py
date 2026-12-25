"""Password managers help where someone signs in or changes how they do, and stay off everything else."""

import re

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def kept_off(page) -> bool:
    return "data-1p-ignore" in re.search(r"<body[^>]*>", page.text)[0]


@pytest.mark.parametrize("name", ["home", "search", "scan", "lists", "wishes", "loans", "places", "settings", "keys"])
def test_kept_off_ordinary_pages(client, people, name):
    client.force_login(people["alex"])
    page = client.get(reverse(name))
    assert page.status_code == 200 and kept_off(page)


def test_kept_off_a_collection_and_adding_to_it(client, people, shelf):
    client.force_login(people["robin"])
    for name in ("collection", "item_find", "item_new"):
        assert kept_off(client.get(reverse(name, args=[shelf.pk])))


def test_welcome_at_the_sign_in_page(client, people):
    page = client.get(reverse("login"))
    assert page.status_code == 200 and "data-1p-ignore" not in page.text


@pytest.mark.parametrize("name", ["account", "account_email", "authenticator"])
def test_welcome_where_sign_in_is_changed_but_not_in_the_search_box(client, people, name):
    client.force_login(people["robin"])
    page = client.get(reverse(name))
    assert page.status_code == 200 and not kept_off(page)
    assert "data-1p-ignore" in re.search(r'<input id="find"[^>]*>', page.text)[0]
