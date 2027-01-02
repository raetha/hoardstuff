"""For the templates: what the menu has of these features, and whether one is on."""

from django import template

from . import every, is_on

register = template.Library()


@register.simple_tag
def extra_links() -> list:
    return [extra for extra in every().values() if extra.is_on]


@register.simple_tag
def has_extra(key: str) -> bool:
    return is_on(key)
