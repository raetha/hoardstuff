"""The words that HoardStuff can recognize in a picture, and in what kinds of collections it looks for them.

A word is kept in English and translated where it is shown, as the words of the built-in types are. Never change the
first part of one that is there: it is what the database has. After any other change here, run scripts/make_words.py,
which writes the numbers for each model. Every picture is then judged again by itself, without looking at it anew.

Only words that did well on real pictures are here. What a picture can't tell isn't: whether a stone is real, who
made something, or anything about the people in it."""

import re
from functools import cache

from django.utils.translation import gettext
from django.utils.translation import gettext_noop as _

from .more_words import LOOSE, WITHIN
from .word import Word

SUBJECTS = (
    # Outdoors
    Word(_("Landscape"), "scenery countryside", ("a landscape painting", "a picture of a landscape")),
    Word(_("Mountains"), "mountain hills hill"),
    Word(_("Trees"), "tree woods"),
    Word(_("Forest"), "woods jungle"),
    Word(_("Garden"), "park"),
    Word(_("Sea"), "ocean seascape waves water", ("the sea", "ocean waves", "a seascape painting")),
    Word(_("River"), "stream water"),
    Word(_("Lake"), "pond water"),
    Word(_("Waterfall"), "water"),
    Word(_("Beach"), "coast shore sand"),
    Word(_("Desert"), "sand"),
    Word(_("Snow"), "winter ice"),
    Word(_("Sunset"), "sunrise dusk dawn"),
    Word(_("Night"), "dark", ("a night scene", "a painting of the night sky", "a photo taken at night")),
    Word(_("Moon"), "", ("the moon", "a painting of the moon", "a crescent moon in the sky")),
    Word(_("Stars"), "star space", ("stars in the night sky", "a pattern of stars")),
    Word(_("Storm"), "lightning rain", ("a storm", "a painting of a storm at sea", "lightning and dark clouds")),
    Word(_("Fire"), "flames"),
    # Places
    Word(_("City"), "town skyline cityscape", ("a city", "a cityscape", "a city skyline")),
    Word(_("Street"), "road alley"),
    Word(_("Houses"), "house building home cottage"),
    Word(_("Church"), "cathedral chapel", ("a church building", "a painting of a church", "a photo of a cathedral")),
    Word(_("Castle"), "fortress palace", ("a castle", "a painting of a castle", "a photo of a castle")),
    Word(_("Bridge"), "", ("a bridge over a river", "a painting of a bridge", "a photo of a bridge")),
    Word(_("Windmill"), "mill"),
    Word(_("Lighthouse"), "sea", strict=0.4),
    Word(_("Farm"), "barn field"),
    Word(_("Room"), "interior indoors", ("the interior of a room", "a painting of a room", "a photo of a room")),
    # People and stories
    Word(
        _("Portrait"), "face person",
        ("a portrait of a person", "a portrait painting", "a head and shoulders portrait"),
        strict=-1.1,
    ),
    Word(_("People"), "person crowd group", ("a group of people", "a painting of a group of people", "a crowd"), -0.3),
    Word(_("Children"), "child kids baby", ("children", "a painting of children", "a photo of a child")),
    Word(_("Dancers"), "dance dancing ballet"),
    Word(_("Musicians"), "music band"),
    Word(_("Soldiers"), "army war military"),
    Word(_("Battle"), "war fight"),
    Word(_("Angels"), "angel cherub wings"),
    Word(
        _("Mary and Jesus"), "madonna child christ religious bible",
        ("the Madonna and Child", "a painting of the Virgin Mary with baby Jesus"),
    ),
    Word(
        _("Crucifixion"), "cross christ jesus religious bible",
        ("the crucifixion of Christ", "Jesus on the cross"),  # not shown
    ),
    Word(_("Buddha"), "buddhist religious"),
    # Animals
    Word(_("Horses"), "horse pony animal"),
    Word(_("Dogs"), "dog puppy animal"),
    Word(_("Cats"), "cat kitten animal"),
    Word(_("Birds"), "bird animal"),
    Word(_("Owl"), "bird animal"),
    Word(_("Eagle"), "bird animal hawk falcon"),
    Word(_("Peacock"), "bird animal feathers"),
    Word(_("Chickens"), "chicken rooster hen bird animal"),
    Word(_("Ducks"), "duck swan goose bird animal"),
    Word(_("Fish"), "animal"),
    Word(_("Shells"), "shell seashell"),
    Word(_("Butterflies"), "butterfly moth insect"),
    Word(_("Insects"), "insect bee beetle dragonfly bug", ("an insect", "a painting of insects", "a beetle or a bee")),
    Word(_("Cows"), "cow cattle bull animal"),
    Word(_("Sheep"), "lamb goat animal"),
    Word(_("Lion"), "animal cat"),
    Word(_("Tiger"), "animal cat"),
    Word(_("Elephant"), "animal"),
    Word(_("Monkey"), "ape animal", strict=0.3),
    Word(_("Deer"), "stag animal"),
    Word(_("Rabbits"), "rabbit hare bunny animal"),
    Word(_("Snake"), "serpent reptile animal"),
    Word(_("Bear"), "animal"),
    Word(_("Fox"), "animal"),
    Word(_("Wolf"), "wolves animal"),
    Word(_("Frog"), "toad animal"),
    Word(_("Turtle"), "tortoise animal"),
    Word(_("Whale"), "dolphin animal", strict=0.4),
    Word(_("Dragon"), "monster fantasy"),
    Word(_("Unicorn"), "horse fantasy"),
    Word(_("Dinosaur"), "fossil"),
    # Plants, food and things
    Word(_("Flowers"), "flower floral bouquet blossom plant"),
    Word(_("Roses"), "rose flower"),
    Word(_("Sunflowers"), "sunflower flower"),
    Word(_("Tulips"), "tulip flower"),
    Word(_("Leaves"), "leaf plant foliage"),
    Word(_("Still life"), "", ("a still life", "a still life painting", "a still life with objects on a table")),
    Word(_("Fruit"), "apple grapes orange food"),
    Word(_("Food"), "meal bread cake"),
    Word(_("Books"), "book reading"),
    Word(_("Musical instruments"), "music instrument guitar violin piano"),
    Word(_("Skull"), "skeleton death bones"),
    Word(_("Hearts"), "heart love", ("a heart shape", "hearts", "a picture of a heart symbol")),
    Word(_("Cross"), "crucifix religious", ("a cross", "a crucifix", "a photo of a cross pendant")),
    Word(_("Clock"), "time"),
    Word(_("Mask"), "face"),
    Word(_("Fan"), "", ("a folding hand fan", "a photo of a hand fan", "a painted fan")),
    Word(_("Crown"), "royal king queen"),
    Word(_("Coat of arms"), "heraldry shield emblem crest"),
    Word(_("Sword"), "dagger knife weapon"),
    Word(_("Ships"), "ship boat sail sailing vessel", ("a ship", "a painting of ships at sea", "a sailing ship")),
    Word(_("Boats"), "boat rowing canoe"),
    Word(_("Cars"), "car automobile vehicle"),
    Word(_("Trains"), "train locomotive railway"),
    Word(_("Airplanes"), "airplane aeroplane plane aircraft"),
    Word(_("Bicycles"), "bicycle bike cycling"),
    Word(_("Spaceship"), "rocket space astronaut", ("a spaceship", "a rocket in space", "a picture of a spacecraft")),
    Word(_("Robot"), "android machine"),
    Word(_("Map"), "chart atlas", strict=0.4),
    Word(_("Flag"), "banner", strict=0.4),
)  # fmt: skip
MEDIA = (
    Word(  # also when it still shows something, such as a turtle of colored shapes
        _("Abstract"), "",
        ("abstract art", "an abstract painting of an animal", "an abstract painting of people",
         "a colorful abstract painting"),
    ),
    Word(_("Geometric pattern"), "shapes", ("a geometric pattern", "a photo of a geometric pattern")),
    Word(_("Watercolor"), "watercolour painting", ("a watercolor painting", "this is a watercolor")),
    Word(_("Drawing"), "sketch pencil ink", ("a pencil drawing", "an ink drawing", "a sketch on paper"), -0.4),
    Word(
        _("Japanese print"), "woodblock ukiyo-e japan",
        ("a Japanese woodblock print", "an ukiyo-e print", "a photo of a Japanese print"),
    ),
    Word(_("Black and white photo"), "photograph", ("a black and white photograph of people", "an old photograph")),
    Word(_("Sculpture"), "statue figure bust carving", ("a statue", "a sculpture", "a photo of a statue"), -0.7),
    Word(_("Pottery"), "ceramic vase porcelain bowl", ("a vase", "pottery", "a photo of a ceramic vessel"), -0.7),
    Word(_("Textile"), "fabric cloth tapestry quilt", ("a textile", "a tapestry", "a piece of fabric"), -0.4),
    Word(_("Stained glass"), "window"),
    Word(_("Mosaic"), "tiles"),
    Word(_("Calligraphy"), "writing lettering script"),
    Word(_("Poster"), "advertisement", ("a poster", "a vintage advertising poster", "a photo of a poster")),
    Word(_("Cartoon"), "comic caricature illustration", ("a cartoon", "a comic drawing", "a caricature")),
    Word(_("Street art"), "graffiti mural", ("street art", "graffiti on a wall", "a mural")),
    Word(_("Miniature portrait"), "small face", ("a miniature portrait", "a portrait miniature in a frame"), 0.6),
)  # fmt: skip
STYLES = (  # the ones that a picture can tell. Cubism, surrealism, art deco and art nouveau did badly
    Word(
        _("Impressionism"), "impressionist style",
        ("impressionism", "an impressionist painting", "an impressionist landscape painting",
         "a painting with loose impressionist brush strokes"),
    ),
    Word(_("Renaissance"), "style old master", ("renaissance art", "a renaissance painting")),
    Word(_("Pop art"), "style", ("pop art", "a pop art painting"), 0.8),
    Word(_("Psychedelic"), "style hippie", ("psychedelic art", "a psychedelic painting"), 0.5),
    Word(_("Child's drawing"), "children kid kids", ("a child's drawing", "a drawing by a child"), 0.3),
    Word(  # not a signature, which is too small to count
        _("Writing"), "handwriting handwritten words text quote lettering",
        ("a picture with words written on it", "art with handwritten words", "a drawing with a handwritten quote",
         "a poster with text"),
    ),
)  # fmt: skip
KINDS = (  # of a piece of jewelry, which mostly is only one of these
    Word(_("Earrings"), "earring studs hoops"),
    Word(_("Ring"), "rings band", ("a finger ring", "a photo of a ring", "jewelry: a ring")),
    Word(_("Necklace"), "necklaces choker"),
    Word(_("Bracelet"), "bracelets bangle"),
    Word(_("Brooch"), "brooches pin"),
    Word(_("Pendant"), "pendants locket", ("a pendant", "a photo of a pendant", "a locket")),
    Word(_("Wristwatch"), "watch watches time", ("a wristwatch", "a photo of a wristwatch")),
    Word(_("Pocket watch"), "watches time"),
    Word(_("Cufflinks"), "cufflink", ("a pair of cufflinks", "a photo of cufflinks")),
    Word(_("Tiara"), "crown diadem"),
    Word(_("Hair comb"), "hairpin"),
    Word(_("Buckle"), "belt", ("a belt buckle", "a photo of a buckle")),
    Word(_("Medal"), "medals medallion"),
)
STONES = (  # and other materials, as far as they show
    Word(
        _("Diamonds"), "diamond gem stone sparkling",
        ("diamond jewelry", "a photo of jewelry with diamonds", "sparkling clear gemstones"),
    ),
    Word(_("Pearls"), "pearl", ("pearls", "pearl jewelry", "a photo of jewelry with pearls"), 0.3),
    Word(_("Red stones"), "ruby rubies garnet gem", ("ruby jewelry", "a photo of jewelry with red gemstones")),
    Word(_("Blue stones"), "sapphire sapphires gem", ("sapphire jewelry", "a photo of jewelry with blue gemstones")),
    Word(_("Green stones"), "emerald emeralds jade", ("emerald jewelry", "a photo of jewelry with green gemstones")),
    Word(_("Purple stones"), "amethyst amethysts", ("amethyst jewelry", "a photo of jewelry with purple gemstones")),
    Word(_("Turquoise"), "blue stone", ("turquoise jewelry", "a photo of turquoise stones")),
    Word(_("Amber"), "", ("amber jewelry", "a photo of amber stones")),
    Word(_("Opal"), "opals", ("opal jewelry", "a photo of an opal"), 0.4),
    Word(_("Beads"), "bead beaded", ("beads", "a photo of beads", "a string of beads")),
    Word(_("Cameo"), "", ("a cameo", "a photo of a cameo brooch with a carved face")),
    Word(_("Enamel"), "", ("enamel jewelry", "a photo of colorful enamel jewelry")),
    Word(_("Gold"), "golden yellow metal", ("gold jewelry", "a photo of gold jewelry"), -0.5),
    Word(_("Silver"), "metal", ("silver jewelry", "a photo of silver jewelry"), 0.3),
)  # fmt: skip
MORE = (*LOOSE, *(word for group in WITHIN.values() for word in group))
ALL = {word.key: word for word in (*SUBJECTS, *MORE, *MEDIA, *STYLES, *KINDS, *STONES)}
# The broader word of each that has one. A few of the first words belong with those in more_words.py.
BROADER = {word.key: broader for broader, group in WITHIN.items() for word in group} | {
    "Owl": "Birds", "Eagle": "Birds", "Peacock": "Birds", "Chickens": "Birds", "Ducks": "Birds",
    "Lion": "Cats", "Tiger": "Cats", "Leopard": "Cats", "Cheetah": "Cats", "Puma": "Cats",
    "Roses": "Flowers", "Sunflowers": "Flowers", "Tulips": "Flowers",
}  # fmt: skip

# What to look for, by the key of a built-in type. Those that have their details from a source are left out: a novel
# with a horse on its cover isn't what someone looking for horses wants.
BUILT_IN = {
    "art": (SUBJECTS, MORE, MEDIA, STYLES),
    "jewelry": (KINDS, STONES, SUBJECTS, MORE),
    "stamps": (SUBJECTS, MORE),
}
MADE_HERE = (SUBJECTS, MORE, MEDIA, STYLES, KINDS, STONES)  # for the types that people made, whatever they collect
MOST, MOST_STONES = 10, 3  # words for one picture, the surest first


@cache
def for_type(slug: str | None) -> frozenset[str]:
    """The words to look for in a built-in type, or in one that someone made when *slug* is None."""
    groups = MADE_HERE if slug is None else BUILT_IN.get(slug, ())
    return frozenset(word.key for group in groups for word in group)


def shown(key: str) -> str:
    """A word in the language of whoever is looking."""
    return gettext(key) if key in ALL else key


def _plain(word: str) -> str:
    """Without what makes it more than one: cherries and cherry are the same word here."""
    word = re.sub(r"ies$", "y", word) if len(word) > 4 else word
    return re.sub(r"(?<=[sxh])es$|(?<=[^s])s$", "", word) if len(word) > 3 else word


@cache
def _finds() -> dict[str, set[str]]:
    found = {}
    for key, word in ALL.items():
        for one in re.findall(r"[\w'-]+", f"{key} {word.also}".casefold()):
            found.setdefault(_plain(one), set()).add(key)
    return found


def found_by(query: str) -> list[str]:
    """The words that someone may mean by a word they search for: "boat" and "sail" find ships too. It goes by whole
    words, since a "car" would otherwise be a cardinal and a carrot. In other languages an ending may differ."""
    query = query.casefold()
    if len(query) < 3:
        return []
    found = set(_finds().get(_plain(query), ()))
    for key in ALL:
        if (said := shown(key)) != key:
            found |= {key for one in said.casefold().split() if one.startswith(query) and len(one) - len(query) < 3}
    return [key for key in ALL if key in found]
