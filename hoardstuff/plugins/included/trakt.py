import time

from hoardstuff.plugins import DeviceSignIn, Plugin, Read, Record, ServiceError, Status, ask, day, rating

ADDRESS = "https://api.trakt.tv"
CLIENT_ID = ""  # empty until the app is registered; nobody can link an account until then
SIGNIN = DeviceSignIn(
    CLIENT_ID,
    start="https://auth.trakt.tv/oauth/device/code",
    token="https://auth.trakt.tv/oauth/device/token",
    refresh="https://auth.trakt.tv/oauth/token",
)
PAUSE = 1  # second between changes, which is all it allows
MEDIA = {"DVD": "dvd", "Blu-ray": "bluray", "4K Ultra HD": "bluray", "Digital": "digital"}


class Trakt(Plugin):
    key, name, kinds = "trakt", "Trakt", ("screen",)
    about = "Marks the films you have as watched, and keeps your collection there up to date. Films only, not series."
    signin = SIGNIN if CLIENT_ID else None
    needs_app = not CLIENT_ID
    sends, every_read = "owned", False

    def check(self, account):
        return self._ask(account, "users/settings")["user"]["username"]

    def pull(self, account):
        found = {}
        for where in ("collection", "watched", "ratings"):
            for row in self._ask(account, f"sync/{where}/movies"):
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

    def _ask(self, account, what: str, json=None):
        headers = {
            "Authorization": f"Bearer {account.secret}", "trakt-api-version": "2", "trakt-api-key": CLIENT_ID,
        }  # fmt: skip
        answer = ask(self.name, f"{ADDRESS}/{what}", json=json, headers=headers, statuses=(200, 201))
        if not isinstance(answer, dict | list):
            raise ServiceError("Trakt sent something that can't be read.")
        return answer


def record_of(title: str, year: int | None, ids: dict, number: str) -> Record:
    known = {name: str(ids[name]) for name in ("tmdb", "imdb") if ids.get(name)}
    return Record(title=title, year=year, ids=known, source_id=number, owned=False)
