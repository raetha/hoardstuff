"""What a photo is of, as a thing that someone holds in front of the camera: a coin, a chair, a book.

The words in words.py say what is *in* a picture, and a painting of a chair has a chair in it. These say what the thing
itself is, and only one of them can be right. The package of a type names those that go in it, in `looks_like`. A name
is what packages go by: never rename one. After a change, run scripts/make_things.py."""

from hoardstuff.plugins.features import _ as gettext
from hoardstuff.plugins.features import arrays, np
from hoardstuff.plugins.features import gettext_noop as _

THINGS = {  # and how each is asked for
    _("Painting"): (
        "a photo of a framed painting on a wall", "a photo of an oil painting", "a watercolor painting",
        "an abstract painting", "a photo of a painting on canvas",
    ),
    _("Drawing or print"): (
        "a photo of a framed art print", "a pencil drawing on paper", "a framed drawing", "an etching or engraving",
        "a Japanese woodblock print",
    ),
    _("Poster"): ("a photo of a poster", "a vintage advertising poster", "a movie poster"),
    _("Sculpture"): (
        "a photo of a sculpture", "a statue", "a bronze figure on a base", "a carved wooden figure",
    ),
    _("Framed photograph"): ("a framed photograph on a wall", "a fine art photograph in a frame"),
    _("Furniture"): (
        "a photo of a piece of furniture", "a photo of a chair", "a photo of a wooden table", "a photo of a sofa",
        "a photo of a cabinet", "a photo of a chest of drawers", "a photo of a desk", "a photo of a bookcase",
        "a photo of a bed", "a photo of a wardrobe", "a photo of a stool", "an antique armchair",
    ),
    _("Jewelry"): (
        "a photo of jewelry", "a photo of a ring", "a photo of a necklace", "a photo of earrings",
        "a photo of a bracelet", "a photo of a brooch", "a photo of a pendant",
    ),
    _("Watch"): ("a photo of a wristwatch", "a photo of a pocket watch"),
    _("Coin"): ("a photo of a coin", "a photo of coins", "a close-up of an old coin", "a silver coin", "a gold coin"),
    _("Banknote"): ("a photo of a banknote", "a photo of paper money", "a dollar bill"),
    _("Stamp"): ("a photo of a postage stamp", "a page of postage stamps", "a postage stamp with a perforated edge"),
    _("Book"): ("a photo of a book", "the cover of a book", "the spine of a book", "an old leather book",
                "a stack of books"),
    _("Comic book"): ("the cover of a comic book", "a photo of a comic book", "a page of a comic", "a manga volume"),
    _("Film on disc"): ("a photo of a DVD case", "a Blu-ray movie case", "the cover of a DVD", "a VHS tape"),
    _("Record or CD"): (
        "a photo of a vinyl record", "a vinyl record sleeve", "an album cover", "a photo of a compact disc",
        "a CD in a jewel case", "a music cassette",
    ),
    _("Board game"): (
        "the box of a board game", "a photo of a board game", "a board game with pieces on a table",
        "a jigsaw puzzle", "a chess set",
    ),
    _("Video game"): (
        "a photo of a video game case", "a video game cartridge", "a video game disc", "a video game console",
        "a game controller", "a handheld game console",
    ),
    _("LEGO"): ("a photo of a LEGO set", "a LEGO box", "LEGO bricks", "a model built of LEGO", "a LEGO minifigure"),
    _("Card of a card game"): (
        "a photo of a trading card", "a Pokémon card", "a Magic: The Gathering card", "a Yu-Gi-Oh! card",
    ),
    _("Sports card"): (
        "a baseball card", "a photo of a sports trading card", "a basketball card of a player", "a football card",
    ),
    # What HoardStuff has no type for. It still says what it sees, and a type that someone makes can name one.
    _("Playing cards"): ("a deck of playing cards", "a playing card"),
    _("Musical instrument"): (
        "a photo of a guitar", "a photo of a violin", "a photo of a piano", "a photo of a trumpet", "a drum",
        "a musical instrument",
    ),
    _("Camera"): ("a photo of a camera", "a vintage film camera", "a camera lens"),
    _("Doll or soft toy"): ("a photo of a doll", "a teddy bear", "a stuffed animal"),
    _("Toy vehicle"): ("a toy car", "a die-cast model car", "a model train", "a model airplane"),
    _("Action figure"): ("an action figure", "a collectible figurine", "a vinyl figure in a box"),
    _("Pottery or glass"): (
        "a ceramic vase", "a porcelain plate", "a teapot", "a glass vase", "a pottery bowl", "a porcelain figurine",
    ),
    _("Clock"): ("a photo of a wall clock", "a mantel clock", "a grandfather clock"),
    _("Lamp"): ("a photo of a lamp", "a table lamp", "a floor lamp"),
    _("Rug or textile"): ("a photo of a rug", "a woven tapestry", "a quilt"),
    _("Map"): ("an old map", "a printed map"),
    _("Postcard"): ("a postcard", "an old postcard"),
    _("Medal or badge"): ("a medal on a ribbon", "a military medal", "an enamel pin badge"),
    _("Knife or sword"): ("a pocket knife", "a sword", "a dagger"),
    _("Tool"): ("a photo of a hand tool", "a power drill", "a hammer", "a wrench"),
    _("Shoes"): ("a photo of a pair of shoes", "sneakers"),
    _("Clothes"): ("a photo of a shirt", "a photo of a dress", "a jacket on a hanger"),
    _("Bag"): ("a photo of a handbag", "a backpack"),
    _("Bottle"): ("a bottle of wine", "a bottle of whisky", "a beer bottle"),
    _("Stone or mineral"): ("a mineral specimen", "a crystal", "a fossil"),
    _("Kitchenware"): ("a cooking pot", "cutlery", "a kitchen appliance", "a mug"),
    _("Electronics"): ("a laptop computer", "a mobile phone", "a radio", "a television", "a computer keyboard"),
}  # fmt: skip
NOTHING = (  # nobody's thing: what a camera sees when it isn't held at one
    "a photo of a person", "a selfie", "a group of people", "a photo of a dog", "a photo of a cat", "a wild animal",
    "a bird", "a photo of food", "a plate of food", "a house plant", "flowers in a garden", "a tree", "a landscape",
    "a city street", "a building", "a parked car", "the sky", "the sea", "a hand", "a floor", "an empty wall",
    "a carpet", "a blurry photo", "a dark photo", "a blank sheet of paper", "a barcode", "a screenshot", "a sports match",
    "a boat on the water", "a bicycle", "a crowd at a concert", "an airplane in the sky",
)  # fmt: skip
ASKED = [(key, text) for key, texts in {**THINGS, "": NOTHING}.items() for text in texts]
SHARP = 110  # how much a small difference counts, which is how the models were taught


class Namer:
    """What one model has for the things. *data* gives a file of our folder `data`, from scripts/make_things.py."""

    def __init__(self, name: str, data):
        found = arrays(data(f"{name}-things.npz"))
        self.keys = [str(key) for key in found["keys"]]
        self.said = found["numbers"].astype(np.float32) / 32767

    def chances(self, numbers) -> dict[str, float]:
        """How likely each thing is, the likeliest first, and "" for none of them. Together they are 1."""
        alike = self.said @ numbers
        each = np.exp((alike - alike.max()) * SHARP)
        found = {}
        for key, one in zip(self.keys, each / each.sum(), strict=True):
            found[key] = found.get(key, 0.0) + float(one)
        return dict(sorted(found.items(), key=lambda one: -one[1]))


def shown(key: str) -> str:
    return gettext(key) if key in THINGS else key
