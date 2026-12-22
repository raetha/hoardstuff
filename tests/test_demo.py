import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from hoardstuff.accounts.models import User
from hoardstuff.inventory.models import Collection, Item


@pytest.mark.django_db
def test_sample_collections_show_on_every_page(client):
    call_command("demo")
    client.force_login(User.objects.get(username="alex"))
    pages = ["/", reverse("types"), *(reverse("collection", args=[c.pk]) for c in Collection.objects.all())]
    pages += [reverse("item", args=[i.pk]) for i in Item.objects.all()[::20]]
    for page in pages:
        assert client.get(page).status_code == 200, page


def test_samples_are_only_for_an_empty_server(people):
    with pytest.raises(CommandError):
        call_command("demo")


@pytest.mark.parametrize("view", ["shelf", "covers", "list"])
def test_a_page_takes_as_many_queries_for_100_things_as_for_one(client, people, shelf, book, view):
    client.force_login(people["robin"])

    def queries():
        with CaptureQueriesContext(connection) as seen:
            client.get(reverse("collection", args=[shelf.pk]), {"view": view})
            client.get("/")
        return len(seen)

    queries()  # the first visit also saves the chosen view
    one = queries()
    for n in range(99):
        Item.objects.create(collection=shelf, title=f"Book {n}")
    assert queries() == one
