"""What a page of a plugin answers with."""

from dataclasses import dataclass, field


@dataclass
class Shown:
    """One of the plugin's own templates, filled in. It only has what is given here, nothing of HoardStuff's."""

    template: str
    context: dict = field(default_factory=dict)
    title: str = ""  # of a page of its own, or the heading of a part on the page of a thing
    wide: bool = False  # whether the template makes its own margins
    # The same for another program, of a part on a page of HoardStuff: texts, numbers, yes or no, lists and dicts.
    data: dict | None = None


@dataclass
class Away:
    """To another page: an address that Here or a Bundle gave."""

    address: str
    onward: bool = False  # to the next step of a task, and not to its end
