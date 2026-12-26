"""Learns to tell the early sets apart, on photos made from scans, and measures it on cards it never saw."""

import base64, json, random, sys, time, multiprocessing as mp
from pathlib import Path
import cv2, numpy as np, requests

sys.path.insert(0, str(Path(__file__).parent))
import photos

HOME = Path.home() / "scans"
SETS = "lea leb ced 2ed 3ed sum fbb 4ed 5ed arn atq leg drk fem ice hml all chr mir vis wth por tmp sth none".split()
RADIUS = {"lea": 4.05, "ced": 0}
S = requests.Session()
S.headers = {"User-Agent": "HoardStuff card pictures (+https://github.com/raetha/hoardstuff)", "Accept": "*/*"}


def cards(q, name):
    f = HOME / f"{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    out = []
    url = "https://api.scryfall.com/cards/search"
    more = {"q": q, "unique": "prints", "order": "name"}
    while url:
        a = S.get(url, params=more, timeout=60)
        time.sleep(0.6)
        a.raise_for_status()
        a = a.json()
        out += [
            {
                k: c.get(k)
                for k in (
                    "id",
                    "name",
                    "set",
                    "image_uris",
                    "collector_number",
                    "released_at",
                    "lang",
                    "image_status",
                    "printed_name",
                )
            }
            for c in a["data"]
        ]
        url, more = a.get("next_page"), None
    f.write_text(json.dumps(out))
    return out


def scan(c, kind="large"):
    f = HOME / kind / f"{c['id']}.jpg"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        time.sleep(0.06)
        r = S.get(c["image_uris"][kind], timeout=60)
        r.raise_for_status()
        f.write_bytes(r.content)
    return f


node = None


def work(job):
    global node
    f, radius, seed, kind = job
    node = node or photos.Node(str(Path(__file__).parent / "pipe.js"))
    g = np.random.default_rng(seed)
    im, pts = photos.photo(cv2.imread(f), radius, g, kind)
    at, x = node.look(im, pts + g.normal(0, 0.55 * photos.MM, (4, 2)))
    return x, float(np.abs(at - pts).max() / 12.1)


def main():
    HOME.mkdir(exist_ok=True)
    have = {
        s: {
            c["name"]: c
            for c in cards(
                "frame:2003 year<2012 is:hires rarity:u or frame:1997 year>=2000 is:hires rarity:u or frame:2015 year<2019 is:hires rarity:u"
                if s == "none"
                else f"set:{s}",
                s,
            )
            if c.get("image_uris") and c["image_status"] in ("highres_scan", "lowres")
        }
        for s in SETS
    }
    print({s: len(have[s]) for s in SETS})
    names = sorted(set().union(*have.values()))
    random.Random(1).shuffle(names)
    jobs = []
    y = []
    part = []
    r = random.Random(2)
    test = set(names[: len(names) // 4])
    PER = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    KINDS = ["plain", "sleeve", "foil", "worn", "glare", "blurred", "mixed"]
    for i, s in enumerate(SETS):
        mine = [n for n in names if n in have[s]]
        tr = [n for n in mine if n not in test][:110]
        te = [n for n in mine if n in test][:40]
        for k in range(PER):
            jobs.append((str(scan(have[s][tr[k % len(tr)]])), RADIUS.get(s, 2.6), r.getrandbits(40), "mixed"))
            y.append(i)
            part.append("train")
        for kind in KINDS:
            for k in range(40):
                jobs.append((str(scan(have[s][te[k % len(te)]])), RADIUS.get(s, 2.6), r.getrandbits(40), kind))
                y.append(i)
                part.append(kind)
    t = time.time()
    with mp.Pool() as pool:
        got = pool.map(work, jobs, chunksize=20)
    print(len(jobs), "photos", round(time.time() - t), "s")
    X = np.stack([g[0] for g in got])
    off = np.array([g[1] for g in got])
    y = np.array(y)
    part = np.array(part)
    for kind in KINDS:
        m = part == kind
        print("edges", kind, "mm off pct50/80/95", np.percentile(off[m], [50, 80, 95]).round(2))
    np.savez_compressed(HOME / "early.npz", X=X.astype(np.float16), y=y, part=part, off=off.astype(np.float32))
    import learn

    learn.main(X, y, part, off, SETS, KINDS)


if __name__ == "__main__":
    main()
