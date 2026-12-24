"""Which types a person collects. Anything they don't is kept out of their way."""

from django.utils.text import slugify

from hoardstuff.groups.models import Group

from .models import Collection, CollectionType, PersonalType


def free_slug(name: str) -> str:
    """One for a new type, that no other has."""
    base = slug = slugify(name)[:50] or "type"
    number = 2
    while CollectionType.objects.filter(slug=slug).exists():
        slug, number = f"{base}-{number}", number + 1
    return slug


def _families(user, **more):
    return Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user, **more).prefetch_related("types")


def managed_families(user) -> list[Group]:
    """The families this person picks types for."""
    return list(_families(user, people__manager=True))


def types_for(user) -> list[CollectionType]:
    """Every type, marked with whether it is on for *user*.

    A type is on when a family they are in collects it, they made it, or they can see a collection of it.
    Their own choice comes before all of that."""
    own = {p.type_id: p for p in PersonalType.objects.filter(user=user)}
    usual = set(Collection.objects.visible_to(user).order_by().values_list("type_id", flat=True))
    for family in _families(user):
        usual |= {kind.pk for kind in family.types.all()}
    kinds = list(CollectionType.objects.all())
    for kind in kinds:
        kind.personal = own.get(kind.pk)
        kind.by_default = kind.created_by_id == user.pk or kind.pk in usual
        chosen = kind.personal.on if kind.personal else None
        kind.on = kind.by_default if chosen is None else chosen
    return kinds


def turned_off(user) -> set[int]:
    """The types this person has said they don't collect."""
    return set(PersonalType.objects.filter(user=user, on=False).values_list("type_id", flat=True))


def turn_on(user, kind: CollectionType) -> None:
    """Starting a collection says more than an earlier "I don't collect this"."""
    PersonalType.objects.filter(user=user, type=kind, on=False).update(on=None)


def choose(user, mine: set[str], families: dict[Group, set[str]]) -> None:
    """Saves the ticks from the types page: this person's, and those for the families they manage."""
    before = {kind.pk: kind.on for kind in types_for(user)}
    added = set()
    for family, ticked in families.items():
        had = {kind.pk for kind in family.types.all()}
        now = {pk for pk in before if str(pk) in ticked}
        family.types.set(now)
        added |= now - had
    for kind in types_for(user):
        # Turning a type on for the family includes the person who does it.
        want = str(kind.pk) in mine or (kind.pk in added and not before[kind.pk])
        # Only a choice that differs is kept, so the rest follows the family and what is shared later.
        on = None if want == kind.by_default else want
        if on != (kind.personal.on if kind.personal else None):
            PersonalType.objects.update_or_create(user=user, type=kind, defaults={"on": on})
