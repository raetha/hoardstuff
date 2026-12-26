from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import card_games
from hoardstuff.inventory.forms import PlaceField
from hoardstuff.inventory.places import Places

from .models import Deck


class DeckForm(forms.ModelForm):
    """A deck: what it is called, and what its game asks about one. *game* is the one it is for."""

    class Meta:
        model = Deck
        fields = ["name", "format", "format_name", "style", "note"]
        labels = {
            "name": gettext_lazy("Name"),
            "format": gettext_lazy("Type of deck"),
            "format_name": gettext_lazy("What you call that type"),
            "style": gettext_lazy("Style"),
            "note": gettext_lazy("Notes"),
        }
        help_texts = {
            "note": gettext_lazy("Such as what to change next. Everyone who sees the collection sees this."),
        }
        widgets = {"note": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, game: str, seen: Places, **kwargs):
        super().__init__(*args, **kwargs)
        self.game, self.seen, rules = game, seen, card_games.of(game)
        self.suggestions = {"style": rules.styles}
        if rules.deck_types:
            known = [(key, one.name) for key, one in rules.deck_types.items()]
            choices = [("", _("Not said")), *known, (card_games.CUSTOM, _("Custom"))]
            initial = self.instance.format if self.instance.format in dict(choices) else ""
            self.fields["format"] = forms.ChoiceField(
                label=self.fields["format"].label, required=False, choices=choices, initial=initial,
                help_text=_("Custom is for one that fits none of these."),
            )  # fmt: skip
            self.initial["format"] = initial
            self.fields["format_name"].help_text = _("Only for a custom one, such as the rules you play by at home.")
        else:  # a game whose types nobody listed yet
            del self.fields["format"]
            self.fields["format_name"].label = _("Type of deck")
        for name, words in self.suggestions.items():
            if words:
                self.fields[name].widget.attrs["list"] = f"known-{name}"
                self.fields[name].help_text = _("Such as %(one)s or %(other)s.") % {"one": words[0], "other": words[1]}
        if rules.colors:
            self.fields["colors"] = forms.MultipleChoiceField(
                label=_("Colors"), required=False, choices=[(name, _(name)) for name in rules.colors],
                widget=forms.CheckboxSelectMultiple, initial=self.instance.colors,
                help_text=_("Leave empty to go by the commander, or else by the cards in it."),
            )  # fmt: skip
        if len(seen) and not seen.hides(self.instance):
            self.fields["place"] = PlaceField(
                seen, label=_("Where the deck is"), empty=_("Not said"), initial=self.instance.place_id or "",
                help_text=_("Such as the shelf its box is on. Only people who see that place see this."),
            )  # fmt: skip

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError(_("Give the deck a name."))
        return name

    def save(self, commit=True):
        self.instance.game = self.game
        if "format" not in self.fields:
            self.instance.format = card_games.CUSTOM if self.instance.format_name else ""
        elif self.instance.format != card_games.CUSTOM:
            self.instance.format_name = ""
        if "colors" in self.fields:
            self.instance.colors = self.cleaned_data["colors"]
        else:
            self.instance.colors = []
        if "place" in self.fields:
            self.instance.place = self.cleaned_data["place"]
        return super().save(commit)
