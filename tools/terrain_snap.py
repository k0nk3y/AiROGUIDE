# -*- coding: utf-8 -*-
"""Kezzel rajzolt turak "ra-igazitasa" a terepre.

A rajzolt utvonal (a tours.json-ban "drawn": true jelzesu valtozatok) fixen megmarad (a megnevezett pontok es az iranyvonal), de
szakaszonkent a terep szerint finomodik: ahol a vonal a repulesi magassaghoz kozeli magassagu hegyre / gerincre csuszott,
a program a vonal korul (+/- SNAP_CORR km) keres egy jobb utat, amely
  - a keményen tiltott teruleteken (terep + CLEAR > magassag) nem megy at,
  - a meredek lejtoktol (nagy emelkedes / sullyedes km-enkent) lehetoleg tavol marad (puha buntetes), tehat a volgyeket / sik teruleteket kovetve repul,
  - a rajzolt vonalhoz kozel marad.
Eredmeny: data/tours_javaslat.json + terrain_javaslat.txt (kuldd el atnezesre; az eredeti nem valtozik).

Hasznalat:  py tools\\terrain_snap.py [tura/valtozat ...]       (pl. bagan/mid; nelkule: minden "drawn" valtozat)
Beallitasok (kornyezeti valtozo): SNAP_CORR (alap 8 km), SLOPE_OK (alap 250 ft/km), SLOPE_STEEP (alap 400 ft/km), PEN (alap 6), CELL (alap 0.5 km), CLEAR (alap 500 ft)."""
import os
import sys
import json
import math
import heapq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import terrain_check as tc
import terrain_fix as f

SNAP_CORR = float(os.environ.get("SNAP_CORR", 8.0))
SLOPE_OK = float(os.environ.get("SLOPE_OK", 300))      # ft/km: ennyi meredekseg alatt nincs buntetes (kb. 5%)
SLOPE_STEEP = float(os.environ.get("SLOPE_STEEP", 400))  # ft/km: ennyivel nagyobb meredekseg a buntetes egysege
PEN = float(os.environ.get("PEN", 6.0))
CELL = float(os.environ.get("CELL", 0.5))
CLEAR = tc.CLEAR


def corridor(a, b):
    L = tc.hav(a[0], a[1], b[0], b[1])
    br = tc.brg(a[0], a[1], b[0], b[1])
    nu = max(1, int(L / CELL))
    nv = max(1, int(SNAP_CORR / CELL))
    step = L / nu
    grid = {}
    for i in range(nu + 1):
        la0, lo0 = tc.dest(a[0], a[1], br, i * step)
        for j in range(-nv, nv + 1):
            grid[(i, j)] = tc.dest(la0, lo0, br + math.pi / 2, j * CELL) if j else (la0, lo0)
    return grid, nu, nv, L, step


def search(grid, nu, nv, el, alt, step):
    """Koltseg-alapu A*: szabad cella (terep + CLEAR <= alt); a meredek terep (nagy magassagvaltozas km-enkent) puha buntetes: nem a magassag szamit, hanem a meredekseg; oldaleltérés kis buntetes."""
    blocked = {k: (el[k] + CLEAR > alt) for k in grid}
    # a cella meredeksege: a helyi gradiens nagysaga (ft/km) - nem az uton menti valtozas, igy a hegyoldalon a szintvonal menten sem "olcso" a vonal
    steep = {}
    for (i, j) in grid:
        def dif(a, b, h):
            if a in el and b in el:
                return (el[b] - el[a]) / (2.0 * h)
            if b in el:
                return (el[b] - el[(i, j)]) / h
            if a in el:
                return (el[(i, j)] - el[a]) / h
            return 0.0
        gu = dif((i - 1, j), (i + 1, j), step)
        gv = dif((i, j - 1), (i, j + 1), CELL)
        steep[(i, j)] = math.hypot(gu, gv)
    start, goal = (0, 0), (nu, 0)
    blocked[start] = blocked[goal] = False
    dirs = [(1, 0), (1, 1), (1, -1), (0, 1), (0, -1), (2, 1), (2, -1), (1, 2), (1, -2)]
    pq = [(0.0, 0.0, (start, None))]
    best = {(start, None): 0.0}
    prev = {}
    while pq:
        fg, g, st = heapq.heappop(pq)
        if g > best.get(st, 1e18) + 1e-9:
            continue
        cur, pd = st
        if cur == goal:
            path = [cur]
            while st in prev:
                st = prev[st]
                path.append(st[0])
            return path[::-1]
        for dd in dirs:
            n = (cur[0] + dd[0], cur[1] + dd[1])
            if n not in blocked or blocked[n]:
                continue
            turn = 0.0
            if pd is not None:
                t = abs(math.degrees(math.atan2(dd[1], dd[0]) - math.atan2(pd[1], pd[0])))
                t = min(t, 360 - t)
                if t > 100:
                    continue
                turn = (t / 45.0) ** 2 * CELL * 0.5
            dk = math.hypot(dd[0] * step, dd[1] * CELL)
            pen = max(0.0, 0.5 * (steep[n] + steep[cur]) - SLOPE_OK) / SLOPE_STEEP      # a terep meredeksege a lepes helyen
            ng = g + dk * (1.0 + PEN * pen) + turn + abs(n[1]) * 0.04 * CELL
            ns = (n, dd)
            if ng < best.get(ns, 1e18):
                best[ns] = ng
                prev[ns] = st
                heapq.heappush(pq, (ng + math.hypot((goal[0] - n[0]) * step, goal[1] * CELL), ng, ns))
    return None


def snap_leg(a, b, alt):
    """-> [koztes pontok] (lehet ures), vagy None ha nincs szabad ut"""
    grid, nu, nv, L, step = corridor(a, b)
    keys = list(grid)
    el = dict(zip(keys, tc.elev_fetch([grid[k] for k in keys])))
    path = search(grid, nu, nv, el, alt, step)
    if not path:
        return None
    uv = [(i * step, j * CELL) for i, j in path]
    simp = f.simplify(uv, CELL * 1.2)
    return [grid[(round(u / step), round(v / CELL))] for u, v in simp[1:-1]]


CLEANUP = float(os.environ.get("CLEANUP", 0.25))     # az igazito pont elhagyhato, ha az egyenes szakasz legfeljebb ennyivel (25%) "dragabb" a meredeksegi koltseg szerint


def seg_cost(a, b, alt):
    """(tiltott-e, meredekseg-koltseg) az a -> b egyenes szakaszra (0,5 km-es mintak)."""
    L = max(0.01, tc.hav(a[0], a[1], b[0], b[1]))
    n = max(1, int(L / 0.5))
    d = 0.4 / 111.0
    probe = []
    for i in range(n + 1):
        la, lo = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
        dl = d / max(0.2, math.cos(math.radians(la)))
        probe += [(la, lo), (la + d, lo), (la - d, lo), (la, lo + dl), (la, lo - dl)]
    el = tc.elev_fetch(probe)
    blocked, cost = False, 0.0
    for i in range(n + 1):
        e0, eN, eS, eE, eW = el[5 * i:5 * i + 5]
        if max(e0, eN, eS, eE, eW) + CLEAR > alt:
            blocked = True
        st = math.hypot((eE - eW) / 0.8, (eN - eS) / 0.8)
        cost += (L / n) * (1.0 + PEN * max(0.0, st - SLOPE_OK) / SLOPE_STEEP)
    return blocked, cost


def cleanup(coords, snap, shape, alt):
    """A felesleges (a program altal betett) igazito pontok elhagyasa: ami nem javit erdemben a meredeksegen, vagy hegyes kiszogelest / hajtut csinal."""
    keep = list(range(len(coords)))
    changed = True
    rounds = 0
    while changed and rounds < 6:
        changed = False
        rounds += 1
        k = 1
        while k < len(keep) - 1:
            i = keep[k]
            if not (snap[i] or shape[i]):
                k += 1
                continue
            a, q, b = coords[keep[k - 1]], coords[i], coords[keep[k + 1]]
            t = f.turn(a, q, b)
            if not snap[i] and t <= 120:           # a rajzolt "~" pontot csak hajtu eseten hagyjuk el
                k += 1
                continue
            bl, c_ab = f.retry(seg_cost, a, b, alt)
            if bl:
                k += 1
                continue
            _, c1 = f.retry(seg_cost, a, q, alt)
            _, c2 = f.retry(seg_cost, q, b, alt)
            if t > 110 or c_ab <= (c1 + c2) * (1.0 + CLEANUP):
                del keep[k]
                changed = True
            else:
                k += 1
    return keep


def main():
    only = set(x for x in sys.argv[1:] if not x.startswith("-"))
    if os.path.exists(tc.CACHE):
        tc._cache.update(json.load(open(tc.CACHE)))
    ap = {}
    import gzip
    for ln in gzip.open(os.path.join(f.ROOT, "data", "airports_rwy.tsv.gz"), "rt", encoding="utf-8"):
        p = ln.split("\t")
        ap[p[0]] = (float(p[2]), float(p[3]))
    d = json.load(open(os.path.join(f.ROOT, "data", "tours.json"), encoding="utf-8"))
    out = json.loads(json.dumps(d))
    rep = []
    try:
        for ti, t in enumerate(d["tours"]):
            for vi, v in enumerate(t["variants"]):
                key = t["id"] + "/" + v["id"]
                if only:
                    if key not in only and t["id"] not in only:
                        continue
                elif not v.get("drawn"):
                    continue
                pts = []
                for p in v["pts"]:
                    if isinstance(p, str):
                        pts.append((p, ap[p][0], ap[p][1]) if p in ap else None)
                    else:
                        pts.append((p[0], float(p[1]), float(p[2])))
                if None in pts:
                    continue
                alt = float(v["alt_ft"])
                newpts, notes = [v["pts"][0]], []
                coords, snapf = [(pts[0][1], pts[0][2])], [False]
                for k in range(len(pts) - 1):
                    a, b = pts[k], pts[k + 1]
                    via = f.retry(snap_leg, (a[1], a[2]), (b[1], b[2]), alt)
                    if via is None:
                        notes.append("%s -> %s: NINCS SZABAD UT a rajzolt vonal korul (magassag %d ft) - kezi munka" % (a[0], b[0], alt))
                    elif via:
                        notes.append("%s -> %s: %d igazito pont" % (a[0], b[0], len(via)))
                        for la, lo in via:
                            newpts.append(["~", round(la, 4), round(lo, 4)])
                            coords.append((la, lo))
                            snapf.append(True)
                    newpts.append(v["pts"][k + 1])
                    coords.append((pts[k + 1][1], pts[k + 1][2]))
                    snapf.append(False)
                before = len(newpts)
                shapef = [isinstance(p, list) and str(p[0]).startswith("~") for p in newpts]
                keep = f.retry(cleanup, coords, snapf, shapef, alt)
                # megnevezett pont, amely hajtut csinal: a latnivalo a helyen marad (tour "pois"), az utvonal csak elhalad mellette
                moved = []
                chg = True
                while chg:
                    chg = False
                    for k in range(1, len(keep) - 1):
                        i = keep[k]
                        p = newpts[i]
                        if isinstance(p, list) and not str(p[0]).startswith("~") and f.turn(coords[keep[k - 1]], coords[i], coords[keep[k + 1]]) > 120:
                            bl, _ = f.retry(seg_cost, coords[keep[k - 1]], coords[keep[k + 1]], alt)
                            if not bl:
                                moved.append((p[0], p[1], p[2]))
                                del keep[k]
                                chg = True
                                break
                for nm, la0, lo0 in moved:
                    pl = out["tours"][ti].setdefault("pois", [])
                    if not any(x[0] == nm for x in pl):
                        pl.append([nm, la0, lo0])
                    notes.append("%s: hajtut csinalt -> latnivalokent a helyen marad, az utvonal elhalad mellette" % nm)
                newpts = [newpts[i] for i in keep]
                if before != len(newpts):
                    notes.append("felesleges igazito pont elhagyva: %d -> %d pont" % (before, len(newpts)))
                out["tours"][ti]["variants"][vi]["pts"] = newpts
                rep.append((t["id"], v["id"], notes))
                print("%s/%s" % (t["id"], v["id"]))
                for n in notes:
                    print("   " + n)
                json.dump(out, open(os.path.join(f.ROOT, "data", "tours_javaslat.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
                with open(os.path.join(f.ROOT, "terrain_javaslat.txt"), "w", encoding="utf-8") as fh:
                    for q in rep:
                        fh.write("%s/%s\n" % (q[0], q[1]))
                        for n in q[2]:
                            fh.write("   " + n + "\n")
    finally:
        try:
            json.dump(tc._cache, open(tc.CACHE, "w"))
        except Exception:
            pass
    print("\nKESZ. %d valtozat igazitva. Fajlok: data/tours_javaslat.json, terrain_javaslat.txt - kuldd el atnezesre." % len(rep))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nLeallitva.")
    except Exception:
        import traceback
        traceback.print_exc()
    if os.name == "nt" and not os.environ.get("AUTO"):
        input("\nNyomj Entert a bezarashoz...")
