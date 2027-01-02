"""What plugins add to HoardStuff's own pages, and what they do by themselves."""

import json
from datetime import date, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import extras, jobs, packages
from hoardstuff.bundles import learning
from hoardstuff.bundles.models import Learned
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.jobs.models import Job
from hoardstuff.lookup import http
from hoardstuff.packages import checking, installed
from hoardstuff.plugins import asking, parts, running, working

from .test_feature_plugins import SPEC, _load_again, write

EVERYWHERE = SPEC | {
    "permissions": {"things": "read", "everywhere": True}, "shows": ["things", "home"], "jobs": {"look": 2},
    "reads": ["maker"], "websites": ["api.example.org"],
    "learns": {"maker": {"says": {"text": {"text": 10}}, "days": 10}},
}  # fmt: skip
CODE = """
from hoardstuff.plugins.features import Feature, Shown


def by_maker(told):
    return told.maker


class Shelfie(Feature):
    home = ("What <I> found", "A few words")

    def on_things(self, around, things):
        known = around.learned("maker", [thing.maker for thing in things])
        return {
            thing.n: Shown("thing.html", {"thing": thing}, "About <it>", data={"said": known.get(thing.maker)})
            for thing in things
            if thing.title != "Quiet"
        } | {10**6: Shown("thing.html")}

    def on_home(self, around):
        found = around.alike(by_maker)
        return Shown("home.html", {"found": sorted(found)}, data={"makers": sorted(found)}) if found else None

    def look(self, work):
        for name in work.due("maker", work.alike(by_maker)):
            work.learn("maker", name, work.ask("https://api.example.org/find", {"q": name}))
"""
PAGES = {"thing": "<mark>{{ thing }} by {{ thing.maker }}</mark>", "home": "<mark>{{ found|join:'+' }}</mark>"}


def install(monkeypatch, folder, spec=EVERYWHERE, text=CODE, **pages):
    folder = write(folder, spec, text, **(PAGES | pages))
    package = packages.Package(*checking.look(folder, "features"), folder)
    monkeypatch.setitem(packages.PLUGINS, "shelfie", package)
    monkeypatch.setattr(packages, "EVERYWHERE", packages.EVERYWHERE | {"shelfie"})
    _load_again(monkeypatch)
    assert "shelfie" in running.loaded()


@pytest.fixture
def shelfie(tmp_path, monkeypatch):
    install(monkeypatch, tmp_path)


@pytest.fixture
def answers(monkeypatch):
    """What the website answers, by what it is asked."""
    asked = []

    def fetch(name, url, params=None, **how):
        asked.append(params["q"])
        return json.dumps({"text": f"Born {params['q']}"}).encode()

    monkeypatch.setattr(http, "fetch", fetch)
    return asked


@pytest.fixture
def shelves(people):
    """One of Robin's, and one of Sam's that Robin can't see."""
    kinds = {kind.slug: kind for kind in CollectionType.objects.all()}
    mine = Collection.objects.create(owner=people["robin"], name="Discs", type=kinds["music"])
    theirs = Collection.objects.create(owner=people["sam"], name="Secret", type=kinds["books"])
    mine.items.create(title="Homogenic", maker="Björk", year=1997)
    theirs.items.create(title="Emma", maker="Jane Austen", year=1815)
    return mine, theirs


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def run(monkeypatch):
    """Does what is due, of the plugins alone."""
    monkeypatch.setattr(jobs, "JOBS", {})
    jobs.run_due()


# ---- what it can say of itself


@pytest.mark.parametrize(
    ("change", "wrong"),
    [
        ({"shows": ["menu"]}, "“shows” is a list"),
        ({"shows": ["home", "home"]}, "“shows” is a list"),
        ({"permissions": {}}, "has to ask for “things”"),
        ({"jobs": {"look": 0}}, "after how many hours"),
        ({"jobs": {"_look": 2}}, "“jobs” has to be"),
        ({"jobs": ["look"]}, "“jobs” has to be"),
        ({"jobs": {}}, "so it needs “jobs”"),
        ({"websites": []}, "“websites” is a list"),
        ({"reads": ["notes"]}, "“reads” is a list"),
        ({"reads": ["maker", "maker"]}, "“reads” is a list"),
        ({"permissions": {"everywhere": True}, "shows": ["home"]}, "and only then"),
        ({"websites": ["https://api.example.org"]}, "“websites” is a list"),
        ({"learns": {"maker": {"says": {}}}}, "for how many “days”"),
        ({"learns": {"maker": {"says": {"text": 5}, "days": 9}}}, "has a length"),
        ({"learns": {"maker": {"says": {}, "days": 1000}}}, "for how many “days”"),
    ],
)
def test_what_it_cannot_say(change, wrong):
    assert checking.plugin_problems(EVERYWHERE) == []
    assert wrong in " ".join(checking.plugin_problems(EVERYWHERE | change))


def test_it_says_what_it_does():
    said = " ".join(asking.in_words(EVERYWHERE))
    for part in (
        "whichever type", "page of a thing", "home page", "every 2 hours", "websites: api.example.org.",
        "then reads: who made them.",
    ):  # fmt: skip
        assert part in said


@pytest.mark.parametrize(
    ("spec", "text"),
    [
        (EVERYWHERE | {"shows": ["home"]}, CODE),
        (EVERYWHERE | {"jobs": {"other": 2}}, CODE),
        (EVERYWHERE, CODE.replace('home = ("What <I> found", "A few words")', "")),
    ],
)
def test_its_code_does_what_it_says(tmp_path, monkeypatch, caplog, spec, text):
    with pytest.raises(AssertionError):
        install(monkeypatch, tmp_path, spec, text)
    assert "was left out" in caplog.text


def test_one_that_asks_a_website_by_itself_waits_for_a_yes():
    before = {"decided": False, "off": [], "on": [], "held": {}}
    assert not installed.is_on(EVERYWHERE, before) and installed.is_on(EVERYWHERE, before | {"on": ["shelfie"]})
    assert not installed.is_on(EVERYWHERE, before | {"off": ["shelfie"], "on": ["shelfie"]})
    assert installed.is_on({**EVERYWHERE, "websites": []}, before)
    assert "about-makers" not in packages.usual()
    assert "about-makers" in packages.EVERY and "about-makers" not in packages.PLUGINS


def test_its_work_is_told_only_what_it_says_it_reads(monkeypatch, tmp_path, shelves):
    install(monkeypatch, tmp_path)
    shelves[1].items.update(data={"pages": 9}, series="Austen")
    told = []
    look = running.loaded()["shelfie"]
    working.Work(look).alike(told.append, ["books"])
    assert told == [("", "Jane Austen", None, "", {})]
    monkeypatch.setitem(look.spec, "reads", ["title", "year", "details"])
    working.Work(look).alike(told.append, ["books"])
    assert told[1:] == [("Emma", "", 1815, "", {"pages": 9})]


def test_a_plugin_that_works_by_itself_has_to_say_what_it_reads():
    without = {name: value for name, value in EVERYWHERE.items() if name != "reads"}
    assert "“reads” has to say" in " ".join(checking.plugin_problems(without))


# ---- its parts


def test_a_part_on_the_page_of_a_thing(robin, shelves, shelfie):
    thing = shelves[0].items.get()
    page = robin.get(thing.href).text
    assert "<h2>About &lt;it&gt;</h2>" in page and "<mark>Homogenic by Björk</mark>" in page
    thing.title = "Quiet"
    thing.save()
    assert "About &lt;it&gt;" not in robin.get(thing.href).text


def test_never_on_a_public_page(client, shelves, shelfie):
    shelf = shelves[0]
    shelf.public_token = "t" * 22
    shelf.save()
    page = client.get(reverse("public_item", args=[shelf.public_token, shelf.items.get().pk]))
    assert page.status_code == 200 and "About &lt;it&gt;" not in page.text


def test_a_part_on_the_home_page_has_only_what_they_see(robin, shelves, shelfie):
    page = robin.get(reverse("home")).text
    assert "<mark>Björk</mark>" in page and "What &lt;I&gt; found" in page and "Austen" not in page
    shelves[0].delete()
    assert "What &lt;I&gt;" not in robin.get(reverse("home")).text


def test_it_can_be_moved_and_left_out(robin, shelves, shelfie, people, monkeypatch):
    shelf = f"shelf-{shelves[0].pk}"
    assert "What &lt;I&gt; found" in robin.get(reverse("home_arrange")).text
    order = ["plugin-shelfie", "going", "lately", shelf, "loans"]
    robin.post(reverse("home_arrange"), {"part": order, "show": [shelf]})
    assert "<mark>Björk" not in robin.get(reverse("home")).text
    # It keeps its place while it is off.
    monkeypatch.delitem(packages.PLUGINS, "shelfie")
    _load_again(monkeypatch)
    assert "What &lt;I&gt;" not in robin.get(reverse("home_arrange")).text
    robin.post(reverse("home_arrange"), {"part": order[1:], "show": [shelf]})
    people["robin"].refresh_from_db()
    assert people["robin"].home["order"][0] == "plugin-shelfie" and "plugin-shelfie" in people["robin"].home["hidden"]


@pytest.mark.parametrize("fault", ["raise ValueError('not today')", "return {n: 1 for n in range(99)}", "return 5"])
def test_a_fault_leaves_the_page_whole(robin, shelves, tmp_path, monkeypatch, fault):
    text = CODE.replace('known = around.learned("maker", [thing.maker for thing in things])', fault)
    text = text.replace("found = around.alike(by_maker)", fault)
    install(monkeypatch, tmp_path, text=text)
    for page in (shelves[0].items.get().href, reverse("home")):
        answer = robin.get(page)
        assert answer.status_code == 200 and "Homogenic" in answer.text and "<mark>" not in answer.text


def test_the_same_for_other_programs(rf, people, shelves, shelfie, django_assert_max_num_queries):
    request = rf.get("/")
    request.user = people["robin"]
    shelf = shelves[0]
    for n in range(40):
        shelf.items.create(title=f"Album {n}", maker=f"Band {n}")
    learning.learn(running.loaded()["shelfie"].learns["maker"], "Bjork", {"text": "Singer"}, 10)
    items = list(shelf.items.all())
    for item in items:
        item.collection = shelf
    with django_assert_max_num_queries(3):
        found = parts.data_of(request, items)
    assert len(found) == 41 and {json.dumps(one) for one in found.values()} == {
        '{"shelfie": {"said": {"text": "Singer"}}}', '{"shelfie": {"said": null}}',
    }  # fmt: skip
    assert parts.home_data(request)["shelfie"]["makers"][-1] == "Björk"


def test_what_other_programs_cannot_get():
    for wrong in (object(), {1: "a"}, float("nan"), [[[[[[[[1]]]]]]]]):
        with pytest.raises(ValueError, match="“data”"):
            parts._plain(wrong)


# ---- its jobs


def test_a_job_asks_about_everyones_things_and_remembers(shelves, shelfie, answers, monkeypatch):
    run(monkeypatch)
    assert sorted(answers) == ["Björk", "Jane Austen"]
    assert {row.key: row.data for row in Learned.objects.all()} == {
        "bjork": {"text": "Born Björk"}, "janeausten": {"text": "Born Jane"},
    }  # fmt: skip
    job = Job.objects.get(name="shelfie:look")
    assert job.problem == "" and timedelta(hours=1) < job.due_at - timezone.now() <= timedelta(hours=2)
    Job.objects.update(due_at=timezone.now())
    run(monkeypatch)
    assert len(answers) == 2
    # Halfway through its days it is asked again, and after them it is gone.
    Learned.objects.filter(key="bjork").update(
        learned_at=timezone.now() - timedelta(days=6), until=timezone.now() + timedelta(days=4)
    )
    Learned.objects.filter(key="janeausten").update(until=timezone.now())
    kind = running.loaded()["shelfie"].learns["maker"]
    assert learning.known(kind, ["Jane Austen", "Björk"]).keys() == {"Björk"}
    assert learning.due(kind, ["Björk", "Jane Austen", "BJORK", "!"]) == ["Jane Austen", "Björk"]
    learning.forget_what_was_learned()
    assert Learned.objects.get().key == "bjork"


def test_a_run_ends_after_so_many_questions(shelves, shelfie, answers, monkeypatch):
    monkeypatch.setattr(working, "MOST_ASKED", 1)
    run(monkeypatch)
    assert len(answers) == 1 and Job.objects.get(name="shelfie:look").problem == ""
    Job.objects.update(due_at=timezone.now())
    run(monkeypatch)
    assert len({*answers}) == 2


def test_a_job_only_asks_the_websites_it_names(shelves, tmp_path, monkeypatch):
    install(monkeypatch, tmp_path, text=CODE.replace("https://api.example.org", "https://example.com"))
    monkeypatch.setattr(http, "fetch", None)
    run(monkeypatch)
    assert Job.objects.get(name="shelfie:look").problem == "PermissionError" and not Learned.objects.exists()


def test_the_page_of_the_plugin_says_how_it_went(client, people, shelves, shelfie, monkeypatch):
    run(monkeypatch)  # there is no network
    assert working.last_run("shelfie")["problem"] == "SourceError"
    assert extras.is_on("shelfie")


# ---- ours


def test_round_years(robin, shelves, people):
    shelf, year = shelves[0], date.today().year
    for title, ago in (("Old", 50), ("Old", 50), ("Younger", 25), ("New", 24), ("Coming", -25)):
        shelf.items.create(title=title, maker="Someone", year=year - ago)
    page = robin.get(reverse("home")).text
    part = page[page.index("<h2>Round years</h2>") :].partition("</section>")[0]
    assert part.count("<li>") == 2 and part.index("50 years") < part.index("25 years")
    assert (
        f"It is from {year - 50}, so it turns 50 this year." in robin.get(shelf.items.filter(title="Old")[0].href).text
    )
    assert "Round years" not in robin.get(shelf.items.get(title="New").href).text


def test_round_years_show_something_of_each_type(robin, shelves, people):
    year = date.today().year - 25
    books = Collection.objects.create(owner=people["robin"], name="B", type=CollectionType.objects.get(slug="books"))
    for n in range(30):
        shelves[0].items.create(title=f"Album {n:02}", year=year)
    books.items.create(title="The only book", year=year)
    page = robin.get(reverse("home")).text
    part = page[page.index("<h2>Round years</h2>") :].partition("</section>")[0]
    assert "The only book" in part and "And 19 more" in part


PEOPLE = {
    "Ursula K. Le Guin": [
        ("Q1", "Ursula K. Le Guin", "American science fiction author (1929–2018)"),
        ("Q2", "Ursula K. Le Guin Prize", "award for a writer"),
        ("Q9", "Ursula K. Le Guin", "portrait, with the author in a chair"),
        ("Q6", "Ursula K. Le Guin", "American art dealer, cousin of the author"),
    ],
    "Two Alike": [("Q3", "Two Alike", "Irish writer"), ("Q4", "Two Alike", "Scottish poet")],
    "Ursula K Le Guin": [("Q1", "Ursula K. Le Guin", "American science fiction author (1929–2018)")],
    "Foot Baller": [("Q5", "Foot Baller", "association football player")],
    "Breaks It": None,
}


@pytest.fixture
def makers(monkeypatch):
    """The plugin turned on, and a Wikidata with a few people in it."""
    package, asked = packages.EVERY["about-makers"], []
    monkeypatch.setitem(packages.PLUGINS, "about-makers", package)
    monkeypatch.setattr(packages, "EVERYWHERE", packages.EVERYWHERE | {"about-makers"})
    _load_again(monkeypatch)
    born = timezone.localdate() + timedelta(days=3)

    def fetch(name, url, params=None, **how):
        asked.append(params)
        if params["action"] == "wbsearchentities":
            if (found := PEOPLE[params["search"]]) is None:
                raise http.SourceError("no")
            return json.dumps(
                {"search": [{"id": q, "label": at, "description": what} for q, at, what in found]}
            ).encode()
        days = {"P569": (f"+1928-{born:%m-%d}T00:00:00Z", 11), "P570": ("+2018-00-00T00:00:00Z", 9)}
        claims = {
            claim: [{"rank": "normal", "mainsnak": {"datavalue": {"value": {"time": time, "precision": precision}}}}]
            for claim, (time, precision) in days.items()
        }
        page = {"enwiki": {"title": "Ursula K. Le Guin"}}

        def one(number):
            kind = {"mainsnak": {"datavalue": {"value": {"id": "Q3305213" if number == "Q9" else "Q5"}}}}
            return {"claims": claims | {"P31": [kind]}, "sitelinks": page}

        return json.dumps({"entities": {number: one(number) for number in params["ids"].split("|")}}).encode()

    monkeypatch.setattr(http, "fetch", fetch)
    return asked


def test_about_the_makers(robin, people, makers, monkeypatch):
    shelf = Collection.objects.create(owner=people["robin"], name="B", type=CollectionType.objects.get(slug="books"))
    book = shelf.items.create(title="The Dispossessed", maker="Ursula K. Le Guin")
    others = [shelf.items.create(title=name, maker=name) for name in PEOPLE if "Ursula" not in name]
    shelf.items.create(title="The Lathe of Heaven", maker="Ursula K Le Guin")
    both = shelf.items.create(title="Both", maker="Ursula K. Le Guin, Two Alike")
    run(monkeypatch)
    assert {row.key: bool(row.data) for row in Learned.objects.all()} == {
        "booksursulakleguin": True, "bookstwoalike": False, "booksfootballer": False,
    }  # fmt: skip
    page = robin.get(book.href).text
    assert "<h2>Ursula K. Le Guin</h2>" in page and "American science fiction author (1929–2018)." in page
    assert "https://en.wikipedia.org/wiki/Ursula_K._Le_Guin" in page and "Died in 2018." in page
    assert "<h2>Who made it</h2>" in robin.get(both.href).text
    for other in others:
        assert "Found by name" not in robin.get(other.href).text
    home = robin.get(reverse("home")).text
    assert "Birthdays this week" in home and "3 things" in home
    assert home.count("1928") == 1  # one person, though their name is spelled in two ways
    many = len(makers)
    Job.objects.update(due_at=timezone.now())
    run(monkeypatch)
    assert len(makers) == many + 1  # only the one that couldn't be answered


def test_someone_elses_makers_stay_theirs(robin, people, makers, monkeypatch):
    shelf = Collection.objects.create(owner=people["sam"], name="B", type=CollectionType.objects.get(slug="books"))
    shelf.items.create(title="The Dispossessed", maker="Ursula K. Le Guin")
    run(monkeypatch)
    assert Learned.objects.exists() and "Le Guin" not in robin.get(reverse("home")).text
