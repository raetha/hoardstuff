import json
from collections import defaultdict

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

ADDRESS = "https://api.simkl.com"
# HoardStuff at Simkl, as a device app. Those have no secret, and this isn't one.
CLIENT_ID = "93a24b0567b08dbdddba1961a151c6643b368bd19b803f6679fd75135c144a15"
SIGNIN = DeviceSignIn(
    CLIENT_ID,
    start="https://api.simkl.com/oauth2/device",
    token="https://api.simkl.com/oauth2/token",
    scope="media:read",
)
APP = {"client_id": CLIENT_ID, "app-name": "hoardstuff", "app-version": "1"}
# What to add when asking for a list. "original" has only the episodes that someone really marked.
MORE = {
    "movies": {},
    "shows": {"extended": "full", "episode_watched_at": "yes", "include_all_episodes": "original"},
}
ICON = (  # from Simple Icons, CC0
    "M3.84 0A3.832 3.832 0 0 0 0 3.84v16.32A3.832 3.832 0 0 0 3.84 24h16.32A3.832 3.832 0 0 0 24 20.16V3.84A3.832 3"
    ".832 0 0 0 20.16 0zm8.567 4.11c2.074 0 3.538.061 4.393.186 1.127.168 1.94.46 2.438.877.672.578 1.009 1.613 1.0"
    "09 3.104 0 .161-.004.417-.01.768h-4.234c-.014-.358-.039-.607-.074-.746-.098-.41-.42-.64-.966-.692-.484-.043-1."
    "66-.066-3.53-.066-1.85 0-2.946.056-3.289.165-.385.133-.578.474-.578 1.024 0 .528.203.851.61.969.343.095 1.887."
    "187 4.633.275 2.487.073 4.073.165 4.76.275.693.11 1.244.275 1.654.495.41.22.737.532.983.936.37.595.557 1.552.5"
    "57 2.873 0 1.475-.182 2.557-.546 3.247-.364.683-.96 1.149-1.785 1.398-.812.25-3.05.374-6.71.374-2.226 0-3.832-"
    ".062-4.82-.187-1.204-.147-2.068-.434-2.593-.86-.567-.456-.903-1.1-1.008-1.93a10.522 10.522 0 0 1-.085-1.434v-."
    "789H7.44c-.007.74.136 1.216.43 1.428.154.102.33.167.525.203.196.037.54.063 1.03.077a166.2 166.2 0 0 0 2.405.02"
    "2c1.862-.007 2.94-.018 3.234-.033.553-.044.917-.12 1.092-.23.245-.161.368-.52.368-1.077 0-.38-.078-.648-.231-."
    "802-.211-.212-.712-.325-1.503-.34-.547 0-1.688-.044-3.425-.132-1.794-.088-2.956-.14-3.488-.154-1.387-.044-2.36"
    "4-.212-2.932-.505-.728-.373-1.205-1.01-1.429-1.91-.126-.498-.189-1.15-.189-1.956 0-1.698.309-2.895.925-3.59.46"
    "2-.527 1.163-.875 2.102-1.044.848-.146 2.865-.22 6.053-.22z"
)


class Simkl(Plugin):
    """Its lists say what someone watched or wants to, never what they own, so nothing is sent there."""

    key, name, kinds = "simkl", "Simkl", ("screen",)
    about = gettext_lazy("Marks the films and series you have as watched. Nothing is changed at Simkl.")
    signin = SIGNIN
    reads = gettext_lazy("What you watched and when, and your ratings. Only what you have here counts.")
    icon = ICON
    knows_owned, every_read = False, False

    def check(self, account):
        found = self._ask(account, "users/settings")
        return (found.get("user") or {}).get("name") or ""

    def pull(self, account):
        """It asks apps to look at what changed since the last time, instead of fetching every list again and again.
        So the films and series are remembered."""
        state, now = account.state, self._ask(account, "sync/activities")
        before, known = state.get("activities") or {}, {}
        for what, area in (("movies", "movies"), ("shows", "tv_shows")):
            known[what] = state.get(what)
            if known[what] is None or now.get("all") != before.get("all"):
                old, new = before.get(area) or {}, now.get(area) or {}
                # Changes since a date leave out what was taken away or only rated.
                whole = known[what] is None or not before
                whole = whole or any(old.get(name) != new.get(name) for name in ("removed_from_list", "rated_at"))
                rows = [] if whole else self._rows(account, what, date_from=before["all"])
                if whole or not all(map(self._complete, rows)):
                    known[what], rows = {}, self._rows(account, what)
                known[what] = {**known[what], **dict(self._kept(row, what) for row in rows)}
        state.pop("films", None)  # what this was called before it had series too
        state |= {**known, "activities": now}
        for number, film in known["movies"].items():
            seen = day(film["seen"] or "") if film["status"] == "completed" else None
            yield Record(
                title=film["title"],
                year=film["year"],
                ids=film["ids"],
                source_id=number,
                status=Status.READ if film["status"] == "completed" else None,
                reads=[Read(finished=seen)] if seen else [],
                rating=rating(str(film["rating"] or 0), out_of=10),
            )
        for number, show in known["shows"].items():
            watched = show["status"] == "completed" or show["seasons"]
            yield Record(
                title=show["title"],
                year=show["year"],
                ids=show["ids"],
                source_id=f"tv/{number}",
                show=True,
                status=Status.STOPPED if show["status"] == "dropped" else None,
                rating=rating(str(show["rating"] or 0), out_of=10),
                version=json.dumps([show["status"] == "completed", show["seasons"]]) if watched else "",
            )

    def _rows(self, account, what: str, **more) -> list[dict]:
        return self._ask(account, f"sync/all-items/{what}/all", **more, **MORE[what]).get(what) or []

    @staticmethod
    def _complete(row: dict) -> bool:
        """Whether a series that changed came with everything that was watched of it. Simkl doesn't promise that."""
        came = sum(len(season.get("episodes") or []) for season in row.get("seasons") or [])
        return row.get("status") == "completed" or came >= (row.get("watched_episodes_count") or 0) or "movie" in row

    @staticmethod
    def _kept(row: dict, what: str) -> tuple[str, dict]:
        """What to remember of a film or series, by its number."""
        thing = row["movie" if what == "movies" else "show"]
        kept = {
            "title": thing["title"], "year": thing.get("year"), "status": row.get("status"),
            "rating": row.get("user_rating"),
            "ids": {name: str(thing["ids"][name]) for name in ("tmdb", "imdb") if thing["ids"].get(name)},
        }  # fmt: skip
        if what == "movies":
            return str(thing["ids"]["simkl"]), kept | {"seen": row.get("last_watched_at")}
        # How many episodes of each season were watched, and the day of the last.
        seasons = {}
        for season in row.get("seasons") or []:
            if seen := [episode.get("watched_at") or "" for episode in season.get("episodes") or []]:
                seasons[str(season["number"])] = [len(seen), max(seen)[:10]]
        return str(thing["ids"]["simkl"]), kept | {"seasons": seasons}

    def watched(self, account, show):
        done, seasons = json.loads(show.version)
        if not done and not seasons:
            return {}
        # Its lists don't say how many episodes a season has.
        episodes = ask(self.name, f"{ADDRESS}/tv/episodes/{show.source_id.removeprefix('tv/')}", params=APP) or []
        found = defaultdict(Season)
        for episode in episodes:
            if episode.get("type") == "episode" and episode.get("aired") and episode.get("season"):
                found[episode["season"]].episodes += 1
        for number, (seen, last) in seasons.items():
            found[int(number)].seen, found[int(number)].last = seen, day(last)
        for season in found.values() if done else ():
            season.seen = max(season.seen, season.episodes)  # it only has the ones that were marked one by one
        return dict(found)

    def _ask(self, account, what: str, **params):
        headers = {"Authorization": f"Bearer {account.secret}"}
        answer = ask(self.name, f"{ADDRESS}/{what}", headers=headers, params={**APP, **params})
        # An empty list is null over there.
        if answer is not None and not isinstance(answer, dict):
            raise ServiceError(_("Simkl sent something that can't be read."))
        return answer or {}
