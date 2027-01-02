#!/usr/bin/env python3
"""Build the website: a front page, the guide from docs/guide, and a demo saved from the real app.

  .venv/bin/python scripts/build_site.py [folder]        # build/site unless given

The demo is every page the `demo` command's first person can reach, so it follows the app by itself.
site/demo.js makes searching and filters work in it; anything else that would need a server says so.
A link that leads nowhere fails the build.
"""

import html
import json
import os
import posixpath
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import markdown

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
GUIDE = "docs/guide"
URL = "https://raetha.github.io/hoardstuff/"
REPO = "https://github.com/raetha/hoardstuff"
BRANCH = "dev" if (ROOT / "DRAFT").exists() else "main"

DEMO_HOST = "hoard.example.org"
PUBLIC = "film-night"  # the address of the collection the demo shares with everyone
PUBLIC_LIST = "rainy-sunday"  # and of the list
PUBLIC_WISHES = "christmas"  # and of the wish list
FOLLOWED = {"view", "type", "page", "in", "by", "part", "show"}  # link parameters that get a page of their own
# These make a key for a real phone, a copy on one, and a new pick each time, which demo.js does by itself.
SKIPPED = ("/account/authenticator/", "/offline/", "/search/pick/")
ATTRIBUTE = re.compile(r'\b(href|src|action)="([^"]*)"')


class BadSite(Exception):
    pass


# ---- the demo


class Demo:
    """Saves the app's pages as files, starting from the home page and following every link."""

    def __init__(self, out: Path) -> None:
        from hoardstuff.accounts.models import User

        self.out = out
        self.person = User.objects.get(username="alex")
        self.pages: dict[str, str | None] = {}  # address in the app -> file, or None if it isn't saved
        self.shown: dict[str, list[int]] = {}  # address of a filtered list -> the things in it

    def get(self, address: str):
        # A new visitor each time, since the app remembers the last view someone chose.
        from django.test import Client

        client = Client(SERVER_NAME=DEMO_HOST, HTTP_USER_AGENT="Windows Firefox/140.0")
        if not address.startswith("/shared/"):
            # Otherwise the account page would list a device for every page saved.
            self.person.devices.all().delete()
            client.force_login(self.person)
            # The name it has over https
            client.cookies["__Host-sessionid"] = client.cookies["sessionid"].value
        return client.get(address, secure=True)

    @staticmethod
    def file_for(address: str) -> str | None:
        from django.utils.text import slugify

        parts = urlsplit(address)
        query = parse_qsl(parts.query)
        if parts.path == "/search/":  # one page, which demo.js narrows by what the address asks for
            return "search/index.html"
        if parts.path == "/matching/":  # a name can have anything in it, which a file's can't
            return f"matching/{slugify(dict(query).get('name', ''), allow_unicode=True) or '-'}/index.html"
        followed = {"series", "by", "part", "page"} if parts.path.endswith("/series/") else FOLLOWED
        if parts.path.startswith(SKIPPED) or not {key for key, _ in query} <= followed:
            return None
        if not parts.path.endswith("/"):
            return parts.path.lstrip("/")
        return parts.path.lstrip("/") + "".join(f"{key}-{value}/" for key, value in query) + "index.html"

    def save(self) -> None:
        waiting = [
            "/",
            "/search/",
            f"/shared/{PUBLIC}/",
            f"/shared/list/{PUBLIC_LIST}/",
            f"/shared/wishes/{PUBLIC_WISHES}/",
        ]
        while waiting:
            address = waiting.pop()
            if address in self.pages:
                continue
            self.pages[address] = file = self.file_for(address)
            if not file or address.startswith("/search/?"):
                continue
            answer = self.get(address)
            if answer.status_code == 302:  # its links lead to where it sends people
                target = urljoin(address, answer["Location"])
                self.pages[address] = self.file_for(target)
                waiting.append(target)
                continue
            if answer.status_code != 200:
                if answer.status_code != 405:  # only a form goes there
                    raise BadSite(f"demo: {address} answered {answer.status_code}")
                self.pages[address] = None
                continue
            path = self.out / file
            path.parent.mkdir(parents=True, exist_ok=True)
            if not answer["Content-Type"].startswith("text/html"):
                path.write_bytes(answer.getvalue())
                continue
            # The demo isn't an app to install, and its camera has nothing to look in.
            page = re.sub(r'<link rel="manifest"[^>]*>\n', "", answer.text).replace(" data-start", "")
            waiting += [link for link in self.links(address, page) if link not in self.pages]
            path.write_text(self.extras(address, page))
        for file in {file for file in self.pages.values() if file and file.endswith(".html")}:
            self.finish(file)
        self.name_collections()
        self.shelve_search()

    def name_collections(self) -> None:
        """Gives each collection an address the guide can use, since its number can change: demo/film-night/."""
        from django.utils.text import slugify

        from hoardstuff.inventory.models import Collection

        for shelf in Collection.objects.visible_to(self.person):
            to = f"../collections/{shelf.pk}/"
            path = self.out / slugify(shelf.name) / "index.html"
            path.parent.mkdir()
            path.write_text(
                f'<!doctype html>\n<meta charset="utf-8">\n<title>{html.escape(shelf.name)}</title>\n'
                f'<meta http-equiv="refresh" content="0; url={to}">\n<a href="{to}">{html.escape(shelf.name)}</a>\n'
            )

    @staticmethod
    def links(address: str, page: str) -> list[str]:
        found = []
        for name, value in ATTRIBUTE.findall(page):
            link = html.unescape(value).partition("#")[0]
            if name != "action" and link and not urlsplit(link).scheme and not link.startswith("/static/"):
                found.append(urljoin(address, link).removesuffix("?"))
        return found

    def extras(self, address: str, page: str) -> str:
        """The page, with what demo.js needs to filter it, and its own address for finish()."""
        found = re.search(r'<form data-autosubmit role="search" aria-label="This \w+">.*?</form>', page, re.DOTALL)
        data = self.filters(urlsplit(address).path, found[0]) if found else None
        # "<" is written so that nothing in the data can end the script element.
        block = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c") if data else ""
        extra = f'<script type="application/json" id="demo-filters">{block}</script>\n' if data else ""
        return page.replace("</body>", f"{extra}<!--from {address}--></body>")

    def filters(self, path: str, form: str) -> dict:
        """Asks the app what each choice in a collection's filters shows, and in which order."""
        from hoardstuff.inventory.models import Item

        choices: dict[str, dict[str, list[int]]] = {}
        for name, options in re.findall(r'<select[^>]*name="(\w+)"[^>]*>(.*?)</select>', form, re.DOTALL):
            choices[name] = {}
            for value, label in re.findall(r'<option(?: value="([^"]*)")?[^>]*>(.*?)</option>', options):
                value = html.unescape(value or label)
                if value.endswith(": any"):
                    value = ""
                choices[name][value] = self.listed(f"{path}?{urlencode({'view': 'list', name: value})}")
        shown = {n for lists in choices.values() for ids in lists.values() for n in ids}
        if not shown:
            raise BadSite(f"demo: found nothing to filter in {path}")
        public = path.startswith("/shared/")
        items = Item.objects.filter(pk__in=shown)
        texts = {i.pk: f"{i.title}\n{i.maker}".lower() for i in items} if public else self.texts(items)
        return {"choices": choices, "text": texts}

    def listed(self, address: str) -> list[int]:
        """The numbers of the things in a list. Every view of a collection asks for the same ones."""
        if address not in self.shown:
            page = self.get(address).text
            if 'aria-label="Pages"' in page:
                raise BadSite(f"demo: {address} has more than one page, which demo.js can't filter")
            rows = re.search(r"<tbody>(.*?)</tbody>", page, re.DOTALL)
            found = re.findall(r'<th[^>]*><a href="[^"]*/(\d+)/"', rows[1]) if rows else []
            self.shown[address] = [int(number) for number in found]
        return self.shown[address]

    def texts(self, items) -> dict[int, str]:
        """What each thing is found by, the places this person sees included."""
        from hoardstuff.inventory import private
        from hoardstuff.inventory.places import Places

        items = list(items)
        Places(self.person).tell(*items)
        found = {}
        for item in items:
            known = [item.search_text, item.private_text if private.knows(item, self.person) else ""]
            found[item.pk] = "\n".join(filter(None, [*known, item.where.path.lower() if item.where else ""]))
        return found

    def finish(self, file: str) -> None:
        """Turns the app's addresses in a page into relative ones, and adds the demo's own parts."""
        path = self.out / file
        up = "../" * file.count("/")
        page = path.read_text()
        address = re.search(r"<!--from (.*?)-->", page)[1]

        def link(match):
            name, value = match[1], html.unescape(match[2])
            if urlsplit(value).scheme or value.startswith("#"):
                return match[0]
            if value.startswith("/static/"):
                return f'{name}="{up}{value[1:]}"'
            target, _, part = value.partition("#")
            target = urljoin(address, target).removesuffix("?")
            to = self.pages.get(target)
            if to is None:
                return f'{name}="#" data-off'
            asks = f"?{urlsplit(target).query}" if target.startswith("/search/?") else ""
            to = (up + to.removesuffix("index.html") or "./") + asks + (f"#{part}" if part else "")
            return f'{name}="{html.escape(to)}"'

        page = ATTRIBUTE.sub(link, page)
        page = re.sub(r'<input type="hidden" name="csrfmiddlewaretoken"[^>]*>', "", page)
        page = page.replace(f"<!--from {address}-->", "")
        page = page.replace(
            "</head>",
            f'<meta name="robots" content="noindex">\n<link rel="stylesheet" href="{up}demo.css">\n'
            f'<script src="{up}demo.js" defer></script>\n</head>',
        )
        bar = (
            '<aside class="demo-bar"><p><strong>Demo.</strong> Sample collections, and nothing you do is saved.</p>'
            f'<a href="{up}../">About HoardStuff</a> <a href="{up}../guide/install.html">Run your own</a></aside>'
        )
        path.write_text(re.sub(r"(<body[^>]*>)", rf"\1\n{bar}", page, count=1))

    def shelve_search(self) -> None:
        """Writes down every thing for the search page, with what demo.js needs to narrow and sort them."""
        from hoardstuff.asked import PER_PAGE
        from hoardstuff.bundles import keeping as bundles
        from hoardstuff.inventory import facets, finding, subjects, things
        from hoardstuff.inventory.models import Item
        from hoardstuff.inventory.places import Places
        from hoardstuff.lending.loans import out
        from hoardstuff.lists.keeping import by_item

        shelves, items = (known := things.seen_by(self.person)).shelves, known.things
        seen = Item.objects.filter(collection__in=shelves)
        cards: dict[int, str] = {}
        for number in range(1, seen.count() // PER_PAGE + 2):
            page = self.get(f"/search/?page={number}").text
            for card, pk in re.findall(r'(<a href="/items/(\d+)/">.*?</a>)', page, re.DOTALL):
                cards[int(pk)] = card.replace('href="/items/', 'href="../items/')
        if missing := set(seen.values_list("pk", flat=True)) - set(cards):
            raise BadSite(f"demo: the search page lacks {len(missing)} things")
        texts, lent = self.texts(seen), out(self.person, items)
        ways = facets.facets_of(shelves.values(), Places(self.person), by_item(self.person), lent,
                               held=bundles.by_kind(shelves))  # fmt: skip
        ranges = facets.ranges_of(shelves.values())
        orders = {sort: [i.pk for i in finding.in_order(items, sort)] for sort in finding.SORTS}
        names = {dict(parse_qsl(urlsplit(page).query))["name"] for page in self.pages if page.startswith("/matching/")}
        about = {name: subjects.Finder(name) for name in names}
        found = [
            {
                "text": texts[item.pk], "card": cards[item.pk],
                "in": {way.key: values for way in ways if (values := way.read(item))}
                | {"matching": {name: name for name, finder in about.items() if finder.match(item)}},
                "at": {r.key: str(value) for r in ranges if (value := r.read(item)) is not None},
                "order": {sort: order.index(item.pk) for sort, order in orders.items()},
            }
            for item in items
        ]  # fmt: skip
        (self.out / "search/things.json").write_text(json.dumps(found, separators=(",", ":")))


def build_demo(out: Path) -> str:
    """Saves the demo and returns its home page, for the front page's shelf."""
    from django.core.management import call_command

    from hoardstuff.inventory.models import Collection
    from hoardstuff.lists.models import ThingList
    from hoardstuff.wishes.models import WishList

    call_command("demo", verbosity=0, stdout=open(os.devnull, "w"))
    Collection.objects.filter(name="Film night").update(public_token=PUBLIC)
    ThingList.objects.filter(name="Rainy Sunday").update(public_token=PUBLIC_LIST)
    WishList.objects.filter(name="Christmas").update(public_token=PUBLIC_WISHES)
    demo = Demo(out)
    demo.save()
    shutil.copytree(ROOT / "hoardstuff/static", out / "static")
    for name in ("demo.css", "demo.js"):
        shutil.copy(SITE / name, out)
    return (out / "index.html").read_text()


# ---- the front page and the guide


def to_html(text: str, source: str, page: str) -> tuple[str, list]:
    """Markdown from the file *source* as HTML for *page*, with its links pointing into the site."""
    writer = markdown.Markdown(extensions=["tables", "fenced_code", "toc", "sane_lists"])
    body = writer.convert(text)

    def link(match):
        name, value = match[1], html.unescape(match[2])
        if value.startswith(URL):
            to = value.removeprefix(URL)
        elif urlsplit(value).scheme or value.startswith("#"):
            return match[0]
        else:
            file, _, part = value.partition("#")
            file = posixpath.normpath(posixpath.join(posixpath.dirname(source), file))
            if not (ROOT / file).exists():
                raise BadSite(f"{source}: {value} doesn't exist")
            part = f"#{part}" if part else ""
            if posixpath.dirname(file) == GUIDE:
                to = (
                    "guide/"
                    + posixpath.basename(file).replace("README.md", "index.html").replace(".md", ".html")
                    + part
                )
            elif file.startswith("docs/images/"):
                to = file.removeprefix("docs/")
            else:
                return f'{name}="{REPO}/blob/{BRANCH}/{file}{part}"'
        return f'{name}="{html.escape("../" * page.count("/") + to) or "./"}"'

    body = re.sub(r'<a (?=href="https?:)', '<a target="_blank" ', ATTRIBUTE.sub(link, body))
    return body.replace("<table>", '<div class="table"><table>').replace(
        "</table>", "</table></div>"
    ), writer.toc_tokens


def section(text: str, heading: str) -> str:
    found = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    if not found:
        raise BadSite(f'README.md has no "{heading}" section, which the front page shows')
    return found[1]


def _shape(shape: dict) -> str:
    """What a value is, in a few words."""
    if "$ref" in shape:
        name = shape["$ref"].rpartition("/")[2]
        return f"[{name}](#{name.lower()})"
    if "anyOf" in shape:
        return " or ".join(_shape(one) for one in shape["anyOf"])
    if "enum" in shape:
        return "one of " + ", ".join(f"`{json.dumps(one).strip('"')}`" for one in shape["enum"])
    kinds = shape.get("type", "anything")
    said = " or ".join([kinds] if isinstance(kinds, str) else kinds)
    if kinds in ("array", ["array", "null"]):
        return f"list of {_shape(shape['items'])}"
    if "object" in said and "properties" in shape:
        return said + " with " + ", ".join(f"`{name}`" for name in shape["properties"])
    return f"{said} ({shape['format']})" if "format" in shape else said


def _table(names: tuple[str, str], rows) -> list[str]:
    cells = [" | ".join(str(cell).replace("|", "\\|") for cell in row) for row in rows]
    return ["", f"| {names[0]} | {names[1]} | |", "| --- | --- | --- |", *(f"| {row} |" for row in cells), ""]


def _parts(shape: dict, *, sent: bool) -> list[str]:
    """What is in an object that is *sent*, or given."""
    rows, needed = [], shape.get("required", ())
    for part, its in shape.get("properties", {}).items():
        before = "Needed. " if sent and part in needed else "" if sent or part in needed else "Not always there. "
        rows.append((f"`{part}`", _shape(its), before + its.get("description", "")))
    return _table(("Part", "Is"), rows)


def reference(told: dict) -> str:
    """The description of the API as a page of the guide, in Markdown."""
    sent = set()  # the names of what programs send
    lines = ["# Every address of the API", "", "Made from the code by itself. [The guide](api.md) has the first steps."]
    lines += ["", f"The same for programs: [openapi.json]({URL}openapi.json), in OpenAPI {told['openapi']}.", ""]
    for group in told["tags"]:
        lines += [f"## {group['name']}", "", group["description"], ""]
        for address, ways in told["paths"].items():
            for method, work in ways.items():
                if group["name"] not in work["tags"]:
                    continue
                lines += [f"### {method.upper()} {told['servers'][0]['url']}{address}", "", work["summary"], ""]
                lines += [work["description"], ""] if "description" in work else []
                if asks := [one for one in work["parameters"] if one["in"] == "query"]:
                    lines += _table(
                        ("Ask", "As"), [(f"`{a['name']}`", _shape(a["schema"]), a["description"]) for a in asks]
                    )
                if "requestBody" in work:
                    ((kind, body),) = work["requestBody"]["content"].items()
                    named = "$ref" in body["schema"]
                    lines += [f"Takes, as `{kind}`: {_shape(body['schema'])}." if named else f"Takes, as `{kind}`:"]
                    lines += [""] if named else _parts(body["schema"], sent=True)
                    sent |= {body["schema"]["$ref"].rpartition("/")[2]} if named else set()
                done = next(one for status, one in work["responses"].items() if status < "300")
                if content := done["content"].get("application/json"):
                    lines += [f"Gives: {_shape(content['schema'])}.", ""]
    lines += ["## What is sent and given", ""]
    for name, shape in told["components"]["schemas"].items():
        lines += [f"### {name}", "", shape.get("description", ""), ""]
        lines += _parts(shape, sent=name in sent)
    return "\n".join(lines)


def build_pages(out: Path, demo_home: str) -> None:
    from django.template import engines

    def render(template: str, page: str, **context) -> None:
        up = "../" * page.count("/")
        context |= {"up": up, "repo": REPO, "url": URL + page.removesuffix("index.html"), "site": URL}
        text = engines["django"].from_string((SITE / template).read_text()).render(context)
        (out / page).parent.mkdir(parents=True, exist_ok=True)
        (out / page).write_text(text)

    # The guide's contents page is also its menu: a page that isn't linked there fails the build.
    contents = (ROOT / GUIDE / "README.md").read_text()
    menu = [
        {
            "name": name,
            "pages": [{"title": t, "file": f"{f}.html"} for t, f in re.findall(r"\[(.+?)\]\(([\w-]+)\.md\)", part)],
        }
        for name, part in re.findall(r"^## (.+?)\n(.*?)(?=^## |\Z)", contents, re.DOTALL | re.MULTILINE)
    ]
    listed = {entry["file"] for part in menu for entry in part["pages"]}
    for source in sorted((ROOT / GUIDE).glob("*.md")):
        file = "index.html" if source.name == "README.md" else f"{source.stem}.html"
        if file != "index.html" and file not in listed:
            raise BadSite(f"{GUIDE}/README.md doesn't link to {source.name}")
        text = source.read_text()
        body, toc = to_html(text, f"{GUIDE}/{source.name}", f"guide/{file}")
        parts = toc[0]["children"] if toc and file != "index.html" else []
        title = re.match(r"# (.+)", text)[1]
        render("guide.html", f"guide/{file}", body=body, title=title, menu=menu, file=file, parts=parts)

    from hoardstuff.api.describing import description

    (out / "openapi.json").write_text(json.dumps(description(), ensure_ascii=False, indent=1))
    body, toc = to_html(reference(description()), f"{GUIDE}/api.md", "guide/api-reference.html")
    render(
        "guide.html", "guide/api-reference.html", body=body, title="Every address of the API", menu=menu,
        file="api-reference.html", parts=toc[0]["children"],
    )  # fmt: skip

    readme = (ROOT / "README.md").read_text()
    features = re.search(r"(?:^- .+\n)+", readme, re.MULTILINE)[0]
    spines = re.findall(r'<a class="spine .*?</a>', demo_home, re.DOTALL)
    render(
        "home.html", "index.html",
        features=to_html(features, "README.md", "index.html")[0],
        run=to_html(section(readme, "Run it"), "README.md", "index.html")[0],
        app=to_html(section(readme, "Help us make a phone app"), "README.md", "index.html")[0],
        spines="".join(re.sub(r'\b(href|src)="', r'\1="demo/', s) for s in spines[1::3]),
        menu=menu,
    )  # fmt: skip
    render("404.html", "404.html")

    shutil.copytree(ROOT / "docs/images", out / "images")
    shutil.copy(SITE / "site.css", out)
    # What the install steps download, at an address that stays the same from one release to the next.
    shutil.copy(ROOT / "examples/docker-compose.yml.example", out / "compose.yaml")


def check(out: Path) -> None:
    """Every link inside the site leads to a page, and to a part of it that is there."""
    pages = {path: path.read_text() for path in out.rglob("*.html")}
    ids = {path: set(re.findall(r'\bid="([^"]+)"', text)) for path, text in pages.items()}
    problems = []
    for path, text in pages.items():
        for _, value in ATTRIBUTE.findall(text):
            parts = urlsplit(html.unescape(value))
            if parts.scheme or value == "#":
                continue
            target = (path.parent / parts.path).resolve() if parts.path else path
            target = target / "index.html" if target.is_dir() else target
            if not target.is_file() or (parts.fragment and parts.fragment not in ids.get(target, ())):
                problems.append(f"{path.relative_to(out)}: {value}")
    if problems:
        raise BadSite("links that lead nowhere:\n  " + "\n  ".join(sorted(problems)[:30]))


def build(out: Path) -> None:
    """Needs Django set up, with an empty database."""
    out = out.resolve()
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    build_pages(out, build_demo(out / "demo"))
    check(out)


def main() -> None:
    # The tests' settings: the real ones, with a data folder that is thrown away.
    sys.path.insert(0, str(ROOT))
    os.environ["DJANGO_SETTINGS_MODULE"] = "tests.settings"
    os.environ.pop("HOARDSTUFF_DATABASE_URL", None)
    import django
    from django.core.management import call_command

    django.setup()
    call_command("migrate", interactive=False, verbosity=0)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build/site"
    try:
        build(out)
    except BadSite as problem:
        sys.exit(str(problem))
    finally:
        shutil.rmtree(os.environ["HOARDSTUFF_DATA_DIR"], ignore_errors=True)
    print(f"built {sum(1 for _ in out.rglob('*.html'))} pages in {out}")


if __name__ == "__main__":
    main()
