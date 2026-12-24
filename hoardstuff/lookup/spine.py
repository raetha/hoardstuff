from dataclasses import dataclass


@dataclass(frozen=True)
class Spine:
    """Where a source has a picture of a thing's spine, or of the side of its box."""

    url: str
    widest: float = 0.25  # of its height. A wider picture shows more than the spine, and isn't used
    # When the spine is only the right edge of a larger picture: how much of its width that is, in percent, and
    # what the width of the whole should be, measured in its height.
    edge: float = 0
    whole: float = 0
