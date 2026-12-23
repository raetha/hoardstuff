"""When backups are made, and whether whoever runs the server has to know that something is wrong with them."""

import logging
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from hoardstuff import siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.jobs import every as each

from . import busy, every, note, state

log = logging.getLogger(__name__)

RETRY_AFTER = 3 * 60 * 60  # seconds after a failure
STARTING = 60  # seconds a backup may take to get going
DAYS = {"day": 1, "week": 7}


def days() -> int:
    """How many days there are between backups. 0 when none are made."""
    return DAYS.get(siteconfig.get("backup_every"), 0)


def _number(key: str, least: int, most: int) -> int:
    try:
        return min(max(int(siteconfig.get(key)), least), most)
    except ValueError:
        return int(siteconfig.OPTIONS[key].default)


def hour() -> int:
    return _number("backup_hour", 0, 23)


def kept() -> int:
    return _number("backup_keep", 1, 365)


def due(now: datetime | None = None) -> bool:
    now = timezone.localtime(now)
    failed = state()
    if not days() or failed.get("error") and 0 <= now.timestamp() - failed.get("tried", 0) < RETRY_AFTER:
        return False
    if not User.objects.exists():
        return False
    moment = now.replace(hour=hour(), minute=0, second=0, microsecond=0)
    if moment > now:
        moment -= timedelta(days=1)
    made = every()
    return not made or made[0].made < moment - timedelta(days=days() - 1)


@each(minutes=10)
def back_up() -> None:
    if due():
        start()


def start(*, asked: bool = False) -> None:
    """Makes a backup in a process of its own. Reading a large database would slow every page down here, and the
    copy needs a second database, which other requests shouldn't see."""
    if asked:
        note(asked=time.time(), error="")
    command = [sys.executable, str(settings.BASE_DIR / "manage.py"), "backup"]
    if not asked:
        command.append("--scheduled")

    def work():
        code = subprocess.run(command, stdin=subprocess.DEVNULL, check=False).returncode
        if code and not state().get("error"):
            note(asked=0, error=_("Something stopped it before it was done. The container's log may say what."))

    threading.Thread(target=work, name="backup", daemon=True).start()


def under_way() -> bool:
    return busy() or 0 <= time.time() - state().get("asked", 0) < STARTING


def worry() -> str:
    """What is wrong with the backups, in a sentence, or nothing."""
    if not days():
        return ""
    if error := state().get("error"):
        return _("The last backup failed. %(error)s") % {"error": error}
    made = every()
    if not made:
        first = User.objects.order_by("date_joined").values_list("date_joined", flat=True).first()
        late = first and timezone.now() - first > timedelta(days=2)
        return _("There is no backup yet.") if late else ""
    if timezone.now() - made[0].made > timedelta(days=days() + 1):
        return _("The last backup is from %(day)s.") % {"day": date_format(timezone.localtime(made[0].made))}
    return ""
