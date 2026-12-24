"""Which types there are for a person. The server's administrator says which ones new collections can have."""

from django.db.models import Count, Q
from django.utils.text import slugify

from . import looks
from .models import Collection, CollectionType, PersonalType


def free_slug(name: str) -> str:
    """One for a new type, that no other has."""
    base = slug = slugify(name)[:50] or "type"
    number = 2
    while CollectionType.objects.filter(slug=slug).exists():
        slug, number = f"{base}-{number}", number + 1
    return slug


def offered_to(user) -> list[CollectionType]:
    """The types they can start a collection of. Whoever made a type can always use it."""
    return list(CollectionType.objects.filter(Q(offered=True) | Q(created_by=user)))


def in_use(user) -> set[int]:
    """The types of the collections they can see."""
    return set(Collection.objects.visible_to(user).order_by().values_list("type_id", flat=True))


def types_of(user) -> list[CollectionType]:
    """The types they have something to do with: of a collection they can see, made by them, or with fields of
    their own."""
    own = {one.type_id: one for one in PersonalType.objects.filter(user=user) if one.fields}
    kinds = list(CollectionType.objects.filter(Q(pk__in=in_use(user) | set(own)) | Q(created_by=user)))
    for kind in kinds:
        kind.personal = own.get(kind.pk)
    return kinds


def everything() -> list[CollectionType]:
    """Every type on the server, with how many collections there are of it."""
    here = Count("collections", filter=Q(collections__binned_at=None))
    kinds = CollectionType.objects.select_related("created_by").annotate(total=here)
    return list(kinds.order_by(*CollectionType._meta.ordering))  # counting drops the usual order


def offer(ticked: set[str], shown: set[str]) -> None:
    """Saves the ticks of the server's list. A type that came after the page was opened isn't in *shown*, and stays
    as it is."""
    for kind in CollectionType.objects.all():
        wanted = str(kind.pk) in ticked
        if str(kind.pk) in shown and kind.offered != wanted:
            kind.offered = wanted
            kind.save(update_fields=["offered"])


def next_wall(user) -> str:
    """The paint this person's collections use least."""
    used = list(Collection.objects.filter(owner=user).values_list("wall", flat=True))
    return min(looks.WALLS, key=used.count)
