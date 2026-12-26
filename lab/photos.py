"""Makes photos of scans as a phone sees a card in the frame: about 760 by 1065 pixels of it in 1080 by 1440."""

import struct, subprocess
import cv2, numpy as np

MM = 745 / 63


def rounded(w, h, r):
    m = np.zeros((h * 2, w * 2), np.uint8)
    r = int(r * 2)
    if r <= 0:
        m[:] = 255
    else:
        cv2.rectangle(m, (r, 0), (w * 2 - r - 1, h * 2), 255, -1)
        cv2.rectangle(m, (0, r), (w * 2, h * 2 - r - 1), 255, -1)
        for c in ((r, r), (w * 2 - r - 1, r), (r, h * 2 - r - 1), (w * 2 - r - 1, h * 2 - r - 1)):
            cv2.circle(m, c, r, 255, -1)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA)


def table(g, w, h):
    base = g.uniform(10, 245, 3) if g.random() < 0.6 else np.full(3, g.uniform(8, 250))
    im = np.ones((h, w, 3), np.float32) * base.astype(np.float32)
    for s, a in ((3, 6), (12, 8), (90, 16)):
        n = cv2.resize(
            g.normal(0, 1, (max(2, h // s), max(2, w // (s * int(g.choice([1, 1, 8])))))).astype(np.float32), (w, h)
        )
        im += n[..., None] * g.uniform(0, a)
    return np.clip(im, 0, 255)


def photo(card, radius, g, kind="mixed", W=1080, H=1440):
    """*card* as scanned, *radius* of its corners in mm. Gives the picture and where the corners are in it."""
    ch, cw = card.shape[:2]
    card = card.astype(np.float32)
    has = lambda name, p: kind == name or (kind == "mixed" and g.random() < p)
    # Real cards aren't scans: the print is a little off the middle, the cut varies, and inks differ and fade.
    dx, dy = np.clip(g.normal(0, 0.35, 2), -1, 1) * cw / 63
    card = cv2.warpAffine(card, np.float32([[1, 0, dx], [0, 1, dy]]), (cw, ch), borderMode=cv2.BORDER_REPLICATE)
    if radius:
        radius += g.uniform(-0.25, 0.25)
    mask = rounded(cw, ch, radius * cw / 63)
    grey = card.mean(-1, keepdims=True)
    card = np.clip(grey + (card - grey) * g.uniform(0.45, 1.25), 0, 255)
    card = 255 * (card / 255) ** g.uniform(0.75, 1.3)
    lift = g.uniform(0, 28)
    card = lift + card * (g.uniform(225, 255) - lift) / 255
    if has("worn", 0.25):  # white where the edge is rubbed off, and scratches
        rub = cv2.GaussianBlur(g.normal(0, 1, (ch // 8, cw // 8)).astype(np.float32), (0, 0), 1.5)
        rub = cv2.resize(rub / rub.std(), (cw, ch))
        edge = cv2.distanceTransform((mask > 128).astype(np.uint8), cv2.DIST_L2, 3)
        w = np.clip((rub - g.uniform(0.3, 1.4)) * 2, 0, 1) * (edge < g.uniform(3, 10))
        card = card * (1 - w[..., None]) + 215 * w[..., None]
        for _ in range(g.integers(0, 8)):
            p = g.integers(0, [cw, ch])
            cv2.line(
                card,
                tuple(int(x) for x in p),
                tuple(int(x) for x in p + g.integers(-90, 90, 2)),
                tuple([float(g.uniform(150, 235))] * 3),
                1,
                cv2.LINE_AA,
            )
        if radius and g.random() < 0.5:
            mask = np.minimum(mask, rounded(cw, ch, (radius + g.uniform(0, 0.5)) * cw / 63))
        mask = cv2.erode(mask, np.ones((3, 3)), iterations=int(g.integers(0, 2)))
    if has("foil", 0.12):  # a rainbow that lies over it
        yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
        a = g.uniform(0, 6.28)
        t = (xx * np.cos(a) + yy * np.sin(a)) / g.uniform(120, 500) + cv2.resize(
            g.normal(0, 1, (5, 4)).astype(np.float32), (cw, ch)
        ) * 0.6
        rain = np.stack([np.sin(6.28 * (t + k / 3)) * 0.5 + 0.5 for k in range(3)], -1)
        card = np.clip(card * (1 - (s := g.uniform(0.12, 0.4))) + rain * 255 * s, 0, 255)
    tall = g.uniform(0.86, 1.04) * 1065
    wide = tall * 63 / 88
    ang = np.deg2rad(g.uniform(-4, 4))
    pts = np.array([[-wide / 2, -tall / 2], [wide / 2, -tall / 2], [wide / 2, tall / 2], [-wide / 2, tall / 2]]) * (
        1 + g.uniform(-0.025, 0.025, (4, 2))
    )
    R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    pts = pts @ R.T + [W / 2 + g.uniform(-30, 30), H / 2 + g.uniform(-35, 35)]
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [cw, 0], [cw, ch], [0, ch]]), np.float32(pts))
    warp = lambda x: cv2.warpPerspective(x, M, (W, H), flags=cv2.INTER_AREA)
    wm = warp(mask).astype(np.float32) / 255
    bg = table(g, W, H)
    sh = cv2.GaussianBlur(np.roll(wm, tuple(g.integers(-8, 9, 2)), (0, 1)), (0, 0), g.uniform(3, 14))
    bg *= (1 - g.uniform(0.05, 0.45) * sh)[..., None]
    sleeve = has("sleeve", 0.3)
    if sleeve:  # clear plastic a little larger than the card
        c = pts.mean(0)
        q = c + (pts - c) * (1 + g.uniform(0.02, 0.07, 2))
        p = np.zeros((H, W), np.float32)
        cv2.fillConvexPoly(p, q.astype(np.int32), 1.0, cv2.LINE_AA)
        e = cv2.morphologyEx(p, cv2.MORPH_GRADIENT, np.ones((3, 3)))
        o = g.uniform(0.03, 0.2)
        bg = bg * (1 - o * p[..., None]) + g.uniform(150, 235) * o * p[..., None] + e[..., None] * g.uniform(10, 70)
    im = bg * (1 - wm[..., None]) + warp(card) * wm[..., None]
    if sleeve:
        o = g.uniform(0.02, 0.12) * p[..., None]
        im = im * (1 - o) + 225 * o
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    a = g.uniform(0, 6.28)
    im *= (1 + g.uniform(0, 0.45) * ((xx / W - 0.5) * np.cos(a) + (yy / H - 0.5) * np.sin(a)))[..., None]
    for _ in range(int(has("glare", 0.35)) * int(g.integers(1, 3))):
        x, y = W / 2 + g.uniform(-0.35, 0.35) * wide, H / 2 + g.uniform(-0.45, 0.45) * tall
        s = g.uniform(30, 130)
        im += (np.exp(-(((xx - x) / s) ** 2 + ((yy - y) / s / g.uniform(0.5, 3)) ** 2) / 2) * g.uniform(60, 230))[
            ..., None
        ]
    im *= (g.uniform(0.84, 1.1, 3) * g.uniform(0.6, 1.12)).astype(np.float32)
    im = cv2.GaussianBlur(np.clip(im, 0, 255), (0, 0), g.uniform(0.5, 1.5 if kind != "blurred" else 3)) + g.normal(
        0, g.uniform(1, 5), (H, W, 1)
    ).astype(np.float32)
    im = cv2.imdecode(cv2.imencode(".jpg", np.clip(im, 0, 255).astype(np.uint8), [1, int(g.integers(70, 95))])[1], 1)
    return im, pts


class Node:
    def __init__(s, script):
        s.p = subprocess.Popen(["node", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def look(s, im, near):
        h, w = im.shape[:2]
        s.p.stdin.write(
            struct.pack("<II8f", w, h, *np.asarray(near).ravel()) + cv2.cvtColor(im, cv2.COLOR_BGR2RGBA).tobytes()
        )
        s.p.stdin.flush()
        b = s.p.stdout.read(36)
        n = struct.unpack("<I", b[:4])[0]
        return np.frombuffer(b[4:], np.float32).reshape(4, 2), np.frombuffer(s.p.stdout.read(4 * n), np.float32)
