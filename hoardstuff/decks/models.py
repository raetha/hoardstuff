from django.conf import settings
from django.db import models
from django.db.models import F
from django.utils.translation import gettext_lazy as _

from hoardstuff import card_games
from hoardstuff.inventory.models import HERE, Collection, Item, Place


class Deck(models.Model):
    """Cards of one collection that someone plays with together. Everyone who sees the collection sees its decks.

    Being in a deck is beside having a place: the place of a card is where it goes back to. Ask keeping.py how many of
    a card are in which deck, since the rows can say more than there are."""

    LONGEST, LONGEST_WORD, LONGEST_NOTE = 80, 60, 2000

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="decks")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="decks")
    name = models.CharField(max_length=LONGEST)
    game = models.CharField(max_length=300, blank=True)  # as the maker of its cards says it
    format = models.CharField(max_length=20, blank=True)  # its type: a key in its game's deck_types, or CUSTOM
    format_name = models.CharField(max_length=LONGEST_WORD, blank=True)  # what someone calls a custom one
    style = models.CharField(max_length=LONGEST_WORD, blank=True)  # such as Aggro
    colors = models.JSONField(default=list, blank=True)  # what someone said. Empty for what its cards say
    note = models.TextField(max_length=LONGEST_NOTE, blank=True)
    # Where the deck itself is. As with a thing's place, only places.Places knows who may see it.
    place = models.ForeignKey(Place, models.SET_NULL, null=True, blank=True, related_name="decks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name

    @property
    def rules(self) -> card_games.CardGame:
        """What there is to know about its game."""
        return card_games.of(self.game)


class DeckCardQuerySet(models.QuerySet):
    def here(self):
        """Without cards that were removed or moved to another collection. Their rows stay, so that they are back in
        the deck when that is undone."""
        kept = {f"item__{name}": value for name, value in HERE.items()}
        return self.filter(**kept, item__collection=F("deck__collection"))


class DeckCard(models.Model):
    """Some of the copies of one card, in one part of a deck."""

    class Board(models.TextChoices):
        COMMANDER = "commander", _("Commander")
        MAIN = "main", _("Main deck")
        EXTRA = "extra", _("Extra deck")
        SIDE = "side", _("Sideboard")

    deck = models.ForeignKey(Deck, models.CASCADE, related_name="cards")
    item = models.ForeignKey(Item, models.CASCADE, related_name="deck_cards")
    board = models.CharField(max_length=9, choices=Board, default=Board.MAIN)
    count = models.PositiveSmallIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    objects = DeckCardQuerySet.as_manager()

    class Meta:
        ordering = ["added_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["deck", "item", "board"], name="once_in_a_part_of_a_deck")]
