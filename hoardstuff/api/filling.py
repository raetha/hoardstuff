"""What the addresses that change something have in common: giving what a program sent to a form of the pages, and
saying what is wrong with it by the names that the program knows."""

from django.http import QueryDict
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.inventory import history

from .doors import Wrong

CALLED = {
    "reply": "message",
    "wall": "color",
    "joint": "belongs_to_everyone",
    "cover_file": "picture",
    "parent": "inside",
    "holder": "family",
    "count": "copies",
    "keep": "keep_contents",
    "__all__": "",
}


def _called(name: str) -> str:
    """What the API calls a field of a form."""
    name = name.removeprefix("how-").removeprefix("empty-")  # of several things
    return CALLED.get(name, name.replace("data_", "details.", 1))


def typed(values: dict) -> QueryDict:
    """Values as a form would get them from a browser. A list stays one, since a text in it can have a comma."""
    data = QueryDict(mutable=True)
    for name, value in values.items():
        if isinstance(value, bool):
            value = "on" if value else ""
        data.setlist(name, [value if isinstance(value, list) else "" if value is None else str(value)])
    return data


def done(work):
    """Does it, or says what is wrong with each part, by the names that the program knows."""
    try:
        return work()
    except Refused as no:
        if no.form is None:
            raise
        fields = {_called(name): [str(one) for one in errors] for name, errors in no.form.errors.items()}
        raise Wrong(422, "wrong_value", _("Some of this can't be used."), fields=fields) from None


def fits(form):
    """The form, or what is wrong with each part."""
    return done(lambda: checked(form))


def all_there(form, names) -> None:
    """Something that can't be said of this very thing is a mistake, and not left out without a word."""
    if missing := [name for name in names if name not in form.fields]:
        fields = {_called(name): [_("This can't be set here.")] for name in missing}
        raise Wrong(422, "not_here", _("Some of this can't be set here."), fields=fields)


def _same(one, other) -> bool:
    return (one or None) == (other or None) if not (one == 0 or other == 0) else one == other


def unchanged(sent: dict, was: dict, now: dict) -> None:
    """Whether the parts that are sent are still as the program last saw them, as far as it says what it saw."""
    differ = {
        name: now.get(name)
        for name, old in was.items()
        if name in sent and not _same(now.get(name), old) and not _same(now.get(name), sent[name])
    }
    if differ:
        says = _("Someone changed this since you last saw it.")
        raise Wrong(409, "changed_since", says, fields={name: [says] for name in differ}, now=differ)


def told(did: Did) -> dict:
    """What came of it, in words, and the number that undoes it."""
    button = history.button(did.done)
    return {"says": did.says, "change": button.pk if button else None}
