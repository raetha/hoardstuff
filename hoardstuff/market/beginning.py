"""What is on when a server starts for the first time: nothing that the marketplace has, also of what comes with
HoardStuff. People start with types of their own, and the setup steps offer the rest.

docker/entrypoint.py asks for this at each start, once the database is up to date. So it also sees to a server from
before this was so, and to a backup of one that was just put back: those keep all they had on."""

from hoardstuff import extras, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.inventory.models import CollectionType
from hoardstuff.packages import installed


def settle() -> None:
    used = User.objects.exists()
    first = installed.decide(keep=used)
    if used:
        return
    if first:  # the types were copied into the database before this
        CollectionType.objects.filter(builtin=True).update(offered=False)
    # By what is saved, not by *first*: the same data folder can get another database before anyone set it up.
    for key in extras.APPS:
        if extras.option_of(key).key not in siteconfig.saved():
            extras.turn(key, False)
