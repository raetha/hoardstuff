"""What the plugin.json of a plugin can say: what it asks for, what it keeps, and what it does by itself. See
checking.py."""

import re

from .parts import is_number, odd_names, text
from .service_checking import WEBSITE, names

KEY = re.compile(r"[a-z][a-z0-9-]{1,29}", re.ASCII)  # as Bundle.plugin and Bundle.kind have it
NAME = re.compile(r"[a-z][a-z0-9_]{0,39}", re.ASCII)
# A search goes by the name of a kind that holds things, so it can't be one that a search has already.
TAKEN = (
    "again", "asked", "box", "condition", "decade", "far", "from", "got", "has", "in", "it", "lent", "list", "maker",
    "numbered", "page", "place", "players", "q", "seasons", "seen", "series", "signed", "sort", "stars", "store", "to",
    "type", "whose", "year",
)  # fmt: skip

# What a plugin can ask for. hoardstuff/plugins/asking.py says each in words, for whoever installs it.
CAN_ASK = {
    "things": ("read", "change"),  # what is in the collections whose type names it
    "places": (True,),  # where things are, as far as whoever looks may know
    "loans": (True,),  # who has what was lent
    "people": (True,),  # the names of who shares a collection
    "pictures": (True,),  # to look at the pictures of things
    "everywhere": (True,),  # to be for every type, also for those whose package doesn't name it
    "camera": (True,),  # to run scripts on the pages with a camera, which see what it sees
}
FILE = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\.(js|bin)", re.ASCII)  # in its folder `files`, for browsers
ADDRESS = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+/[A-Za-z0-9/._~-]+", re.ASCII)
SHOWS = ("things", "home")  # where it can add a part: to the page of each thing, and to the home page
READS = ("title", "maker", "year", "series", "details")  # what its jobs can see of everyone's things
JOB = re.compile(r"[a-z][a-z0-9_]{0,24}", re.ASCII)  # short, since Job.name has to hold it with the plugin's
MOST_HOURS, MOST_DAYS = 24 * 31, 365
FETCHES = {  # how large each number can be
    "days": 365,  # after which it is fetched anew
    "usual": 1000,  # megabytes, said when the other server doesn't
    "most": 1000,  # megabytes that it may be
    "unpacked": 4000,  # and once it is unpacked
}


def _permissions(given) -> list[str]:
    if not isinstance(given, dict):
        return ["“permissions” has to be between braces."]
    return [
        f"“permissions” has “{name}”, which isn't known."
        if name not in CAN_ASK
        else f"“permissions”: “{name}” is one of {', '.join(str(one).lower() for one in CAN_ASK[name])}."
        for name, value in given.items()
        if type(value) not in (str, bool) or value not in CAN_ASK.get(name, ())
    ]


def _rule(rule) -> bool:
    if not isinstance(rule, dict):
        return False
    if rule.keys() == {"text"}:
        return is_number(rule["text"], 1, 100_000)
    return rule.keys() == {"words", "each"} and is_number(rule["words"], 1, 5000) and is_number(rule["each"], 1, 500)


def _says(given) -> bool:
    return isinstance(given, dict) and all(NAME.fullmatch(name) and _rule(rule) for name, rule in given.items())


def _keeps(given) -> list[str]:
    if not isinstance(given, dict) or len(given) > 10:
        return ["“keeps” has to be between braces, with at most 10 kinds."]
    found = []
    for key, kind in given.items():
        what = f"“keeps”, “{key}”"
        if not KEY.fullmatch(key):
            found.append(f"{what}: a name has 2 to 30 small letters, digits and dashes.")
        elif key in TAKEN:
            found.append(f"{what}: that name is used by HoardStuff itself.")
        if not isinstance(kind, dict):
            found.append(f"{what} has to be between braces.")
            continue
        found += odd_names(kind, ("says", "parts", "owned", "open", "holds", "most"), what)
        says = kind.get("says", {})
        if not _says(says):
            found.append(f"{what}: each of what it “says” has a length, or how many words of which length.")
            continue
        parts = kind.get("parts", [])
        if not isinstance(parts, list) or not all(isinstance(one, str) and KEY.fullmatch(one) for one in parts):
            found.append(f"{what}: “parts” is a list of names in small letters, of 2 or more.")
        shared = kind.get("open", [])
        if not isinstance(shared, list) or not all(isinstance(one, str) and one in {*says} for one in shared):
            found.append(f"{what}: “open” is a list of names from what it “says”.")
        if any(kind.get(name, True) is not True for name in ("owned", "holds")):
            found.append(f"{what}: “owned” and “holds” are true, or left out.")
        if not is_number(kind.get("most", 1), 1, 1000):
            found.append(f"{what}: “most” is a number up to 1000.")
    return found


def _by_itself(spec: dict) -> list[str]:
    """What is wrong with where it shows something, and with what it does when nobody asks."""
    found, shows, jobs = [], spec.get("shows", []), spec.get("jobs", {})
    learns, websites = spec.get("learns", {}), spec.get("websites", ["example.org"])
    if not isinstance(shows, list) or any(one not in SHOWS for one in shows) or len({*shows}) != len(shows):
        found.append(f"“shows” is a list of where it adds a part: {' or '.join(SHOWS)}, each once.")
    if not isinstance(jobs, dict) or len(jobs) > 5 or not all(JOB.fullmatch(name) for name in jobs):
        return [*found, "“jobs” has to be between braces, with at most 5 names of up to 25 small letters and digits."]
    if not all(is_number(hours, 1, MOST_HOURS) for hours in jobs.values()):
        found.append(f"“jobs” says for each after how many hours it starts again, up to {MOST_HOURS}.")
    if not websites or not names(websites, WEBSITE, 10):
        found.append("“websites” is a list of the names of servers its jobs ask, such as api.example.org, each once.")
    if not isinstance(learns, dict) or len(learns) > 5:
        return [*found, "“learns” has to be between braces, with at most 5 kinds."]
    for key, kind in learns.items():
        what = f"“learns”, “{key}”"
        if not KEY.fullmatch(key):
            found.append(f"{what}: a name has 2 to 30 small letters, digits and dashes.")
        if not isinstance(kind, dict) or kind.keys() != {"says", "days"} or not is_number(kind["days"], 1, MOST_DAYS):
            found.append(f"{what} needs what it “says”, and for how many “days” it stays, up to {MOST_DAYS}.")
        elif not _says(kind["says"]):
            found.append(f"{what}: each of what it “says” has a length, or how many words of which length.")
    found += [
        f"It has “{name}”, so it needs “jobs”." for name in ("learns", "reads", "websites") if name in spec and not jobs
    ]
    if "reads" in spec and not names(spec["reads"], re.compile("|".join(READS)), len(READS)):
        found.append(f"“reads” is a list of what its jobs read of things: {', '.join(READS)}, each once.")
    if jobs and ("reads" in spec) != ("things" in spec.get("permissions", {})):
        found.append("It has “jobs” and asks for “things”, so “reads” has to say what those read, and only then.")
    if "things" in shows and "things" not in spec.get("permissions", {}):
        found.append("It “shows” something about things, so it has to ask for “things”.")
    return found


def _scripts(given) -> list[str]:
    if not isinstance(given, dict) or not given.keys() <= {"camera", "photo"}:
        return ["“scripts” can have those for “camera” and for “photo”."]
    lists = [names if isinstance(names, list) and 1 <= len(names) <= 10 else [None] for names in given.values()]
    right = all(isinstance(name, str) and FILE.fullmatch(name) for names in lists for name in names)
    return [] if right else ["“scripts”: each is a list of files in the folder “files”, such as camera.js."]


def _fetches(given) -> list[str]:
    if not isinstance(given, dict) or len(given) > 3:
        return ["“fetches” has to be between braces, with at most 3 files."]
    found = []
    for key, file in given.items():
        what = f"“fetches”, “{key}”"
        if not KEY.fullmatch(key):
            found.append(f"{what}: a name has 2 to 30 small letters, digits and dashes.")
        if not isinstance(file, dict) or file.keys() != {"name", "address", "kept", "memory", *FETCHES}:
            found.append(f"{what} needs: name, address, kept, memory, {', '.join(FETCHES)}, and nothing else.")
            continue
        if wrong := text(file["name"], 60):
            found.append(f"{what}: “name” {wrong}.")
        if not isinstance(file["address"], str) or not ADDRESS.fullmatch(file["address"]):
            found.append(f"{what}: “address” starts with https:// and has only plain letters after that.")
        found += [
            f"{what}: “{name}” is a number up to {most}."
            for name, most in FETCHES.items()
            if not is_number(file[name], 1, most)
        ]
        for name in ("kept", "memory"):
            if type(file[name]) not in (int, float) or not 0 < file[name] <= 100:
                found.append(f"{what}: “{name}” says how many times the download it takes, up to 100.")
    return found


MODELS = ("small", "medium", "large")  # as people choose them in the settings
SHA = re.compile("[0-9a-f]{64}", re.ASCII)


def _half(half, reads: bool) -> bool:
    """Whether this says where a part of a file is, and what is in it."""
    if not isinstance(half, dict) or half.keys() != {"name", "address", "start", "size", "sha256"} | (
        {"resting"} if reads else set()
    ):
        return False
    numbers = (half["size"], half["start"] + 1 if type(half["start"]) is int else 0, half.get("resting", 1))
    return (
        isinstance(half["name"], str) and bool(re.fullmatch(r"[a-z0-9-]{1,40}", half["name"], re.ASCII))
        and _source(half) and all(is_number(one, 1, 10 * 10**9) for one in numbers)
    )  # fmt: skip


def _source(file) -> bool:
    right = all(isinstance(file.get(name), str) for name in ("address", "sha256"))
    return right and bool(ADDRESS.fullmatch(file["address"]) and SHA.fullmatch(file["sha256"]))


def _sees(given) -> list[str]:
    if not isinstance(given, dict) or given.keys() != {"kept", "works", "models", "pieces"}:
        return ["“sees” needs “kept”, “works”, “models” and “pieces”."]
    models, pieces, found = given["models"], given["pieces"], []
    share = given["kept"]
    if type(share) not in (int, float) or not 0 < share <= 10 or not is_number(given["works"], 1, 10_000):
        found.append("“sees”: “kept” is how much of a download stays, and “works” the megabytes of memory it works in.")
    if not isinstance(models, dict) or models.keys() != {*MODELS}:
        return [*found, f"“sees”: “models” has each of {', '.join(MODELS)}."]
    for name, halves in models.items():
        right = isinstance(halves, dict) and halves.keys() == {"looks", "reads"}
        if not right or not _half(halves["looks"], False) or not _half(halves["reads"], True):
            found.append(f"“sees”, “{name}”: “looks” and “reads” each say where a file is, its size and its sha256.")
    if not isinstance(pieces, dict) or pieces.keys() != {"address", "size", "sha256"} or not _source(pieces) or (
        not is_number(pieces["size"], 1, 50 * 10**6)
    ):  # fmt: skip
        found.append("“sees”: “pieces” says where a file is, its size and its sha256.")
    return found


def problems(spec: dict) -> list[str]:
    """What is wrong with what a plugin asks for and keeps. The rest is checked with every package."""
    found = _permissions(spec.get("permissions", {})) + _keeps(spec.get("keeps", {}))
    found += _scripts(spec.get("scripts", {})) + _fetches(spec.get("fetches", {}))
    found = found or _by_itself(spec)
    if not found and "scripts" in spec and "camera" not in spec.get("permissions", {}):
        found.append("It has “scripts”, so it has to ask for “camera”.")
    if "sees" in spec:
        found += _sees(spec["sees"])
    if ("sees" in spec) != ("pictures" in spec.get("permissions", {})):
        found.append("“sees” and the permission “pictures” belong together.")
    if not KEY.fullmatch(str(spec["package"])):
        found.append("“package”, the name of a plugin, has 2 to 30 small letters, digits and dashes.")
    if any(kind.get("holds") for kind in spec.get("keeps", {}).values() if isinstance(kind, dict)):
        if not found and spec.get("permissions", {}).get("things") != "change":
            found.append("It keeps things in something of its own, so it has to ask for “things”: “change”.")
    return found
