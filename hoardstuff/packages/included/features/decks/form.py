from hoardstuff.plugins.features import Bundle, Here, _, forms, gettext_lazy, said

from .games import CUSTOM, Game


class DeckForm(forms.Form):
    """A deck: what it is called, and what its game asks about one."""

    name = forms.CharField(label=gettext_lazy("Name"), max_length=80)
    format = forms.ChoiceField(
        label=gettext_lazy("Type of deck"),
        required=False,
        help_text=gettext_lazy("Custom is for one that fits none of these."),
    )
    format_name = forms.CharField(
        label=gettext_lazy("What you call that type"),
        max_length=60,
        required=False,
        help_text=gettext_lazy("Only for a custom one, such as the rules you play by at home."),
    )
    style = forms.CharField(label=gettext_lazy("Style"), max_length=60, required=False)
    note = forms.CharField(
        label=gettext_lazy("Notes"),
        max_length=2000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=gettext_lazy("Such as what to change next. Everyone who sees the collection sees this."),
    )

    def __init__(self, given, here: Here, bundle: Bundle | None, game: Game):
        initial = bundle.data | {"name": bundle.name} if bundle else {}
        super().__init__(given, initial=initial)
        self.game = game
        if game.types:
            known = [(key, said(one["name"])) for key, one in game.types.items()]
            choices = [("", _("Not said")), *known, (CUSTOM, _("Custom"))]
            self.fields["format"].choices = choices
            if initial.get("format") not in dict(choices):
                self.initial["format"] = ""
        else:  # a game whose types nobody listed yet
            del self.fields["format"]
            self.fields["format_name"].label, self.fields["format_name"].help_text = _("Type of deck"), ""
        if words := game.styles:
            self.fields["style"].widget.attrs["list"] = "known-style"
            self.fields["style"].help_text = _("Such as %(one)s or %(other)s.") % {"one": words[0], "other": words[1]}
        if game.colors:
            self.fields["colors"] = forms.MultipleChoiceField(
                label=_("Colors"),
                required=False,
                choices=[(name, said(name)) for name in game.colors],
                widget=forms.CheckboxSelectMultiple,
                help_text=_("Leave empty to go by the commander, or else by the cards in it."),
            )
        place = here.place_field(
            bundle,
            label=_("Where the deck is"),
            empty=_("Not said"),
            help_text=_("Such as the shelf its box is on. Only people who see that place see this."),
        )
        if place:
            self.fields["place"] = place

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError(_("Give the deck a name."))
        return name

    def told(self) -> dict:
        """What to keep: the name, the data, and the place if someone could pick one."""
        data = dict(self.cleaned_data)
        found = {name: data.pop(name) for name in ("name", "place") if name in data}
        if "format" not in data and data["format_name"]:
            data["format"] = CUSTOM
        return found | {"data": data | {"game": self.game.name}}
