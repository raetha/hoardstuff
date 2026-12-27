"""The mark of a service: its own icon where it lets others show that, and otherwise the first letter of its name.

What each service allows is in docs/integrations.md, "Icons". Theirs come black on a white tile, whatever the theme,
because several of them allow no other colours."""

from django import template
from django.utils.html import format_html, format_html_join

register = template.Library()


@register.simple_tag
def card_sources():
    """Where the details of cards come from, a plugin for each game."""
    from hoardstuff import lookup

    return lookup.card_sources()


@register.simple_tag
def service_mark(plugin):
    """The mark of a plugin, or of the one with this key. Its name always stands beside it, so it is only a picture."""
    if isinstance(plugin, str):
        from .loading import loaded  # it needs the settings, which name this file

        plugin = loaded().plugins.get(plugin)
        if plugin is None:  # someone turned it off
            return ""
    if not plugin.icon:
        return format_html('<b class="mark" aria-hidden="true">{}</b>', str(plugin.name)[:1])
    parts = [(plugin.icon, "currentColor")] if isinstance(plugin.icon, str) else plugin.icon
    paths = format_html_join("", '<path d="{}" fill="{}"/>', parts)
    return format_html('<svg class="mark" viewBox="0 0 24 24" aria-hidden="true">{}</svg>', paths)
