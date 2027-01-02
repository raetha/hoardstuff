"""What a plugin gets for its parts on HoardStuff's own pages: one person, and all the collections they can see that the
plugin is for. It only looks: nothing here changes anything."""

from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from functools import cached_property
from urllib.parse import urlencode

from django.urls import reverse

from hoardstuff.bundles import learning
from hoardstuff.bundles.models import Bundle as Kept
from hoardstuff.inventory import facets
from hoardstuff.inventory.access import shelves_of
from hoardstuff.inventory.models import Collection

from .asking import need
from .here import Bundle, Found, Shelf, Someone, Thing, Told, _alike


def names_in(maker: str) -> list[str]:
    """Each of those who made a thing, as HoardStuff tells them apart: "Ann Lee, Bo Ray" are two."""
    return [name for _key, name in facets.makers_in(maker)]


class Around(Someone):
    @cached_property
    def _shelves(self) -> dict[int, Collection]:
        plugin = self._installed.key
        return {pk: shelf for pk, shelf in shelves_of(self._user).items() if plugin in shelf.type.plugins}

    def _shelf_of(self, kept) -> Collection:
        return self._shelves[kept.collection_id]

    @property
    def shelves(self) -> list[Shelf]:
        """The collections, by name."""
        return [Shelf(shelf, self._asks, self._installed.key) for shelf in self._shelves.values()]

    def alike(self, how: Callable[[Told], Hashable], kinds: Iterable[str] = ()) -> dict[Hashable, list[Found]]:
        """What is in all of them, by what *how* makes of each thing: see Here.alike(). With *kinds*, such as "books",
        only what is in collections of those."""
        need(self._asks, "things")
        found, kinds = defaultdict(list), {*kinds}
        for pk, shelf in self._shelves.items():
            if kinds and shelf.type.lookup not in kinds:
                continue
            for key, some in _alike(pk, how).items():
                found[key] += [Found(n, False, whose in (None, self._user.pk)) for n, whose in some]
        return dict(found)

    def known(self, numbers) -> dict[int, Thing]:
        """The things with these numbers."""
        return self._known(numbers, self._shelves)

    def bundles(self, kind: str) -> list[Bundle]:
        """What the plugin keeps of this kind in any of them, by name."""
        found = Kept.objects.filter(plugin=self._installed.key, kind=self._installed.kinds[kind].key)
        found = list(found.filter(collection__in=list(self._shelves)).select_related("owner", "place"))
        for kept in found:
            kept.collection = self._shelves[kept.collection_id]
        return [Bundle(kept, self) for kept in found]

    def learned(self, kind: str, names: Iterable[str]) -> dict[str, dict]:
        """What the plugin's jobs found out about these names, for those that it is known of. Ask about all names at
        once."""
        return learning.known(self._installed.learns[kind], names)

    def made_by_address(self, name: str) -> str:
        """That of the page with everything by one maker."""
        keys = [key for key, _name in facets.makers_in(name)]
        return f"{reverse('search')}?{urlencode({'maker': keys[0] if keys else name})}"
