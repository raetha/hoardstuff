"""Keywords that a small model recognizes in pictures. It runs on the server itself, once an administrator asks for it.

The model and the words are those of a plugin. Here is what goes through the pictures, keeps what the plugin says of
them, and shows it. Keywords are kept apart from everything that people fill in, and never change any of that. What
someone took away stays away, whatever the model finds later. See "Keywords from pictures" in docs/architecture.md."""

from hoardstuff import packages, siteconfig
from hoardstuff.plugins import running


def on() -> bool:
    return siteconfig.enabled("keywords") and running.sight() is not None


def shown(word: str) -> str:
    """A word in the language of whoever is looking."""
    plugin = running.sight()
    return str(running.safely(plugin.key, word, plugin.feature.shown, word)) if plugin else word


def found_by(query: str) -> list[str]:
    """The keywords that someone may mean by a word they search for."""
    return running.safely(running.sight().key, [], running.sight().feature.found_by, query) if on() else []


def words_for(kind) -> frozenset[str]:
    """The words to look for in a type. Any there are, in one that someone made: nobody knows what they collect."""
    plugin = running.sight()
    if not kind.builtin:
        return plugin.feature.words()
    says = kind.plugins.get(plugin.key)
    return plugin.feature.words(tuple(says["words"])) if says else frozenset()


def lookups() -> set[str]:
    """How the built-in types are looked up whose pictures are gone through."""
    return packages.with_plugin(running.sight().key)
