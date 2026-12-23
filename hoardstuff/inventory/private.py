"""What only some of the people who see a thing may know: when and where it was bought, for how much, what it is
worth, its notes, and the fields that someone marked as private.

That is for whoever the thing belongs to and for those who manage the collection. Other people get the thing from
withhold() without them, and search only finds it by them for those who may know. Where it is has a rule of its
own: see places.py."""

from django.db.models import Q

from .models import ADDS, CHANGES_ALL, Item

BLANK = {
    "acquired_on": None, "store": "", "price": None, "value": None, "valued_on": None, "notes": "",
    "gone_to": "", "gone_for": None,
}  # fmt: skip


def knows(item, user) -> bool:
    role, whose = item.collection.role_of(user), item.belongs_to
    if whose is None:  # everyone's, which is everyone who puts things in here
        return role in ADDS
    return role in CHANGES_ALL or (role is not None and whose == user)


def known_to(user, shelves) -> Q:
    """The same as knows(), for things in these collections."""
    managed = [shelf.pk for shelf in shelves if shelf.role_of(user) in CHANGES_ALL]
    shared = [shelf.pk for shelf in shelves if shelf.joint and shelf.role_of(user) in ADDS]
    return Q(owner=user) | Q(collection__in=managed) | Q(collection__in=shared, owner=None)


def belonging_to(user) -> Q:
    """Someone's own things. What is everyone's isn't among them."""
    return Q(owner=user) | Q(owner=None, collection__owner=user, collection__joint=False)


def withhold(user, *items) -> None:
    """Empties what this person may not know. An item that lost something this way refuses to be saved."""
    for item in items:
        if knows(item, user):
            continue
        for name, blank in BLANK.items():
            setattr(item, name, blank)
        hidden = {field["key"] for field in item.collection.fields if field.get("private")}
        item.data = {key: value for key, value in item.data.items() if key not in hidden}
        item.withheld, item.market = True, None


def file_again(shelves) -> None:
    """Works out again what things are found by, after their fields changed."""
    for shelf in shelves:
        items = list(shelf.items(manager="everything").all())
        for item in items:
            item.collection = shelf
            item.file()
        Item.everything.bulk_update(items, ["search_text", "private_text"], batch_size=200)
