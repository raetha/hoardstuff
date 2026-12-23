from hoardstuff.plugins import DeviceSignIn, Plugin, Read, Record, ServiceError, Status, ask, day, rating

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


class Simkl(Plugin):
    """Its lists say what someone watched or wants to, never what they own, so nothing is sent there."""

    key, name, kinds = "simkl", "Simkl", ("screen",)
    about = "Marks the films you have as watched. Nothing is changed at Simkl. Films only, not series."
    signin = SIGNIN
    knows_owned, every_read = False, False

    def check(self, account):
        found = self._ask(account, "users/settings", post=True)
        return (found.get("user") or {}).get("name") or ""

    def pull(self, account):
        """It asks apps to look at what changed since the last time, instead of fetching every list again and again.
        So the films are remembered."""
        state = account.state
        now = self._ask(account, "sync/activities")
        before = state.get("activities") or {}
        films = state.get("films", {})
        if now.get("all") != before.get("all") or not before:
            old, new = before.get("movies") or {}, now.get("movies") or {}
            # Changes since a date leave out what was taken away or only rated.
            whole = not before or any(old.get(what) != new.get(what) for what in ("removed_from_list", "rated_at"))
            films = {} if whole else dict(films)
            more = {} if whole else {"date_from": before["all"]}
            for row in self._ask(account, "sync/all-items/movies/all", **more).get("movies") or []:
                film = row["movie"]
                films[str(film["ids"]["simkl"])] = {
                    "title": film["title"], "year": film.get("year"), "status": row.get("status"),
                    "seen": row.get("last_watched_at"), "rating": row.get("user_rating"),
                    "ids": {name: str(film["ids"][name]) for name in ("tmdb", "imdb") if film["ids"].get(name)},
                }  # fmt: skip
            state["films"], state["activities"] = films, now
        for number, film in films.items():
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

    def _ask(self, account, what: str, post: bool = False, **params):
        headers = {"Authorization": f"Bearer {account.secret}"}
        answer = ask(
            self.name, f"{ADDRESS}/{what}", json={} if post else None, headers=headers, params={**APP, **params}
        )
        # An empty list is null over there.
        if answer is not None and not isinstance(answer, dict):
            raise ServiceError("Simkl sent something that can't be read.")
        return answer or {}
