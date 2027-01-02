"""What the pages of plugins can use beside what every template of Django has."""

from django import template
from django.template.loader import render_to_string
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from . import speaking
from .asking import need

register = template.Library()


def _ours(name: str, given: dict) -> str:
    """One of HoardStuff's own templates, in the middle of one of a plugin. What it says is HoardStuff's."""
    with speaking.ours():
        return mark_safe(render_to_string(name, given))  # noqa: S308


@register.simple_tag
def picture(thing):
    """The picture of a thing, or its drawn cover."""
    item = thing._item
    return _ours("_cover.html", {"item": item, "small": 1})


@register.simple_tag
def front(thing):
    """The same for a fan of things that stand before one another, such as the cards of a deck."""
    look = thing._item.look
    return format_html('<span class="front card" style="{}">{}</span>', look.front, picture(thing))


@register.simple_tag
def place(where):
    """A place with all that it is in. Bundle.place gives it."""
    return _ours("_where.html", {"trail": where._place.trail}) if where else ""


@register.simple_tag
def whose_in(thing):
    """Who has a thing and in which collection: "You have it in Coins". The plugin has to ask for `people`."""
    need(thing._here._asks, "people")
    given = {"other": thing._item, "user": thing._here._user}
    return _ours("_whose_in.html", given)


@register.simple_tag
def field(one, among=()):
    """A field of a form with its label, its help and what is wrong with it. *among* are texts to suggest."""
    return _ours("_field.html", {"field": one, "among": among})


@register.simple_tag(takes_context=True)
def address(context, page):
    """That of a page of the plugin: {% address "new/" %}."""
    return context["here"].address(page)


@register.simple_tag(takes_context=True)
def scan_into(context, bundle):
    """That of the page where things are scanned and looked up, to put them in this one too."""
    return context["here"].scan_address(bundle)
