# -*- coding: utf-8 -*-
"""Repulhetosegi terkep egy turahoz (PNG, kulso csomag nelkul).

Szinezes a felszallo repter szintjehez viszonyitva (m):
  zold       0..200 m (a repter szintjen belul)
  sargazold  200..400   | sarga 400..600 | narancs 600..800 | voros-narancs 800..1000 | voros > 1000
  kek        a repter szintje ALATT (vOlgy), melyebb = sotetebb
Fekete   = "fal": meredek lejto (> WALL ft/km) vagy a repulesi magassag fole eso terep
Halvanyitott teruletek = a repterrol a falak miatt NEM elerheto (a "medence" nem tartalmazza)
Magenta vonal = a tura utvonala, feher pont = latnivalo, sarga csillag = repter

Hasznalat:  py tools\\terrain_map.py tura/valtozat [...]   (pl. machu-picchu/full)
Kimenet: data/terrain_map/<tura>__<valtozat>.png + .txt (meretek, lepték, a medence merete)
Beallitasok (kornyezeti valtozo): MAPCELL (alap 0.5 km), WALL (alap 450,800,1200 ft/km - mindegyikbol kulon kep), MARGIN (alap 8 km), PX (alap 3 px/cella), CLEAR (alap 500 ft)."""
import os
import sys
import gzip
import json
import math
import zlib
import struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import terrain_check as tc

ROOT = tc.ROOT
MAPCELL = float(os.environ.get("MAPCELL", 0.5))
WALLS = [float(x) for x in os.environ.get("WALL", "450,800,1200").split(",")]
WALL = WALLS[0]
MARGIN = float(os.environ.get("MARGIN", 8))
PX = int(os.environ.get("PX", 3))
CLEAR = tc.CLEAR
M2FT = 3.28084
MAXN = 420          # max cella egy oldalon


def png(path, w, h, rows):
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b""))


def band(rel_m):
    if rel_m < 0:
        k = min(1.0, -rel_m / 600.0)
        return (int(150 - 90 * k), int(200 - 90 * k), int(255 - 60 * k))
    for lim, col in ((200, (60, 190, 70)), (400, (170, 210, 60)), (600, (240, 220, 50)), (800, (245, 150, 40)), (1000, (230, 80, 40))):
        if rel_m < lim:
            return col
    return (190, 20, 30)


def draw_line(img, w, h, a, b, col, th=1):
    x0, y0 = a
    x1, y1 = b
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / max(1, n)
        y = y0 + (y1 - y0) * i / max(1, n)
        for dx in range(-th + 1, th):
            for dy in range(-th + 1, th):
                xx, yy = int(x) + dx, int(y) + dy
                if 0 <= xx < w and 0 <= yy < h:
                    img[yy][xx] = col


def dot(img, w, h, c, col, r=4):
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r:
                xx, yy = int(c[0]) + dx, int(c[1]) + dy
                if 0 <= xx < w and 0 <= yy < h:
                    img[yy][xx] = col


def make(t, v, ap, alt_override=None, WALL=WALL, suffix=""):
    pts, names = [], []
    for p in v["pts"]:
        if isinstance(p, str):
            if p in ap:
                pts.append(ap[p])
                names.append(p)
        else:
            pts.append((float(p[1]), float(p[2])))
            names.append(None if p[0] in ("~", "~=") else p[0])
    if len(pts) < 2:
        return None
    alt = float(alt_override or v.get("alt_ft") or 3000)
    la_min = min(p[0] for p in pts)
    la_max = max(p[0] for p in pts)
    lo_min = min(p[1] for p in pts)
    lo_max = max(p[1] for p in pts)
    mla = MARGIN / 111.0
    mlo = MARGIN / (111.0 * max(0.2, math.cos(math.radians((la_min + la_max) / 2))))
    la_min, la_max, lo_min, lo_max = la_min - mla, la_max + mla, lo_min - mlo, lo_max + mlo
    ky = 111.0
    kx = 111.0 * math.cos(math.radians((la_min + la_max) / 2))
    H = int((la_max - la_min) * ky / MAPCELL) + 1
    W = int((lo_max - lo_min) * kx / MAPCELL) + 1
    cell = MAPCELL
    while max(H, W) > MAXN:
        cell *= 1.25
        H = int((la_max - la_min) * ky / cell) + 1
        W = int((lo_max - lo_min) * kx / cell) + 1
    print("   racs %dx%d, cella %.2f km (%d pont) ..." % (W, H, cell, W * H))
    dla = (la_max - la_min) / (H - 1)
    dlo = (lo_max - lo_min) / (W - 1)
    el = [[0.0] * W for _ in range(H)]
    for y in range(H):
        la = la_max - y * dla
        row = tc.elev_fetch([(la, lo_min + x * dlo) for x in range(W)])
        el[y] = row
    # ref: a felszallo repter szintje
    ref = tc.elev_fetch([pts[0]])[0]

    def px(p):
        return ((p[1] - lo_min) / dlo, (la_max - p[0]) / dla)

    # meredekseg ft/km
    slope = [[0.0] * W for _ in range(H)]
    for y in range(H):
        for x in range(W):
            xa, xb = max(0, x - 1), min(W - 1, x + 1)
            ya, yb = max(0, y - 1), min(H - 1, y + 1)
            gx = (el[y][xb] - el[y][xa]) / (max(1, xb - xa) * cell)
            gy = (el[yb][x] - el[ya][x]) / (max(1, yb - ya) * cell)
            slope[y][x] = math.hypot(gx, gy)
    wall = [[slope[y][x] > WALL or el[y][x] + CLEAR > alt for x in range(W)] for y in range(H)]
    sx, sy = px(pts[0])
    sx, sy = int(round(sx)), int(round(sy))
    wall[sy][sx] = False
    # medence: a repterrol elerheto nem-fal cellak
    reach = [[False] * W for _ in range(H)]
    st = [(sx, sy)]
    reach[sy][sx] = True
    while st:
        x, y = st.pop()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nx, ny = x + dx, y + dy
                if 0 <= nx < W and 0 <= ny < H and not reach[ny][nx] and not wall[ny][nx]:
                    reach[ny][nx] = True
                    st.append((nx, ny))
    # kep
    w, h = W * PX, H * PX + 14 * PX // 3 * 3
    img = [[(255, 255, 255)] * w for _ in range(h)]
    for y in range(H):
        for x in range(W):
            if wall[y][x]:
                c = (15, 15, 15)
            else:
                c = band((el[y][x] - ref) / M2FT)
                # kis domborzatarnyalas: meredekseg sotetit
                k = max(0.65, 1.0 - slope[y][x] / 2500.0)
                c = tuple(int(q * k) for q in c)
                if not reach[y][x]:
                    c = tuple(int(q * 0.35 + 150) for q in c)
            for dy in range(PX):
                r = img[y * PX + dy]
                for dx in range(PX):
                    r[x * PX + dx] = c
    # route + latnivalok
    cs = [(px(p)[0] * PX + PX / 2, px(p)[1] * PX + PX / 2) for p in pts]
    for a, b in zip(cs, cs[1:]):
        draw_line(img, w, H * PX, a, b, (255, 0, 220), 2)
    for c, nm in zip(cs, names):
        if nm:
            dot(img, w, H * PX, c, (255, 255, 255), 5)
            dot(img, w, H * PX, c, (0, 0, 0), 2)
    dot(img, w, H * PX, cs[0], (255, 230, 0), 8)
    for p in t.get("pois", []):
        c = px((p[1], p[2]))
        dot(img, w, H * PX, (c[0] * PX + PX / 2, c[1] * PX + PX / 2), (0, 255, 255), 5)
    # jelmagyarazat-sav
    bands = [(30, 60, 160), (60, 190, 70), (170, 210, 60), (240, 220, 50), (245, 150, 40), (230, 80, 40), (190, 20, 30), (15, 15, 15), (210, 210, 210)]
    bw = w // len(bands)
    for i, c in enumerate(bands):
        for y in range(H * PX + 4, h - 2):
            for x in range(i * bw + 2, (i + 1) * bw - 2):
                img[y][x] = c
    base = os.path.join(ROOT, "data", "terrain_map")
    os.makedirs(base, exist_ok=True)
    name = "%s__%s__%s" % (t["id"], v["id"], suffix) if suffix else "%s__%s__fal%d" % (t["id"], v["id"], WALL)
    png(os.path.join(base, name + ".png"), w, h, [[c for px_ in r for c in px_] for r in img])
    nb = sum(1 for y in range(H) for x in range(W) if reach[y][x])
    ntot = W * H
    with open(os.path.join(base, name + ".txt"), "w", encoding="utf-8") as f:
        f.write("%s/%s  repter szintje: %.0f m, repulesi magassag: %.0f ft, cella %.2f km, fal: > %.0f ft/km\n" % (t["id"], v["id"], ref / M2FT, alt, cell, WALL))
        f.write("racs %dx%d, kep %dx%d px; terulet kb. %.0f x %.0f km\n" % (W, H, w, h, W * cell, H * cell))
        f.write("elerheto medence: %d cella (%.0f%%)\n" % (nb, 100.0 * nb / ntot))
        f.write("Jelmagyarazat (alul, balrol jobbra): repter ALATT (kek) | 0-200 m (zold) | 200-400 | 400-600 | 600-800 | 800-1000 | >1000 m (voros) | fal (fekete) | nem elerheto (halvany)\n")
        f.write("Pontok: magenta vonal = utvonal, feher pont = latnivalo, cian pont = tura 'pois' latnivalo, sarga kor = repter\n")
    print("   kesz: data/terrain_map/%s.png (medence %d%%)" % (name, 100 * nb // ntot))
    return True


def main():
    sel = [a for a in sys.argv[1:] if not a.startswith("-")]
    ap = {}
    for ln in gzip.open(os.path.join(ROOT, "data", "airports_rwy.tsv.gz"), "rt", encoding="utf-8"):
        p = ln.split("\t")
        ap[p[0]] = (float(p[2]), float(p[3]))
    d = json.load(open(os.path.join(ROOT, "data", "tours.json"), encoding="utf-8"))
    n = 0
    for t in d["tours"]:
        for v in t["variants"]:
            if sel and ("%s/%s" % (t["id"], v["id"])) not in sel and t["id"] not in sel:
                continue
            print("%s/%s" % (t["id"], v["id"]))
            for wl in WALLS:
                if make(t, v, ap, WALL=wl):
                    n += 1
    print("\nKESZ. %d terkep." % n)


if __name__ == "__main__":
    main()
