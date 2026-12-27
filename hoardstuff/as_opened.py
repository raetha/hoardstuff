"""Forms that someone has open while somebody else changes the same thing.

A form sends everything it shows, also what this person never touched. So each form says what it showed when it was
opened, and what comes back is laid beside that and beside what is there now:

    only someone else changed it    what they saved stays
    only this person changed it     it is saved
    both did, and differently       it is asked about, and saving again keeps this person's

The form goes on a page with {{ form.opened }}, which without anything else works in every browser. One that comes
without it, from a script or a page from before an update, is saved as it is."""

import json
from hashlib import blake2b

from django.forms.utils import flatatt
from django.utils.html import format_html
from django.utils.text import Truncator
from django.utils.translation import gettext as _

NAME = "as_opened"


def _mark(said) -> str:
    """Short, since a form can hold long notes. Nothing stays nothing, which most fields are."""
    text = json.dumps(said, default=str).replace("\\r\\n", "\\n")
    return "" if said in ("", None, False, [], [""]) else blake2b(text.encode(), digest_size=6).hexdigest()


class AsOpened:
    """For a form about something that several people can change. It goes before the form's own class."""

    not_compared = ()  # fields that only ask for something, and show nothing that is there
    also_new = False  # whether the thing can start to be there while the form is open

    @property
    def _is_shared(self) -> bool:
        """Whether there is something that others can have changed. What is only being added isn't there yet."""
        return self.also_new or bool(self.instance.pk)

    def _compared(self) -> list[str]:
        return [
            name
            for name, field in self.fields.items()
            if name not in self.not_compared and not field.widget.needs_multipart_form and not field.disabled
        ]

    def _said_now(self, name: str):
        """What a browser would send for this field if nobody touched it."""
        field, widget = self.fields[name], self.fields[name].widget
        value = field.prepare_value(self.get_initial_for_field(field, name))
        if hasattr(widget, "check_test"):
            return bool(widget.check_test(value))
        said = widget.format_value(value)
        return [str(one) for one in said if one != ""] if isinstance(said, list | tuple) else said or ""

    def _said_typed(self, name: str):
        """What it did send."""
        field, widget = self.fields[name], self.fields[name].widget
        value = widget.value_from_datadict(self.data, self.files, self.add_prefix(name))
        if hasattr(widget, "check_test"):
            return bool(value)
        said = widget.format_value(field.prepare_value(value))
        return [str(one) for one in said if one != ""] if isinstance(said, list | tuple) else said or ""

    def _leave(self, name: str) -> None:
        """Goes on as if the field had come back as it is now."""
        key, said = self.add_prefix(name), self._said_now(name)
        if said is False:
            self.data.pop(key, None)
        else:
            self.data.setlist(key, said if isinstance(said, list) else ["on" if said is True else said])

    def _shown(self, name: str) -> str:
        """What is there now, in words."""
        field, said = self.fields[name], self._said_now(name)
        if isinstance(said, bool):
            return _("yes") if said else _("no")
        if choices := getattr(field, "choices", None):
            words = {str(key): str(label) for key, label in choices}
            return ", ".join(words.get(one, one) for one in said)
        return Truncator(", ".join(said) if isinstance(said, list) else said).chars(160)

    @property
    def opened(self) -> str:
        """The field that says what this form shows. Once someone was asked, that is what they were told."""
        if not self._is_shared:
            return ""
        marks = {name: mark for name in self._compared() if (mark := _mark(self._said_now(name)))}
        about = {"type": "hidden", "name": self.add_prefix(NAME), "value": json.dumps(marks, separators=(",", ":"))}
        return format_html("<input{}>", flatatt(about))

    def _was_opened_as(self) -> dict | None:
        try:
            said = json.loads(self.data.get(self.add_prefix(NAME), ""))
        except ValueError, RecursionError:
            return None
        return said if isinstance(said, dict) else None

    def full_clean(self):
        both = []
        if self.is_bound and self._is_shared and (opened := self._was_opened_as()) is not None:
            self.data = self.data.copy()
            for name in self._compared():
                was, now = opened.get(name, ""), _mark(self._said_now(name))
                if now == was:
                    continue
                typed = _mark(self._said_typed(name))
                if typed == was:
                    self._leave(name)
                elif typed != now:
                    both.append(name)
        super().full_clean()
        for name in both:
            self._ask_about(name)

    def _ask_about(self, name: str) -> None:
        if now := self._shown(name):
            says = _("Someone changed this to “%(now)s” while you had it open. Save again to keep yours.")
            self.add_error(name, says % {"now": now})
        else:
            self.add_error(name, _("Someone emptied this while you had it open. Save again to keep yours."))
