"""Tells printings with the same art apart by laying the photo beside the scan of each."""

import json, random, struct, subprocess, sys, time, re, multiprocessing as mp, collections
from pathlib import Path
import cv2, numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import photos
from early import HOME, S, scan

HERE = Path(__file__).parent
KINDS = ["plain", "sleeve", "foil", "worn", "glare", "blurred"]
COLS, ROWS = (504 - 32) // 12 + 1, (704 - 32) // 12 + 1
T = COLS * ROWS
KEEP = (
    "id",
    "name",
    "set",
    "collector_number",
    "released_at",
    "lang",
    "image_status",
    "image_uris",
    "illustration_id",
    "frame",
    "border_color",
    "finishes",
    "promo",
)


def get(url, **q):
    a = S.get(url, params=q, timeout=60)
    time.sleep(0.6)
    return a.json() if a.status_code == 200 else {}


def groups(many):
    f = HOME / f"same-{many}.json"
    if f.exists():
        return json.loads(f.read_text())
    out = []
    r = random.Random(8)
    seen = set()
    while len(out) < many:
        c = get(
            "https://api.scryfall.com/cards/random",
            q="is:reprint game:paper lang:en -is:token -is:oversized is:hires -type:basic",
        )
        if not c.get("image_uris") or c["name"] in seen:
            continue
        seen.add(c["name"])
        al = get(
            "https://api.scryfall.com/cards/search",
            q=f'!"{c["name"]}" game:paper lang:any',
            unique="prints",
            include_multilingual="true",
        ).get("data", [])
        al = [
            {k: x.get(k) for k in KEEP}
            for x in al
            if x.get("image_uris") and x["image_status"] in ("highres_scan", "lowres") and x.get("illustration_id")
        ]
        by = collections.defaultdict(list)
        for x in al:
            if x["lang"] == "en":
                by[x["illustration_id"]].append(x)
        g = max(by.values(), key=len, default=[])
        if len(g) < 2:
            continue
        g = r.sample(g, min(len(g), 20))
        t = r.choice(g)
        other = [
            x
            for x in al
            if x["lang"] != "en"
            and x["lang"] in ("de", "fr", "it", "es", "pt")
            and (x["set"], x["collector_number"]) == (t["set"], t["collector_number"])
        ]
        out.append({"cards": g, "truth": g.index(t), "photo": r.choice(other) if other else t})
    f.write_text(json.dumps(out))
    return out


def pokemon(many):
    f = HOME / f"same-p-{many}.json"
    if f.exists():
        return json.loads(f.read_text())
    al = [
        c
        for c in S.get("https://api.tcgdex.net/v2/en/cards", timeout=60).json()
        if c.get("image") and not re.match(r"[ABP]\d*[ab]?-", c["id"])
    ]
    by = collections.defaultdict(list)
    for c in al:
        by[c["name"]].append(
            {
                "id": "p-" + c["id"],
                "name": c["name"],
                "set": c["id"].rsplit("-", 1)[0],
                "collector_number": c["localId"],
                "image_uris": {"normal": c["image"] + "/high.jpg"},
            }
        )
    r = random.Random(5)
    names = sorted(n for n in by if len(by[n]) > 3)
    r.shuffle(names)
    out = []
    for n in names:
        try:
            cs = by[n][:40]
            small = [
                cv2.resize(cv2.imread(str(scan(c, "normal"))), (32, 44), interpolation=cv2.INTER_AREA)[4:24]
                .astype(float)
                .ravel()
                for c in cs
            ]
        except Exception as e:
            print(n, e)
            continue
        k = np.corrcoef(small) > 0.93
        i = int(k.sum(1).argmax())
        g = [c for c, x in zip(cs, k[i]) if x]
        if len(g) < 2:
            continue
        t = r.randrange(len(g))
        out.append({"cards": g, "truth": t, "photo": g[t]})
        if len(out) == many:
            break
    f.write_text(json.dumps(out))
    return out


def raw(im):
    return struct.pack("<II", im.shape[1], im.shape[0]) + cv2.cvtColor(im, cv2.COLOR_BGR2RGBA).tobytes()


node = None


def work(job):
    global node
    g, seed = job
    node = node or subprocess.Popen(["node", str(HERE / "same.js")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    refs = [cv2.imread(str(scan(c, "normal"))) for c in g["cards"]]
    n = len(refs)
    node.stdin.write(struct.pack("<I", n) + b"".join(map(raw, refs)))
    r = np.random.default_rng(seed)
    p = g["photo"]
    src = cv2.imread(str(scan(p, "normal" if p["id"].startswith("p-") else "large")))
    got = []
    for k in KINDS:
        im, pts = photos.photo(src, 4.05 if g["cards"][g["truth"]]["set"] == "lea" else 2.6, r, k)
        near = pts + r.normal(0, 0.5 * photos.MM, (4, 2))
        node.stdin.write(struct.pack("<I8f", 0, *near.ravel()) + raw(im))
        node.stdin.flush()
        b = np.frombuffer(node.stdout.read(4 * (T * n + 3 * n + 4)), np.float32)
        got.append((b[: T * n].reshape(n, T).astype(np.float16), b[T * n : -1].reshape(n + 1, 3), b[-1]))
    return got


def main():
    h = S.get(
        "https://cards.scryfall.io/normal/front/7/7/77c6fa74-5543-42ac-9ead-0e890b188e99.jpg",
        headers={"Origin": "https://example.org"},
        timeout=30,
    )
    print("scryfall", h.status_code, h.headers.get("access-control-allow-origin"), len(h.content))
    h = S.get(
        "https://assets.tcgdex.net/en/base/base1/4/high.webp", headers={"Origin": "https://example.org"}, timeout=30
    )
    print("tcgdex", h.status_code, h.headers.get("access-control-allow-origin"), len(h.content))
    many = int(sys.argv[1])
    gs = groups(many) + pokemon(many // 3)
    t = time.time()
    for g in gs:
        for c in g["cards"]:
            try:
                scan(c, "normal")
            except Exception as e:
                print("no", c["id"], e)
        try:
            p = g["photo"]
            scan(p, "normal" if p["id"].startswith("p-") else "large")
        except Exception as e:
            print("no", e)
    ok = lambda c, k="normal": (HOME / k / f"{c['id']}.jpg").exists()
    gs = [
        g
        for g in gs
        if all(ok(c) for c in g["cards"]) and ok(g["photo"], "normal" if g["photo"]["id"].startswith("p-") else "large")
    ]
    print("cards", len(gs), "fetched", time.time() - t)
    with mp.Pool() as p:
        got = p.map(work, [(g, i) for i, g in enumerate(gs)], chunksize=2)
    (HOME / "same.json").write_text(json.dumps(gs))
    np.savez_compressed(
        HOME / "same.npz",
        A=np.concatenate([a.ravel() for x in got for a, _, _ in x]),
        B=np.concatenate([b.ravel() for x in got for _, b, _ in x]),
    )
    print("ms", np.mean([m for x in got for *_, m in x]), "refs", np.mean([len(g["cards"]) for g in gs]))
    import weigh

    weigh.main(gs, got)


if __name__ == "__main__":
    main()
