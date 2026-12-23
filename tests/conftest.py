import io

import pytest
import requests
from django.core.cache import cache
from PIL import Image

from hoardstuff.accounts.models import User
from hoardstuff.groups.models import Group
from hoardstuff.inventory.models import Collection, CollectionType, Item


@pytest.fixture(autouse=True)
def _alone(monkeypatch):
    """Every test starts with an empty cache and no way out to the network."""
    cache.clear()

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("tests don't use the network")

    monkeypatch.setattr(requests, "get", refuse)


@pytest.fixture
def people(db):
    made = {}
    for name, staff in (("alex", True), ("robin", False), ("sam", False)):
        made[name] = User.objects.create_user(name, password="a-long-secret", name=name.title(), is_staff=staff)
    return made


@pytest.fixture
def family(people):
    """Alex, who manages it, and Sam."""
    group = Group.objects.create(name="The family")
    group.people.create(user=people["alex"], manager=True)
    group.people.create(user=people["sam"])
    return group


@pytest.fixture
def shelf(people):
    """Robin's books, which Sam doesn't know about."""
    return Collection.objects.create(
        owner=people["robin"], name="Robin's books", type=CollectionType.objects.get(slug="books")
    )


@pytest.fixture
def book(shelf, people):
    return Item.objects.create(
        collection=shelf, title="The Hobbit", maker="J. R. R. Tolkien", year=1937, identifier="0-261-10221-4",
        data={"format": "Hardcover", "pages": 310}, added_by=people["robin"],
    )  # fmt: skip


@pytest.fixture
def picture():
    def make(color=(200, 30, 30), size=(400, 600), kind="PNG") -> bytes:
        out = io.BytesIO()
        Image.new("RGB", size, color).save(out, kind)
        return out.getvalue()

    return make
