from hoardstuff.plugins.features import _, forms, gettext_lazy

from .places import read


class BookForm(forms.Form):
    """What a book is called, and what has a place in it."""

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
    lines = forms.CharField(
        label=gettext_lazy("Stamps with a place in it"),
        max_length=20_000,
        widget=forms.Textarea(attrs={"rows": 10, "spellcheck": "false"}),
        help_text=gettext_lazy(
            "One on each line: a catalogue number, a number and a name, or a year and a name, such as 1840 Penny "
            "Black. A row of numbers goes in one line, such as 1-40. Put a ? in front of a rarity, so that it doesn't "
            "count."
        ),
    )

    def clean_lines(self):
        lines = self.cleaned_data["lines"]
        if not read(lines):
            raise forms.ValidationError(_("Give at least one."))
        return lines
