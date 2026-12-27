from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import card_games
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import DECK
from hoardstuff.inventory.forms import PlaceField
from hoardstuff.inventory.places import Places


class DeckForm(forms.Form):
    """A deck: what it is called, and what its game asks about one. *game* is the one it is for."""

    name = forms.CharField(label=gettext_lazy("Name"), max_length=80)
    format = forms.ChoiceField(
        label=gettext_lazy("Type of deck"), required=False,
        help_text=gettext_lazy("Custom is for one that fits none of these."),
    )  # fmt: skip
    format_name = forms.CharField(
        label=gettext_lazy("What you call that type"), max_length=DECK.keeps["format_name"]["text"], required=False,
        help_text=gettext_lazy("Only for a custom one, such as the rules you play by at home."),
    )  # fmt: skip
    style = forms.CharField(label=gettext_lazy("Style"), max_length=DECK.keeps["style"]["text"], required=False)
    note = forms.CharField(
        label=gettext_lazy("Notes"), max_length=DECK.keeps["note"]["text"], required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=gettext_lazy("Such as what to change next. Everyone who sees the collection sees this."),
    )  # fmt: skip

    def __init__(self, *args, deck, game: str, seen: Places, **kwargs):
        super().__init__(*args, initial=deck.data | {"name": deck.name}, **kwargs)
        self.deck, self.game, self.seen, rules = deck, game, seen, card_games.of(game)
        self.suggestions = {"style": rules.styles}
        if rules.deck_types:
            known = [(key, one.name) for key, one in rules.deck_types.items()]
            choices = [("", _("Not said")), *known, (card_games.CUSTOM, _("Custom"))]
            self.fields["format"].choices = choices
            if self.initial.get("format") not in dict(choices):
                self.initial["format"] = ""
        else:  # a game whose types nobody listed yet
            del self.fields["format"]
            self.fields["format_name"].label, self.fields["format_name"].help_text = _("Type of deck"), ""
        for name, words in self.suggestions.items():
            if words:
                self.fields[name].widget.attrs["list"] = f"known-{name}"
                self.fields[name].help_text = _("Such as %(one)s or %(other)s.") % {"one": words[0], "other": words[1]}
        if rules.colors:
            self.fields["colors"] = forms.MultipleChoiceField(
                label=_("Colors"), required=False, choices=[(name, _(name)) for name in rules.colors],
                widget=forms.CheckboxSelectMultiple,
                help_text=_("Leave empty to go by the commander, or else by the cards in it."),
            )  # fmt: skip
        if len(seen) and not seen.hides(deck):
            self.fields["place"] = PlaceField(
                seen, label=_("Where the deck is"), empty=_("Not said"), initial=deck.place_id or "",
                help_text=_("Such as the shelf its box is on. Only people who see that place see this."),
            )  # fmt: skip

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError(_("Give the deck a name."))
        return name

    def save(self):
        said = dict(self.cleaned_data)
        name, place = said.pop("name"), said.pop("place", self.deck.place)
        if "format" not in said and said["format_name"]:
            said["format"] = card_games.CUSTOM
        return bundles.change(self.deck, name=name, place=place, data=said | {"game": self.game})
