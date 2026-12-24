import time

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import DeviceSignIn, Plugin, Read, Record, ServiceError, Status, ask, day, rating

ADDRESS = "https://api.trakt.tv"
CLIENT_ID = "ozzdGQgm96oT91tPoNEemL5elnv_yF-hr-jpwPVkj7M"  # no secret, but a developer's: for 16 people
HEADERS = {"trakt-api-version": "2", "trakt-api-key": CLIENT_ID}
SIGNIN = DeviceSignIn(
    CLIENT_ID,
    start="https://auth.trakt.tv/oauth/device/code",
    token="https://auth.trakt.tv/oauth/device/token",
    refresh="https://auth.trakt.tv/oauth/token",
    json=True,
    code_name="code",
    headers=HEADERS,
)
MOST, LEAST = 250, 100  # films on a page: what is asked for, and what it gives when it won't go that far
PAGES = 200  # more than anyone has, so that a list without an end stops somewhere
PAUSE = 1  # second between changes, which is all it allows
MEDIA = {"DVD": "dvd", "Blu-ray": "bluray", "4K Ultra HD": "bluray", "Digital": "digital"}
ICON = (  # from Simple Icons, CC0
    "m15.082 15.107-.73-.73 9.578-9.583a4.499 4.499 0 0 0-.115-.575L13.662 14.382l1.08 1.08-.73.73-1.81-1.81L23.422"
    " 3.144c-.075-.15-.155-.3-.25-.44L11.508 14.377l2.154 2.155-.73.73-7.193-7.199.73-.73 4.309 4.31L22.546 1.86A5."
    "618 5.618 0 0 0 18.362 0H5.635A5.637 5.637 0 0 0 0 5.634V18.37A5.632 5.632 0 0 0 5.635 24h12.732C21.477 24 24 "
    "21.48 24 18.37V6.19l-8.913 8.918zm-4.314-2.155L6.814 8.988l.73-.73 3.954 3.96zm1.075-1.084-3.954-3.96.73-.73 3"
    ".959 3.96zm9.853 5.688a4.141 4.141 0 0 1-4.14 4.14H6.438a4.144 4.144 0 0 1-4.139-4.14V6.438A4.141 4.141 0 0 1 "
    "6.44 2.3h10.387v1.04H6.438c-1.71 0-3.099 1.39-3.099 3.1V17.55c0 1.71 1.39 3.105 3.1 3.105h11.117c1.71 0 3.1-1."
    "395 3.1-3.105v-1.754h1.04v1.754z"
)


class Trakt(Plugin):
    key, name, kinds = "trakt", "Trakt", ("screen",)
    about = gettext_lazy(
        "Marks the films you have as watched, and keeps your collection there up to date. Films only, not series."
    )
    signin = SIGNIN
    icon = ICON
    sends, every_read = "owned", False

    def check(self, account):
        return self._ask(account, "users/settings")["user"]["username"]

    def pull(self, account):
        found = {}
        for where in ("collection", "watched", "ratings"):
            for row in self._list(account, f"sync/{where}/movies"):
                film = row["movie"]
                number = str(film["ids"]["trakt"])
                record = found.setdefault(number, record_of(film["title"], film["year"], film["ids"], number))
                if where == "collection":
                    record.owned = True
                elif where == "watched":
                    record.status, record.read_count = Status.READ, row.get("plays") or 1
                    seen = day(row.get("last_watched_at") or "")
                    record.reads = [Read(finished=seen)] if seen else []
                else:
                    record.rating = rating(str(row["rating"]), out_of=10)
        yield from found.values()

    def push(self, account, record):
        """Puts a film in the collection over there. Nothing else is changed, and never what was watched."""
        ids = {"tmdb": int(record.ids["tmdb"])} if record.ids.get("tmdb") else {}
        ids |= {"imdb": record.ids["imdb"]} if record.ids.get("imdb") else {}
        if not ids:
            return ""
        film = {"ids": ids}
        if record.acquired_on:
            film["collected_at"] = f"{record.acquired_on.isoformat()}T12:00:00.000Z"
        if media := MEDIA.get(record.data.get("format")):
            film["media_type"] = media
            film |= {"resolution": "uhd_4k"} if record.data["format"] == "4K Ultra HD" else {}
        time.sleep(PAUSE)
        done = self._ask(account, "sync/collection", json={"movies": [film]})
        missing = (done.get("not_found") or {}).get("movies")
        # It doesn't say its own number for the film. The next pull does.
        return "" if missing else (record.source_id or next(iter(record.ids.values())))

    def _list(self, account, what: str):
        """Every row of a list. Since July 2026 it comes in pages, and without asking only the first 100 do."""
        met = set()
        for page in range(1, PAGES + 1):
            rows = self._ask(account, what, params={"page": page, "limit": MOST})
            new = [row for row in rows if row["movie"]["ids"]["trakt"] not in met]
            yield from new
            met.update(row["movie"]["ids"]["trakt"] for row in new)
            if len(rows) < LEAST or not new:  # a list that isn't in pages says the same again
                return

    def _ask(self, account, what: str, json=None, params=None):
        headers = {"Authorization": f"Bearer {account.secret}", **HEADERS}
        answer = ask(self.name, f"{ADDRESS}/{what}", json=json, headers=headers, params=params, statuses=(200, 201))
        if not isinstance(answer, dict | list):
            raise ServiceError(_("Trakt sent something that can't be read."))
        return answer


def record_of(title: str, year: int | None, ids: dict, number: str) -> Record:
    known = {name: str(ids[name]) for name in ("tmdb", "imdb") if ids.get(name)}
    return Record(title=title, year=year, ids=known, source_id=number, owned=False)
