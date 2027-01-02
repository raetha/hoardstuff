"""Files of pictures that something had until someone chose another one or none. They wait here for a while, so that
undoing can bring them back. A thing's own pictures wait as a Picture with a dropped_at instead."""

from .models import OldPicture


def keep(name: str, *, item=None, person=None) -> None:
    """In place of deleting the file. It goes with the thing or person it was for."""
    OldPicture.objects.get_or_create(name=name, defaults={"item": item, "person": person})


def take_back(name: str, **whose) -> bool:
    """Whether the file is still here, which something has again from now on."""
    found = OldPicture.objects.filter(name=name, **whose)
    if not found.update(name=f"-{name}"):
        return False
    OldPicture.objects.filter(name=f"-{name}").delete()  # only the row: see apps.py
    return True
