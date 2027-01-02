"""What every page does that adds something a source found."""

from . import additions, details, history


def take_in(item, found, *, finish: str = "", copies: int = 1) -> None:
    """Fills in and saves a new thing with a result, inside history.doing. Its cover and last details come afterwards,
    with filling.complete_soon."""
    details.take(item, found)
    if finish:
        # The person's own word, which no source takes back.
        details.write(item, "data.finish", finish)
        item.edited = [*item.edited, "data.finish"]
    item.copies = copies
    item.save()
    history.made(item)
    additions.find_listed(item)
