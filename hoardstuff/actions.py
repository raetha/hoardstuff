"""What people do, whichever way it comes in.

Each app has an actions.py with one function for each thing that someone can do in it. A page calls it, and so does the
API: both get the same checks, the same undo and the same things that follow. It gets the person, the number of what
they mean and what they want, and gives a Did or raises a Refused. It knows nothing of requests, pages or messages.

What someone filled in is read by a form, for a page and a program alike. An action gets it as a function, `fill`, that
makes the form for the thing it is given. It is called once nobody else can change the thing any more, so that the form
lies beside what others saved until now.

    def edit(person, pk, fill) -> Did:
        with history.doing(person, Action.Kind.EDIT, pk) as done:
            thing = open_to_change(person, pk)
            form = checked(fill(thing))
            ...
        return Did(done, _("Saved."), thing)"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Did:
    """What someone did. *done* is for history.tell(), with what undoes it, or None when nothing can."""

    done: Any
    says: str  # in words, for who did it
    thing: Any = None  # what it was done to, or what came of it
    beside: Any = None  # what else came of it, such as the picture that was added
    but: list[str] = field(default_factory=list)  # what didn't work, while the rest did


class Refused(Exception):  # noqa: N818 - nothing broke
    """It can't be done like that, and nothing is saved. *form* says what is wrong with each part, or *says* does."""

    def __init__(self, says: str = "", *, form=None):
        super().__init__(says)
        self.says, self.form = says, form


def checked(form):
    """The form, when all of it can be used."""
    if not form.is_valid():
        raise Refused(form=form)
    return form
