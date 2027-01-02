"""The mark of a package: the icon from its folder, or else the first letter of its name.

Its name always stands beside it, so it is only a picture. Those of services are their own, where they let others show
that: what each allows is in docs/integrations.md, "Icons". Theirs come black on a white tile, whatever the theme,
because several of them allow no other colours. Those of types and features are drawings of ours, in the theme's
colours."""

from django import template
from django.utils.html import format_html, format_html_join

from hoardstuff import packages
from hoardstuff.inventory.wording import said

register = template.Library()


@register.simple_tag
def card_sources():
    """Where the details of cards come from, a plugin for each game."""
    from hoardstuff import lookup

    return lookup.card_sources()


def _drawn(icon: packages.icons.Icon, name: str, own: bool = True):
    if not icon:
        return format_html('<b class="mark" aria-hidden="true">{}</b>', str(name)[:1])
    paths = format_html_join("", "<path{}/>", ((format_html_join("", ' {}="{}"', path.items()),) for path in icon))
    kind = "mark own" if own else "mark"
    return format_html(
        '<svg class="{}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">{}</svg>',
        kind, paths,
    )  # fmt: skip


@register.simple_tag
def service_mark(plugin):
    """The mark of a plugin, or of the one with this key."""
    if isinstance(plugin, str):
        from .loading import loaded  # it needs the settings, which name this file

        plugin = loaded().plugins.get(plugin)
        if plugin is None:  # someone turned it off
            return ""
    return _drawn(plugin.icon, plugin.name, own=False)


@register.simple_tag
def package_mark(one):
    """The mark of what the marketplace has, or of what is here: a catalog.Entry."""
    return _drawn(one.icon, one.name, own=one.section != "services")


@register.simple_tag
def type_mark(kind):
    """The mark of a CollectionType. One that someone made has a letter."""
    package = packages.EVERY.get(kind.slug) if kind.builtin else None
    return _drawn(package.icon if package else (), said(kind.name, kind))
