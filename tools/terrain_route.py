# -*- coding: utf-8 -*-
"""Automatikus, terepkovető útvonal-javaslat a látnivalók között (a repülhetőségi térkép "medencéjében").

A tura megnevezett pontjait (repterek, latnivalok) a kozben megadott sorrendben koti ossze; ket pont kozott a teljes
racson (nem csak a rajzolt vonal korul) A*-gal keresi a legjobb utat:
  - FAL (tilos): meredek lejto (> RWALL ft/km) vagy a repulesi magassag fole eso terep
  - a meredekseg puha buntetes (vOlgyet / sikot kovet)
  - a kapott utat latasi-vonal-alapon leegyszerusiti (kevés pont, nincs felesleges cikcakk)
A latnivalo a PONTOS helyen marad. Ha a latnivalo falon belul van (nem repulheto), az utvonal a legkozelebbi szabad cellaig megy
(~ nezopont), a latnivalo a tura "pois" listajaba kerul.
Rajzolt turanal ("drawn": true) a "~" pontok is utpontok (a rajzolt iranyvonal marad, csak a terephez igazodik).

Hasznalat:  py tools\\terrain_route.py tura/valtozat [...]
Kimenet: data/tours_javaslat.json (csak az erintett valtozatok), data/terrain_map/<tura>__<valtozat>__auto.png (+ .txt)
Beallitasok (kornyezeti valtozo): RCELL (alap 0.4 km), RWALL (alap 1100 ft/km), RPEN (alap 5), ROK (alap 300 ft/km), MARGIN (alap 10 km), ONLY_NAMED=1 (a rajzolt ~ pontokat is figyelmen kivul hagyja)"""
import os
import sys
import gzip
import json
import math
import heapq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import terrain_check as tc
import terrain_map as tm

ROOT = tc.ROOT
RCELL = float(os.environ.get("RCELL", 0.4))
RWALL = float(os.environ.get("RWALL", 1100))
RPEN = float(os.environ.get("RPEN", 5.0))
ROK = float(os.environ.get("ROK", 300))
MARGIN = float(os.environ.get("MARGIN", 10))
CLEAR = tc.CLEAR
MAXN = 700
SMOOTH = float(os.environ.get("SMOOTH", 1.35))      # a leegyszerusitett szakasz legfeljebb ennyiszer lehet dragabb (meredekseg-koltseg) a racs-utnal


class Grid:
    def __init__(self, pts, alt):
        la_min, la_max = min(p[0] for p in pts), max(p[0] for p in pts)
        lo_min, lo_max = min(p[1] for p in pts), max(p[1] for p in pts)
        self.ky = 111.0
        self.kx = 111.0 * max(0.2, math.cos(math.radians((la_min + la_max) / 2)))
        la_min -= MARGIN / self.ky
        la_max += MARGIN / self.ky
        lo_min -= MARGIN / self.kx
        lo_max += MARGIN / self.kx
        self.cell = RCELL
        while True:
            self.H = int((la_max - la_min) * self.ky / self.cell) + 1
            self.W = int((lo_max - lo_min) * self.kx / self.cell) + 1
            if max(self.H, self.W) <= MAXN:
                break
            self.cell *= 1.2
        self.la_max, self.lo_min = la_max, lo_min
        self.dla = (la_max - la_min) / (self.H - 1)
        self.dlo = (lo_max - lo_min) / (self.W - 1)
        print("   racs %dx%d, cella %.2f km (%d pont) ..." % (self.W, self.H, self.cell, self.W * self.H))
        self.el = [tc.elev_fetch([(la_max - y * self.dla, lo_min + x * self.dlo) for x in range(self.W)]) for y in range(self.H)]
        W, H, el, c = self.W, self.H, self.el, self.cell
        self.slope = [[0.0] * W for _ in range(H)]
        for y in range(H):
            for x in range(W):
                xa, xb, ya, yb = max(0, x - 1), min(W - 1, x + 1), max(0, y - 1), min(H - 1, y + 1)
                gx = (el[y][xb] - el[y][xa]) / (max(1, xb - xa) * c)
                gy = (el[yb][x] - el[ya][x]) / (max(1, yb - ya) * c)
                self.slope[y][x] = math.hypot(gx, gy)
        self.alt = alt
        self.set_wall(RWALL)

    def set_wall(self, lim):
        el, slope = self.el, self.slope
        self.wall = [[slope[y][x] > lim or el[y][x] + CLEAR > self.alt for x in range(self.W)] for y in range(self.H)]

    def cellof(self, p):
        return (int(round((p[1] - self.lo_min) / self.dlo)), int(round((self.la_max - p[0]) / self.dla)))

    def coord(self, c):
        return (round(self.la_max - c[1] * self.dla, 4), round(self.lo_min + c[0] * self.dlo, 4))

    def free(self, c):
        x, y = c
        return 0 <= x < self.W and 0 <= y < self.H and not self.wall[y][x]

    def nearest_free(self, c, maxkm=4.0):
        r = int(maxkm / self.cell)
        best = None
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                n = (c[0] + dx, c[1] + dy)
                if self.free(n):
                    d = dx * dx + dy * dy
                    if best is None or d < best[0]:
                        best = (d, n)
        return best[1] if best else None

    def step_cost(self, a, b):
        d = math.hypot((a[0] - b[0]) * self.dlo * self.kx, (a[1] - b[1]) * self.dla * self.ky)
        s = 0.5 * (self.slope[a[1]][a[0]] + self.slope[b[1]][b[0]])
        return d * (1.0 + RPEN * max(0.0, s - ROK) / 400.0)

    def seg_ok(self, a, b):
        """(szabad-e, koltseg) az a->b egyenes szakaszra"""
        n = max(1, int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2))
        cost = 0.0
        prev = a
        for i in range(1, n + 1):
            x = a[0] + (b[0] - a[0]) * i / n
            y = a[1] + (b[1] - a[1]) * i / n
            c = (int(round(x)), int(round(y)))
            if not self.free(c):
                return False, 0.0
            cost += self.step_cost(prev, c) if prev != c else 0.0
            prev = c
        return True, cost

    def astar(self, s, g):
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
        pq = [(0.0, 0.0, s)]
        best = {s: 0.0}
        prev = {}
        while pq:
            _, gc, cur = heapq.heappop(pq)
            if cur == g:
                path = [cur]
                while cur in prev:
                    cur = prev[cur]
                    path.append(cur)
                return path[::-1]
            if gc > best.get(cur, 1e18) + 1e-9:
                continue
            for dx, dy in dirs:
                n = (cur[0] + dx, cur[1] + dy)
                if not self.free(n):
                    continue
                ng = gc + self.step_cost(cur, n)
                if ng < best.get(n, 1e18):
                    best[n] = ng
                    prev[n] = cur
                    h = math.hypot((g[0] - n[0]) * self.dlo * self.kx, (g[1] - n[1]) * self.dla * self.ky)
                    heapq.heappush(pq, (ng + h, ng, n))
        return None

    def smooth(self, path):
        """Latasi-vonal alapu egyszerusites: a legtavolabbi pontig megy egyenesen, ahol a szakasz szabad es nem sokkal dragabb, mint a rács-ut."""
        cum = [0.0]
        for a, b in zip(path, path[1:]):
            cum.append(cum[-1] + self.step_cost(a, b))
        out = [path[0]]
        i = 0
        while i < len(path) - 1:
            j = len(path) - 1
            while j > i + 1:
                ok, c = self.seg_ok(path[i], path[j])
                if ok and c <= (cum[j] - cum[i]) * SMOOTH + 0.4:
                    break
                j -= 1
            out.append(path[j])
            i = j
        return out


def run(t, v, ap):
    pts = []
    for p in v["pts"]:
        if isinstance(p, str):
            if p in ap:
                pts.append((p, ap[p][0], ap[p][1], True))
        else:
            named = p[0] not in ("~", "~=")
            pts.append((p[0], float(p[1]), float(p[2]), named))
    use = [q for q in pts if q[3] or (v.get("drawn") and not os.environ.get("ONLY_NAMED"))]
    if len(use) < 2:
        return None
    alt = float(v.get("alt_ft") or 3000)
    g = Grid([(q[1], q[2]) for q in use], alt)
    moved = []
    wp = []      # (nev, cella, eredeti_pont, szabad)
    for q in use:
        c = g.cellof((q[1], q[2]))
        c = (min(max(c[0], 0), g.W - 1), min(max(c[1], 0), g.H - 1))
        if g.free(c):
            wp.append((q[0], c, q, True))
        else:
            if not q[3]:
                continue          # a falba eso rajzolt "~" pont kimarad (a keresett ut ugyis a szabad terepen megy)
            n = g.nearest_free(c)
            if n is None:
                print("   !! %s kornyeken nincs szabad cella - kihagyva" % q[0])
                continue
            wp.append((q[0], n, q, False))
            if q[3] and not (isinstance(q[0], str) and q[0] in ap):
                moved.append(q)
    # egymashoz nagyon kozeli (< 1 km) "~" utpontok kozul csak az elso marad (ne legyen forgacs / kis hurok)
    keep = []
    for w in wp:
        if keep and not w[2][3] and math.hypot((w[1][0] - keep[-1][1][0]) * g.dlo * g.kx, (w[1][1] - keep[-1][1][1]) * g.dla * g.ky) < 1.0:
            continue
        keep.append(w)
    wp = keep
    out = []
    for k, (a, b) in enumerate(zip(wp, wp[1:])):
        if a[1] == b[1]:
            continue
        path = g.astar(a[1], b[1])
        for fac in (1.4, 2.0):
            if path:
                break
            g.set_wall(RWALL * fac)
            path = g.astar(a[1], b[1])
            if path:
                print("   (%s -> %s: csak %.1fx-es faltureshatarral van ut)" % (a[0], b[0], fac))
        g.set_wall(RWALL)
        if not path:
            print("   !! nincs ut %s -> %s a falak kozott, egyenes szakasz marad" % (a[0], b[0]))
            path = [a[1], b[1]]
        sm = g.smooth(path)
        if not out:
            out.append(("w", a))
        for c in sm[1:-1]:
            out.append(("s", c))
        out.append(("w", b))
    new = []
    for kind, item in out:
        if kind == "s":
            la, lo = g.coord(item)
            new.append(["~", la, lo])
        else:
            nm, c, q, free = item
            if isinstance(nm, str) and nm in ap:
                new.append(nm)
            elif free:
                new.append([nm, q[1], q[2]] if nm not in ("~", "~=") else ["~", q[1], q[2]])
            else:
                la, lo = g.coord(c)
                new.append(["~", la, lo])
    # a rajzolt "~" pontok mar utpontok -> felesleges szomszed duplikatumok kiszurese
    ded = []
    for p in new:
        if ded and ded[-1] == p:
            continue
        ded.append(p)
    nv = dict(v)
    nv["id"] = v["id"] + "-auto"
    lb = v.get("label")
    if isinstance(lb, dict):
        nv["label"] = {k: (x + " (auto)" if isinstance(x, str) else x) for k, x in lb.items()}
    elif isinstance(lb, str):
        nv["label"] = lb + " (auto)"
    nv.pop("drawn", None)
    nv["pts"] = ded
    nv["review"] = "Automatikus terepkovetes (terrain_route): fal > %d ft/km, a latnivalok pontos helyen." % RWALL
    nt = {"id": t["id"], "variants": [nv]}
    pois = list(t.get("pois", []))
    have = {p[0] for p in pois}
    for q in moved:
        if q[0] not in have:
            pois.append([q[0], q[1], q[2]])
            have.add(q[0])
    nt["pois"] = pois
    print("   %d -> %d pont (%d latnivalo a falon belul, pois-ba)" % (len(v["pts"]), len(ded), len(moved)))
    # kep
    tt = dict(t)
    tt["pois"] = pois
    vv = dict(nv)
    tm.make(tt, vv, ap, WALL=RWALL, suffix="auto")
    return nt


def main():
    sel = [a for a in sys.argv[1:] if not a.startswith("-")]
    ap = {}
    for ln in gzip.open(os.path.join(ROOT, "data", "airports_rwy.tsv.gz"), "rt", encoding="utf-8"):
        p = ln.split("\t")
        ap[p[0]] = (float(p[2]), float(p[3]))
    d = json.load(open(os.path.join(ROOT, "data", "tours.json"), encoding="utf-8"))
    res = {"tours": []}
    for t in d["tours"]:
        for v in t["variants"]:
            if sel and ("%s/%s" % (t["id"], v["id"])) not in sel and t["id"] not in sel:
                continue
            print("%s/%s" % (t["id"], v["id"]))
            if v["id"].endswith(("-auto", "-javitott")) or v.get("drawn"):
                continue
            r = run(t, v, ap)
            if r:
                res["tours"].append(r)
    with open(os.path.join(ROOT, "data", "tours_javaslat.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("\nKESZ. %d valtozat. Fajlok: data/tours_javaslat.json, data/terrain_map/*__auto.png" % len(res["tours"]))


if __name__ == "__main__":
    main()
