"""Which types a person collects. Anything they don't is kept out of their way."""

from .models import Collection, CollectionType, PersonalType


def types_for(user) -> list[CollectionType]:
    """Every type, marked with whether it is on for *user*.

    A type is on when the family collects it, the person made it, or they can see a collection of it.
    Their own choice comes before all of that."""
    own = {p.type_id: p for p in PersonalType.objects.filter(user=user)}
    seen = set(Collection.objects.visible_to(user).order_by().values_list("type_id", flat=True))
    kinds = list(CollectionType.objects.all())
    for kind in kinds:
        kind.personal = own.get(kind.pk)
        kind.by_default = kind.created_by_id == user.pk or kind.pk in seen
        chosen = kind.personal.on if kind.personal else None
        kind.on = chosen if chosen is not None else kind.family_on or kind.by_default
    return kinds


def turned_off(user) -> set[int]:
    """The types this person has said they don't collect."""
    return set(PersonalType.objects.filter(user=user, on=False).values_list("type_id", flat=True))


def turn_on(user, kind: CollectionType) -> None:
    """Starting a collection says more than an earlier "I don't collect this"."""
    PersonalType.objects.filter(user=user, type=kind, on=False).update(on=None)


def choose(user, mine: set[str], family: set[str] | None) -> None:
    """Saves the ticks from the types page. *family* is None for someone who can't decide for everyone."""
    for kind in types_for(user):
        ticked, for_family = str(kind.pk) in mine, kind.family_on
        if family is not None:
            for_family = str(kind.pk) in family
        # Turning a type on for everyone includes the person who does it.
        want = ticked or (for_family and not kind.family_on and not kind.on)
        if for_family != kind.family_on:
            kind.family_on = for_family
            kind.save(update_fields=["family_on"])
        # Only a choice that differs is kept, so the rest follows the family and what is shared later.
        on = None if want == (for_family or kind.by_default) else want
        if on != (kind.personal.on if kind.personal else None):
            PersonalType.objects.update_or_create(user=user, type=kind, defaults={"on": on})
