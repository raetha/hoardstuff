"""How often the name, number, set code and year are read, by era."""

import json, random, re, struct, subprocess, sys, time, collections, difflib, multiprocessing as mp
from pathlib import Path
import cv2, numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import photos
from early import HOME, S, scan
from same import get

HERE = Path(__file__).parent
KINDS = ["plain", "sleeve", "foil", "worn", "glare", "blurred"]
FRAMES = {
    "1993-1996": "frame:1993",
    "1997-2003": "frame:1997",
    "2003-2014": "frame:2003",
    "2015-": "frame:2015 year>=2015",
}


def some(name, q, many):
    f = HOME / f"read-{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    out = {}
    while len(out) < many:
        c = get("https://api.scryfall.com/cards/random", q=f"({q}) game:paper lang:en -is:token -is:oversized is:hires")
        if c.get("image_uris"):
            out[c["id"]] = {
                k: c.get(k)
                for k in ("id", "name", "flavor_name", "set", "collector_number", "released_at", "image_uris")
            }
    f.write_text(json.dumps(list(out.values())))
    return list(out.values())


def pokemon(many):
    f = HOME / "read-pokemon.json"
    if f.exists():
        return json.loads(f.read_text())
    al = [
        c
        for c in S.get("https://api.tcgdex.net/v2/en/cards", timeout=60).json()
        if c.get("image") and not re.match(r"[ABP]\d*[ab]?-", c["id"])
    ]
    r = random.Random(4)
    out = []
    for c in r.sample(al, many):
        out.append(
            {
                "id": "p-" + c["id"],
                "name": c["name"],
                "set": c["id"].rsplit("-", 1)[0],
                "collector_number": c["localId"],
                "image_uris": {"large": c["image"] + "/high.jpg"},
            }
        )
    f.write_text(json.dumps(out))
    return out


node = None


def work(job):
    global node
    f, seed, kind = job
    node = node or subprocess.Popen(
        ["node", str(HERE / "read.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    g = np.random.default_rng(seed)
    im, pts = photos.photo(cv2.imread(f), 2.8, g, kind)
    near = pts + g.normal(0, 0.5 * photos.MM, (4, 2))
    h, w = im.shape[:2]
    node.stdin.write(struct.pack("<II8f", w, h, *near.ravel()) + cv2.cvtColor(im, cv2.COLOR_BGR2RGBA).tobytes())
    node.stdin.flush()
    return json.loads(node.stdout.readline())


plain = lambda t: re.sub(r"[^a-z]", "", t.lower())


def called(name, t):
    a = plain(name.split(" // ")[0])
    best = 0
    for line in t.split("\n"):
        b = plain(line)
        if len(b) > 2:
            m = difflib.SequenceMatcher(None, a, b, autojunk=False)
            best = max(best, sum(x.size for x in m.get_matching_blocks() if x.size > 1) / len(a))
    return best


def main():
    for q in (
        "cards/ltc/361",
        "cards/search?q=%21%22Meduseld%2C+Golden+Hall+of+Edoras%22&unique=prints",
        "cards/named?fuzzy=Meduseld+Golden%3A+Hal+of+Edoras",
        "cards/named?fuzzy=Castle+Ardenval",
        "cards/ltc/391",
        "cards/ltc/391z",
    ):
        a = S.get("https://api.scryfall.com/" + q, timeout=60)
        time.sleep(0.6)
        a = a.json()
        print(
            q,
            [
                (
                    c.get("id"),
                    c.get("name"),
                    c.get("flavor_name"),
                    c.get("set"),
                    c.get("collector_number"),
                    c.get("finishes"),
                    c.get("promo_types"),
                    c.get("frame_effects"),
                    c.get("illustration_id"),
                )
                for c in a.get("data", [a])
            ][:6],
        )
    groups = {k: some(k, q, 100) for k, q in FRAMES.items()}
    groups["Pokemon"] = pokemon(100)
    jobs = []
    about = []
    r = random.Random(3)
    for g, cs in groups.items():
        for c in cs:
            try:
                f = scan(c, "large" if g == "Pokemon" else "png")
            except Exception as e:
                print("no", c["id"], e)
                continue
            for k in KINDS:
                jobs.append((str(f), r.getrandbits(40), k))
                about.append((g, k, c))
    with mp.Pool() as p:
        got = p.map(work, jobs, chunksize=6)
    n = collections.Counter()
    shown = collections.Counter()
    for (g, k, c), a in zip(about, got):
        num = re.sub(r"\D", "", c["collector_number"]).lstrip("0")
        names = [c["name"]] + ([c["flavor_name"]] if c.get("flavor_name") else [])
        y = (c.get("released_at") or "")[:4]
        for part in ("name", "name2"):
            v = max(called(x, a[part]) for x in names)
            n[g, k, part + " .8"] += v > 0.8
            n[g, k, part + " .6"] += v > 0.6
        any_ = []
        for part in ("left", "left2", "num", "set", "right"):
            t = a[part]
            d = [x.lstrip("0") for x in re.findall(r"\d+", t)]
            ok = num in d and num != ""
            n[g, k, part + " no"] += ok
            any_.append(ok)
            n[g, k, part + " set"] += bool(
                re.search(r"(?<![A-Z0-9])" + re.escape(c["set"].upper()) + r"(?![A-Z0-9])", t)
            )
            n[g, k, part + " year"] += bool(y) and y in t
            n[g, "ms", part] += a["ms_" + part]
        n[g, k, "any no"] += any(any_)
        n[g, k, "any set"] += any(
            re.search(r"(?<![A-Z0-9])" + re.escape(c["set"].upper()) + r"(?![A-Z0-9])", a[p])
            for p in ("left", "left2", "set")
        )
        n[g, k, "n"] += 1
        if k in ("plain", "glare") and shown[g, k] < 6:
            shown[g, k] += 1
            print(
                g,
                k,
                c["set"],
                c["collector_number"],
                c["name"],
                "|",
                *(repr(a[p][:70]) for p in ("name", "name2", "left", "left2", "num", "right")),
            )
    for g in groups:
        for k in KINDS:
            print(
                f"{g:10}{k:8}",
                *(
                    f"{x} {n[g, k, x] / n[g, k, 'n']:.2f}"
                    for x in (
                        "name .8",
                        "name .6",
                        "name2 .8",
                        "name2 .6",
                        "any no",
                        "any set",
                        "left no",
                        "left2 no",
                        "num no",
                        "right no",
                        "left set",
                        "left2 set",
                        "set set",
                        "right year",
                    )
                ),
            )
        print(g, "ms", {p: round(n[g, "ms", p] / 600) for p in ("left", "left2", "num", "set", "right")})


if __name__ == "__main__":
    main()
