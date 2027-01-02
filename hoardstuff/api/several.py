"""The addresses that change several things at once. Like the page for it, they ask for each thing what the person may
do, leave the rest as it is, and say how many that was."""

from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff.actions import Did
from hoardstuff.inventory import several_actions
from hoardstuff.inventory.several_forms import NOTHING, ChangeForm, RemoveSeveralForm

from . import shapes
from .changing import field_name, flat, right_kinds
from .doors import Wrong, door
from .filling import all_there, done, told, typed

LEFT_ALONE = (
    "What you may not change stays as it is. `changed` says how many did change, and "  # not shown
    "`says` why the rest didn't."
)


def _told(did: Did) -> dict:
    return told(did) | {"says": " ".join([did.says, *did.but]).strip(), "changed": did.beside.changed}


def _values(form: ChangeForm, how: str, sent: dict) -> dict:
    """One of the parts `set`, `add` and `take_out` as the form has it. Nothing in it empties a detail."""
    values = {}
    for name, value in sent.items():
        known, name = form.known.get(field_name(name)), field_name(name)
        if name == "owner":
            values[name] = value or "everyone"
        elif name == "place":
            values[name] = value or NOTHING
        elif value in (None, "", []) and value is not False:
            values |= {name: NOTHING} if known and known.kind == "choice" else {f"empty-{name}": True}
        elif known and known.kind == "tick":
            values[name] = "yes" if value else "no"
        else:
            values[name] = value
            if how != "set" or known and known.kind in ("list", "long"):
                values[f"how-{name}"] = how
    return values


@door("POST", "items/change", takes=shapes.SEVERAL_CHANGES, gives=shapes.SEVERAL_DONE, group="Things",
      about="Change the same details of several things at once.",
      more=f"{LEFT_ALONE} A detail has to be one that all of them have, and that several things can share: not a title "
      "or a barcode.")  # fmt: skip
def items_change(request, sent):
    parts = {
        how: flat(sent[name]) for how, name in (("set", "set"), ("add", "add"), ("out", "take_out")) if name in sent
    }
    names = [name for part in parts.values() for name in part]
    if twice := {name for name in names if names.count(name) > 1}:
        fields = {name: [_("Send this once.")] for name in twice}
        raise Wrong(422, "wrong_value", _("Some of this can't be used."), fields=fields)

    def fill(things) -> ChangeForm:
        bare = ChangeForm(things=things, user=request.user, empties=True)
        for part in parts.values():
            right_kinds({f"details.{key}": one.kind for key, one in _details(bare).items()}, part)
        values = {}
        for how, part in parts.items():
            values |= _values(bare, how, part)
        if "status" in sent:
            values["status"] = sent["status"] or NOTHING
        all_there(bare, values)
        return ChangeForm(typed(values), things=things, user=request.user, empties=True)

    return _told(done(lambda: several_actions.change(request.user, sent["items"], fill)))


def _details(form: ChangeForm) -> dict:
    return {name.removeprefix("data_"): one for name, one in form.known.items() if name.startswith("data_")}


@door("POST", "items/move", takes=shapes.SEVERAL_MOVE, gives=shapes.SEVERAL_DONE, group="Things",
      about="Move several things to another collection of the same type.",
      more=f"What goes with them, such as the expansions of a game, moves too. {LEFT_ALONE}")  # fmt: skip
def items_move(request, sent):
    return _told(several_actions.move(request.user, sent["items"], sent["collection"]))


@door("POST", "items/remove", takes=shapes.SEVERAL_REMOVAL, gives=shapes.SEVERAL_DONE, group="Things",
      about="Put several things in the bin, or say that they were sold, given away or lost.",
      more=f"All copies of each. {LEFT_ALONE}")  # fmt: skip
def items_remove(request, sent):
    usual = {} if sent["why"] == "bin" else {"on": timezone.localdate()}
    values = typed(usual | {name: value for name, value in sent.items() if name != "items"})
    return _told(done(lambda: several_actions.remove(request.user, sent["items"], lambda: RemoveSeveralForm(values))))
