"""Recognizing cards with the camera."""

from hoardstuff.plugins.features import Feature, gettext_lazy

from .known import Known


class CardScanning(Feature):
    camera = {
        "photo": gettext_lazy("Photo of a card or a barcode"),
        "closest": gettext_lazy("Show the closest cards"),
    }
    fetched = {
        "cards": {
            "about": gettext_lazy("Recognizing cards with the camera"),
            "here": gettext_lazy(
                "The list of what all cards look like is here. A new one comes every week, and phones only send a "
                "short code to compare with it."
            ),
            "not_here": gettext_lazy(
                "Once someone here has a collection of cards, this server gets a list of what all cards look like, and "
                "a new one every week."
            ),
        },
    }

    def read(self, name, body):
        return Known.unpack(body)
