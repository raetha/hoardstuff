import re
import time
from datetime import date

from hoardstuff.plugins import (
    DeviceSignIn,
    Plugin,
    Read,
    Record,
    Season,
    ServiceError,
    Status,
    ask,
    day,
    gettext_lazy,
    rating,
)
from hoardstuff.plugins import gettext as _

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
    filled_in="/{code}",
)
MOST = 250  # things on a page
PAGES = 200  # more than anyone has, so that a list without an end stops somewhere
PAUSE = 1  # second between changes, which is all it allows
MEDIA = {"DVD": "dvd", "Blu-ray": "bluray", "4K Ultra HD": "bluray", "Digital": "digital"}
# Trakt wants a resolution for every disc. A DVD has 480 or 576 lines, depending on where it is from.
RESOLUTIONS = {"Blu-ray": "hd_1080p", "4K Ultra HD": "uhd_4k"}
NTSC, PAL = "sd_480i", "sd_576i"
# How barcodes start: the countries where each was the standard, without those that had both.
STARTS = {
    NTSC: ((0, 19), (30, 39), (60, 139), (450, 459), (471, 471), (490, 499), (880, 880)),
    PAL: (
        (300, 379), (400, 440), (460, 469), (500, 509), (520, 521), (539, 549), (560, 560), (569, 579), (590, 590),
        (599, 601), (640, 649), (700, 709), (729, 739), (760, 769), (800, 849), (858, 859), (870, 879), (900, 919),
        (930, 949),
    ),
}  # fmt: skip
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
    about = gettext_lazy("Marks the films and series you have as watched, and keeps your collection there up to date.")
    signin = SIGNIN
    reads = gettext_lazy(
        "Your collection, what you watched and when, and your ratings. Only what you have here counts."
    )
    changes = gettext_lazy("Adds the films and seasons you have here to your collection. Never what you watched.")
    icon = ICON
    sends, every_read = "owned", False

    def check(self, account):
        return self._ask(account, "users/settings")["user"]["username"]

    def pull(self, account):
        yield from self._films(account)
        yield from self._shows(account)

    def _films(self, account):
        found = {}
        for where in ("collection", "watched", "ratings"):
            for row in self._list(account, f"sync/{where}/movies", "movie"):
                film = row["movie"]
                number = str(film["ids"]["trakt"])
                record = found.setdefault(number, record_of(film, number))
                if where == "collection":
                    record.owned = True
                elif where == "watched":
                    record.status, record.read_count = Status.READ, row.get("plays") or 1
                    seen = day(row.get("last_watched_at") or "")
                    record.reads = [Read(finished=seen)] if seen else []
                else:
                    record.rating = rating(str(row["rating"]), out_of=10)
        return found.values()

    def _shows(self, account):
        found = {}

        def record(row) -> Record:
            number = f"tv/{row['show']['ids']['trakt']}"  # films have numbers of their own
            return found.setdefault(number, record_of(row["show"], number, show=True))

        for row in self._list(account, "sync/collection/shows", "show"):
            having = {season["number"] for season in row.get("seasons") or [] if season.get("episodes")}
            record(row).data["seasons"] = [str(number) for number in sorted(having)]
            record(row).owned = bool(having)
        for row in self._list(account, "sync/watched/shows", "show"):
            told = (row.get(name) for name in ("plays", "last_watched_at", "last_updated_at", "reset_at"))
            record(row).version = " ".join(str(value) for value in told if value) or "watched"
        for row in self._list(account, "sync/ratings/shows", "show"):
            record(row).rating = rating(str(row["rating"]), out_of=10)
        for row in self._list(account, "sync/ratings/seasons", "season"):
            if stars := rating(str(row["rating"]), out_of=10):
                record(row).season_ratings[row["season"]["number"]] = stars
        return found.values()

    def watched(self, account, show):
        """Its list of what was watched doesn't say how many episodes a season has. This does, for one series."""
        answer = self._ask(account, f"shows/{show.source_id.removeprefix('tv/')}/progress/watched")
        return {
            season["number"]: Season(
                season.get("aired") or 0,
                season.get("completed") or 0,
                last_of(episode.get("last_watched_at") for episode in season.get("episodes") or []),
            )
            for season in answer.get("seasons") or []
        }

    def push(self, account, record):
        """Puts a film or seasons in the collection over there. Nothing else is changed, and never what was watched."""
        ids = {"tmdb": int(record.ids["tmdb"])} if record.ids.get("tmdb") else {}
        ids |= {"imdb": record.ids["imdb"]} if record.ids.get("imdb") else {}
        numbers = [int(number) for number in record.data.get("seasons") or []] if record.show else []
        if not ids or record.show and not numbers:
            return ""
        copy = {"collected_at": f"{record.acquired_on.isoformat()}T12:00:00.000Z"} if record.acquired_on else {}
        media, lines = MEDIA.get(record.data.get("format")), resolution(record)
        copy |= {"media_type": media} if media else {}
        copy |= {"resolution": lines} if lines else {}
        if record.show:
            what, thing = "shows", {"ids": ids, "seasons": [{"number": number, **copy} for number in numbers]}
        else:
            what, thing = "movies", {"ids": ids, **copy}
        time.sleep(PAUSE)
        done = self._ask(account, "sync/collection", json={what: [thing]})
        missing = (done.get("not_found") or {}).get(what)
        counts = [done[name] for name in ("added", "updated", "existing") if isinstance(done.get(name), dict)]
        if counts and not any(value for count in counts for value in count.values()):
            return ""  # it knows the thing, and still did nothing with it
        # It doesn't say its own number for the thing. The next pull does.
        return "" if missing else (record.source_id or next(iter(record.ids.values())))

    def copy_of(self, record):
        return f"{MEDIA.get(record.data.get('format'), '')} {resolution(record)}".strip()

    def room(self, record):
        return "digital" if record.data.get("format") == "Digital" else "disc"

    def _list(self, account, what: str, kind: str):
        """Every row of a list. Since July 2026 it comes in pages, and without asking only the first 100 do. How long
        a page is differs, so only an empty one is the end."""
        met = set()
        for page in range(1, PAGES + 1):
            rows = self._ask(account, what, params={"page": page, "limit": MOST})
            new = [row for row in rows if self._number(row, kind) not in met]
            yield from new
            met.update(self._number(row, kind) for row in new)
            if not new:  # a list that isn't in pages says the same again
                return

    @staticmethod
    def _number(row: dict, kind: str) -> tuple:
        whole = row["show" if kind == "season" else kind]
        return whole["ids"]["trakt"], row["season"]["number"] if kind == "season" else None

    def _ask(self, account, what: str, json=None, params=None):
        headers = {"Authorization": f"Bearer {account.secret}", **HEADERS}
        answer = ask(self.name, f"{ADDRESS}/{what}", json=json, headers=headers, params=params, statuses=(200, 201))
        if not isinstance(answer, dict | list):
            raise ServiceError(_("Trakt sent something that can't be read."))
        return answer


def record_of(thing: dict, number: str, show: bool = False) -> Record:
    known = {name: str(thing["ids"][name]) for name in ("tmdb", "imdb") if thing["ids"].get(name)}
    return Record(title=thing["title"], year=thing["year"], ids=known, source_id=number, owned=False, show=show)


def resolution(record: Record) -> str:
    """How many lines a disc has, or nothing for a DVD that doesn't show where it is from."""
    form = record.data.get("format")
    if form != "DVD":
        return RESOLUTIONS.get(form, "")
    if re.findall(r"\d", str(record.data.get("region") or "")) == ["1"]:
        return NTSC  # the only region where every country had the same
    code = record.identifier
    if not code.isdecimal() or len(code) not in (12, 13):
        return ""
    start = int(code.zfill(13)[:3])
    return next((lines for lines, parts in STARTS.items() if any(low <= start <= high for low, high in parts)), "")


def last_of(moments) -> date | None:
    return max((found for moment in moments if (found := day(moment or ""))), default=None)
