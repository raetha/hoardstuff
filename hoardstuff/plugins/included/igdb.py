import re
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import quote, urlencode

from django.core.cache import cache
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Member,
    Plugin,
    SourceError,
    WholeSeries,
    Words,
    ask_once,
    fetch,
    joined,
    on_platform,
    on_platforms,
    plain_name,
    platform_name,
    read_json,
    several,
    terms,
)

ICON = (  # from Simple Icons, CC0
    "M24 6.228c-8 .002-16 0-24 0v11.543a88.875 88.875 0 0 1 2.271-.333 74.051 74.051 0 0 1 17.038-.28c1.57.153 3."
    "134.363 4.69.614V6.228zm-.706.707v10.013a74.747 74.747 0 0 0-22.588 0V6.934h22.588ZM7.729 8.84a2.624 2.624 0"
    " 0 0-1.857.72 2.55 2.55 0 0 0-.73 1.33c-.098.5-.063 1.03.112 1.51.177.488.515.917.954 1.196.547.354 1.224.47"
    "2 1.865.401a3.242 3.242 0 0 0 1.786-.777c-.003-.724.002-1.449-.002-2.173-.725.004-1.45-.002-2.174.003.003.31"
    "7 0 .634.001.951h1.105c.002.236 0 .473.002.71-.268.196-.603.286-.932.298-.32.02-.65-.05-.922-.225a1.464 1.46"
    "4 0 0 1-.59-.744c-.18-.499-.134-1.085.163-1.53.23-.355.619-.61 1.043-.647a1.8 1.8 0 0 1 1.012.206c.152.082.2"
    "86.192.424.295.228-.281.461-.559.692-.838a3.033 3.033 0 0 0-.595-.403c-.418-.212-.892-.285-1.357-.283Zm11.66"
    ".086c-.093 0-.187.002-.28 0-.68.002-1.359-.004-2.038.003.003 1.666 0 3.332.002 4.998h2.497c.239-.002.478-.03"
    "4.709-.097.276-.076.546-.208.742-.422.194-.208.297-.492.304-.776.016-.278-.032-.572-.195-.804-.175-.252-.453"
    "-.408-.734-.514.211-.122.407-.285.521-.505.134-.246.149-.535.117-.807a1.156 1.156 0 0 0-.436-.73c-.264-.207-"
    ".599-.304-.93-.334a2.757 2.757 0 0 0-.279-.012Zm-16.715 0v5.002h1.102V8.927c-.368-.002-.735 0-1.102 0zm8.524"
    " 0v5.002h2.016a2.87 2.87 0 0 0 1.07-.211 2.445 2.445 0 0 0 1.174-.993c.34-.555.429-1.244.292-1.876a2.367 2.3"
    "67 0 0 0-.828-1.338c-.478-.387-1.096-.577-1.707-.584h-2.017zm6.949.967c.392.002.784-.001 1.176.002.183.011.3"
    "8.054.51.19.11.112.136.28.112.43a.436.436 0 0 1-.22.316 1.082 1.082 0 0 1-.483.116c-.365.002-.73-.001-1.094."
    "001-.002-.351 0-.703-.001-1.054zm-5.031.026c.28 0 .567.053.815.19.274.149.491.396.607.685.113.272.138.574.10"
    "7.865a1.456 1.456 0 0 1-.335.786 1.425 1.425 0 0 1-.865.466c-.168.031-.34.022-.51.023h-.632V9.92h.813zm5.03 "
    "1.948h1.36c.174.006.354.035.505.127.11.066.191.18.212.308.025.15.004.32-.099.44-.102.12-.258.176-.409.2-.172"
    ".032-.348.02-.522.022-.35-.001-.698.002-1.047-.001v-1.096z"
)


class Igdb(Plugin):
    """Video games. Belongs to Twitch, where whoever wants to use it registers an application."""

    key, name, kinds = "igdb", "IGDB", ("videogames",)
    about = gettext_lazy("Video games, with box art and platforms.")
    rank = 10
    icon = ICON
    lookup_key = LookupKey(
        gettext_lazy("Box art, platforms and more for video games. Free with a Twitch account."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#igdb", has_id=True,
    )  # fmt: skip
    FIELDS = (
        "name,summary,url,first_release_date,cover.image_id,game_type.type,parent_game.name,platforms.name,release_dates.y,"
        "release_dates.platform.name,genres.name,game_modes.name,collections.name,franchises.name,"
        "involved_companies.developer,involved_companies.publisher,involved_companies.company.name,"
        "age_ratings.organization.name,age_ratings.rating_category.rating,multiplayer_modes.offlinemax,"
        "multiplayer_modes.offlinecoopmax,multiplayer_modes.onlinemax,multiplayer_modes.onlinecoopmax"
    )

    BY_FANS = ("Mod", "Fork")

    @classmethod
    def _token(cls, client: str, secret: str, new: bool = False) -> str:
        """The pass that the client id and secret are traded for. It lasts about two months."""
        kept = "igdb-token:" + sha256(f"{client}|{secret}".encode()).hexdigest()
        if not new and (token := cache.get(kept)):
            return token
        asked = urlencode({"client_id": client, "client_secret": secret, "grant_type": "client_credentials"})
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        try:
            answer = read_json(
                "Twitch", ask_once("Twitch", "https://id.twitch.tv/oauth2/token", asked.encode(), headers)
            )
        except SourceError as exc:
            if exc.status in (400, 401, 403):
                raise SourceError(
                    _("Twitch refused the client ID or secret for IGDB. Check both."), exc.status
                ) from exc
            raise
        if not (token := answer.get("access_token")):
            raise SourceError(_("Twitch sent something that can't be read."))
        cache.set(kept, token, max(60, int(answer.get("expires_in") or 0) - 3600))
        return token

    @classmethod
    def _ask(cls, query: str) -> list[Candidate]:
        found = [cls._game(game) for game in cls._games(cls.FIELDS, query) if game.get("name")]
        # What fans made of a game often has the name that was typed, and few have it on a shelf.
        return sorted(found, key=lambda game: game.data["release"] in cls.BY_FANS)

    @classmethod
    def _games(cls, fields: str, query: str) -> list[dict]:
        client, secret = cls.lookup_login()

        def answer(token: str) -> bytes:
            headers = {"Client-ID": client, "Authorization": f"Bearer {token}", "Accept": "application/json"}
            body = f"fields {fields}; {query}".encode()
            return fetch(cls.name, "https://api.igdb.com/v4/games", headers=headers, pace=1, body=body)

        try:
            found = answer(cls._token(client, secret))
        except SourceError as exc:
            if exc.status != 401:
                raise
            # A token can end early, for one when a new secret is made.
            found = answer(cls._token(client, secret, new=True))
        return read_json(cls.name, found, list)

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        title = " ".join(terms(words.title or words.text))
        having = [
            f'involved_companies.company.name ~ *"{" ".join(terms(name))}"*'
            for name in (words.maker, words.publisher) if terms(name)
        ]  # fmt: skip
        if words.year:
            start, end = (int(datetime(year, 1, 1, tzinfo=UTC).timestamp()) for year in (words.year, words.year + 1))
            having.append(f"first_release_date >= {start} & first_release_date < {end}")
        if not title and not having:
            return []
        found = cls._ask(cls._query(title, having, page))
        if not found and title and not words.title:
            # What was typed may be who made it.
            found = cls._ask(cls._query("", [f'involved_companies.company.name ~ *"{title}"*', *having], page))
        return found

    @staticmethod
    def _query(title: str, having: list[str], page: int) -> str:
        parts = [f'search "{title}"' if title else "sort total_rating_count desc"]
        if having:
            parts.append("where " + " & ".join(having if title else [*having, "total_rating_count != null"]))
        return "; ".join([*parts, f"limit {PAGE}", f"offset {(page - 1) * PAGE}"]) + ";"

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(_("%(name)s needs a client ID and secret.") % {"name": cls.name})
        number, _mark, platform = source_id.partition("@")
        return on_platform(next(iter(cls._ask(f"where id = {int(number)};")), None), platform)

    @classmethod
    def _game(cls, game: dict) -> Candidate:
        def names(key: str) -> list[str]:
            return [entry.get("name", "") for entry in game.get(key) or []]

        def companies(role: str, limit: int) -> str:
            made = [c for c in game.get("involved_companies") or [] if c.get(role)]
            return joined(((c.get("company") or {}).get("name") for c in made), limit)

        released, picture = game.get("first_release_date"), (game.get("cover") or {}).get("image_id")
        release = (game.get("game_type") or {}).get("type", "")
        ages = {}
        for age in game.get("age_ratings") or []:
            board, rating = (
                (age.get("organization") or {}).get("name"),
                (age.get("rating_category") or {}).get("rating"),
            )
            if board in ("ESRB", "PEGI") and rating:
                ages[board] = f"{board} {rating}"
        players = [count for mode in game.get("multiplayer_modes") or [] for key, count in mode.items() if key != "id"]
        images = "https://images.igdb.com/igdb/image/upload"
        found = Candidate(
            title=game["name"],
            maker=companies("developer", 3),
            year=datetime.fromtimestamp(released, UTC).year if released else None,
            series=next(iter(names("collections") or names("franchises")), ""),
            data={
                "release": "" if release == "Main Game" else release,  # only shown among the results
                "publisher": companies("publisher", 2),
                "genre": several(names("genres")),
                "modes": several(names("game_modes")),
                "max_players": max(players, default=0) or None,
                "age_rating": ", ".join(ages[board] for board in sorted(ages)),
                "summary": game.get("summary", ""),
            },
            cover_url=f"{images}/t_cover_big_2x/{quote(picture)}.jpg" if picture else "",
            cover_full=f"{images}/t_1080p/{quote(picture)}.jpg" if picture else "",
            source=cls.key,
            source_id=str(game["id"]),
            source_url=game.get("url", ""),
            extends=cls._extends(game),
        )
        years = {ours: None for name in names("platforms") if (ours := platform_name(name))}
        for release in game.get("release_dates") or []:
            ours, year = platform_name((release.get("platform") or {}).get("name", "")), release.get("y")
            if ours and year:
                years[ours] = min(year, years.get(ours) or year)
        return on_platforms(found, years)

    # Main games, and those that stand on their own beside them: not add-ons, bundles, ports or mods.
    WHOLE_GAMES = ("Main Game", "Standalone Expansion", "Remake", "Remaster", "Expanded Game")

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        numbers = [thing.source_id.partition("@")[0] for thing in things if thing.source == cls.key]
        titles = [thing.title.replace("\\", "").replace('"', "") for thing in things]
        asked = f"where id = ({','.join(str(int(n)) for n in numbers)});" if numbers else ""
        asked = asked or f"where name = ({','.join(f'"{title}"' for title in titles)}); limit 50;"
        series = cls._series_of(name, cls._games("name,collections.name,franchises.name", asked))
        if not series:
            return None
        group, number, called = series
        fields = "name,url,first_release_date,cover.image_id,game_type.type"
        games = cls._games(fields, f"where {group} = ({number}) & version_parent = null; limit 500;")
        members = [cls._member(g) for g in games if g.get("name") and cls._type(g) in cls.WHOLE_GAMES]
        return WholeSeries(called, members, source_id=f"{group}/{number}")

    @staticmethod
    def _series_of(name: str, games: list[dict]) -> tuple[str, int, str] | None:
        """The series or franchise of this name that one of the games is in."""
        for group in ("collections", "franchises"):
            for game in games:
                for entry in game.get(group) or []:
                    if plain_name(entry.get("name") or "") == plain_name(name):
                        return group, int(entry["id"]), entry["name"]
        return None

    # What is of no use without the game it was made for. An expansion that stands alone is a game of its own.
    ADDED = r"\b(dlc|expansion|episode|season|pack|add-?on)\b"

    @classmethod
    def _is_added(cls, game: dict) -> bool:
        kind = cls._type(game)
        return kind not in cls.WHOLE_GAMES and bool(re.search(cls.ADDED, kind, re.IGNORECASE))

    @classmethod
    def _extends(cls, game: dict) -> list[dict]:
        parent = game.get("parent_game") or {}
        if not cls._is_added(game) or not isinstance(parent, dict) or not parent.get("name"):
            return []
        return [{"title": parent["name"], "source_id": str(parent["id"])}]

    @classmethod
    def additions(cls, thing: Candidate, kind: str) -> WholeSeries | None:
        number = thing.source_id.partition("@")[0]
        if thing.source != cls.key:
            number = cls._number_of(thing)
        if not number.isdecimal():
            return None
        fields = "name,url,first_release_date,cover.image_id,game_type.type"
        games = cls._games(fields, f"where parent_game = {int(number)} & version_parent = null; limit 500;")
        return WholeSeries(thing.title, [cls._member(g) for g in games if g.get("name") and cls._is_added(g)])

    @classmethod
    def _number_of(cls, thing: Candidate) -> str:
        """The game of this name and year here, for one that came from another source."""
        title = thing.title.replace("\\", "").replace('"', "")
        found = cls._games("name,first_release_date,game_type.type", f'where name = "{title}"; limit 20;')
        same = [
            game for game in found if not cls._is_added(game) and thing.year
            and abs(datetime.fromtimestamp(game.get("first_release_date") or 0, UTC).year - thing.year) <= 1
        ]  # fmt: skip
        return str(same[0]["id"]) if len(same) == 1 else ""

    @staticmethod
    def _type(game: dict) -> str:
        return (game.get("game_type") or {}).get("type", "")

    @classmethod
    def _member(cls, game: dict) -> Member:
        released, found = game.get("first_release_date"), cls._game(game)
        day = datetime.fromtimestamp(released, UTC).date().isoformat() if released else ""
        return Member(
            found.title, found.source_id, date=day, announced=not released, cover_url=found.cover_url,
            source_url=found.source_url,
        )  # fmt: skip
