from hoardstuff.plugins.features import _, forms, gettext_lazy

from .places import read


class BookForm(forms.Form):
    """A book of one's own: what it is called, and what has a place in it."""

    name = forms.CharField(label=gettext_lazy("Name"), max_length=120)
    maker = forms.CharField(
        label=gettext_lazy("Country"),
        max_length=300,
        required=False,
        help_text=gettext_lazy("Only things from there fill a place. Leave empty for any."),
    )
    face_value = forms.CharField(
        label=gettext_lazy("Face value"),
        max_length=60,
        required=False,
        help_text=gettext_lazy("Such as 1 cent. Leave empty for any."),
    )
    lines = forms.CharField(max_length=20_000, widget=forms.Textarea(attrs={"rows": 10, "spellcheck": "false"}))

    def __init__(self, given, initial: dict, *, stamps: bool):
        super().__init__(given, initial=initial)
        self.stamps, lines = stamps, self.fields["lines"]
        if stamps:
            lines.label = _("Stamps with a place in it")
            lines.help_text = _(
                "One on each line: a catalogue number, a number and a name, or a year and a name, such as 1840 Penny "
                "Black. A row of numbers goes in one line, such as 1-40."
            )
        else:
            lines.label = _("Coins with a place in it")
            lines.help_text = _(
                "One on each line, such as 1909-S VDB. A row of years goes in one line, with its mint marks if it has "
                "any: 1950-1965, 1950-1965 P D, or 1999-today. Put a ? in front of a rarity, so that it doesn't count."
            )

    def clean_lines(self):
        lines = self.cleaned_data["lines"]
        if not read(lines, stamps=self.stamps):
            raise forms.ValidationError(_("Give at least one."))
        return lines
