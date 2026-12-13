#!/usr/bin/env python3
"""
Rozřeže trasy spočítané nástrojem pfaedle na úseky mezi sousedními zastávkami.

Vstup:  složka (nebo .zip) s GTFS z pfaedle (trips.txt, stop_times.txt, shapes.txt, stops.txt)
Výstup: trasy.txt.gz – řádky  "<stop_id od>\t<stop_id do>\t<polyline>"
        (polyline = Google Encoded Polyline, přesnost 1e-5 ≈ 1 m)

Úseky jsou nezávislé na číslech spojů, takže soubor funguje i se staršími/novějšími
verzemi jízdního řádu v telefonu. Používá jen standardní knihovnu Pythonu.
"""
import csv
import gzip
import io
import math
import os
import sys
import zipfile
from collections import defaultdict

TOLERANCE_M = 2.0       # zjednodušení čáry (Douglas–Peucker)
MAX_ODCHYLKA_M = 150.0  # zastávka dál od trasy => úsek vynecháme (appka nakreslí rovně)


class Gtfs:
    def __init__(self, cesta):
        self.zip = zipfile.ZipFile(cesta) if cesta.endswith(".zip") else None
        self.cesta = cesta

    def cti(self, jmeno):
        if self.zip:
            f = io.TextIOWrapper(self.zip.open(jmeno), encoding="utf-8-sig")
        else:
            f = open(os.path.join(self.cesta, jmeno), encoding="utf-8-sig")
        return csv.DictReader(f)


def xy(lat, lon, lat0):
    return lon * 111320.0 * math.cos(math.radians(lat0)), lat * 111320.0


def douglas_peucker(body, tol, lat0):
    if len(body) <= 2:
        return body
    p = [xy(a, b, lat0) for a, b in body]
    drzet = [False] * len(body)
    drzet[0] = drzet[-1] = True
    zasobnik = [(0, len(body) - 1)]
    while zasobnik:
        i, j = zasobnik.pop()
        ax, ay = p[i]
        bx, by = p[j]
        dx, dy = bx - ax, by - ay
        dd = dx * dx + dy * dy
        nej, nejk = -1.0, -1
        for k in range(i + 1, j):
            px, py = p[k]
            if dd == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / dd))
                d = math.hypot(ax + t * dx - px, ay + t * dy - py)
            if d > nej:
                nej, nejk = d, k
        if nej > tol:
            drzet[nejk] = True
            zasobnik.append((i, nejk))
            zasobnik.append((nejk, j))
    return [b for b, d in zip(body, drzet) if d]


def zakoduj(body):
    """Google Encoded Polyline (přesnost 5 desetinných míst)."""
    vysledek = []
    plat = plon = 0
    for lat, lon in body:
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        for hodnota in (ilat - plat, ilon - plon):
            v = ~(hodnota << 1) if hodnota < 0 else (hodnota << 1)
            while v >= 0x20:
                vysledek.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            vysledek.append(chr(v + 63))
        plat, plon = ilat, ilon
    return "".join(vysledek)


def delky(body, lat0):
    """Kumulativní vzdálenost podél čáry v metrech."""
    d = [0.0]
    p = [xy(a, b, lat0) for a, b in body]
    for i in range(1, len(p)):
        d.append(d[-1] + math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]))
    return d, p


def promitni(p, d, bod, od_useku):
    """Nejbližší místo na čáře od úseku od_useku dál: (vzdálenost podél čáry, odchylka)."""
    nej = None
    px, py = bod
    for i in range(od_useku, len(p) - 1):
        ax, ay = p[i]
        bx, by = p[i + 1]
        dx, dy = bx - ax, by - ay
        dd = dx * dx + dy * dy
        t = 0.0 if dd == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / dd))
        o = math.hypot(ax + t * dx - px, ay + t * dy - py)
        if nej is None or o < nej[1] - 1e-9:
            nej = (d[i] + t * (d[i + 1] - d[i]), o, i)
        # zastávka už je nalezená a trasa pokračuje dál => nehledáme zbytečně až do konce
        # (zrychlení; zároveň u okružních linek nenajdeme stejnou zastávku na druhém konci)
        if nej[1] < MAX_ODCHYLKA_M and d[i] - nej[0] > 3000:
            break
    return nej


def vyrez(body, d, od, do):
    """Část čáry mezi vzdálenostmi od..do (metry podél čáry)."""
    def bod_v(s):
        for i in range(1, len(d)):
            if d[i] >= s:
                usek = d[i] - d[i - 1]
                t = 0 if usek == 0 else (s - d[i - 1]) / usek
                a, b = body[i - 1], body[i]
                return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        return body[-1]

    vysledek = [bod_v(od)]
    for i in range(len(d)):
        if od < d[i] < do:
            vysledek.append(body[i])
    vysledek.append(bod_v(do))
    return vysledek


def main():
    vstup, vystup = sys.argv[1], sys.argv[2]
    g = Gtfs(vstup)

    zastavky = {r["stop_id"]: (float(r["stop_lat"]), float(r["stop_lon"]))
                for r in g.cti("stops.txt") if r.get("stop_lat")}

    tvary = defaultdict(list)
    for r in g.cti("shapes.txt"):
        tvary[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
    for k in tvary:
        tvary[k].sort()
        tvary[k] = [(a, b) for _, a, b in tvary[k]]
    print("tvarů:", len(tvary))

    trip_tvar = {r["trip_id"]: r.get("shape_id", "") for r in g.cti("trips.txt")}

    spoje = defaultdict(list)
    for r in g.cti("stop_times.txt"):
        spoje[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"]))

    # každou posloupnost zastávek se stejným tvarem stačí zpracovat jednou
    hotove = set()
    useky = {}
    for trip, l in spoje.items():
        tvar = trip_tvar.get(trip)
        if not tvar or tvar not in tvary:
            continue
        l.sort()
        ids = [s for _, s in l]
        klic = (tvar, tuple(ids))
        if klic in hotove:
            continue
        hotove.add(klic)
        if all((a, b) in useky for a, b in zip(ids, ids[1:])):
            continue

        body = tvary[tvar]
        if len(body) < 2:
            continue
        lat0 = body[0][0]
        d, p = delky(body, lat0)
        posledni_usek = 0
        mista = []
        for sid in ids:
            z = zastavky.get(sid)
            if z is None:
                mista.append(None)
                continue
            m = promitni(p, d, xy(z[0], z[1], lat0), posledni_usek)
            if m is None or m[1] > MAX_ODCHYLKA_M:
                mista.append(None)
                continue
            posledni_usek = m[2]
            mista.append(m[0])

        for i in range(len(ids) - 1):
            a, b = ids[i], ids[i + 1]
            if (a, b) in useky or mista[i] is None or mista[i + 1] is None:
                continue
            if mista[i + 1] <= mista[i]:
                continue
            cast = vyrez(body, d, mista[i], mista[i + 1])
            cast = douglas_peucker(cast, TOLERANCE_M, lat0)
            # konce úseku přesně na zastávkách (navazuje na sousední úseky)
            useky[(a, b)] = cast

    print("úseků:", len(useky))
    with gzip.open(vystup, "wt", encoding="utf-8", compresslevel=9) as f:
        for (a, b), body in sorted(useky.items()):
            f.write(f"{a}\t{b}\t{zakoduj(body)}\n")
    print("velikost:", os.path.getsize(vystup), "B")


if __name__ == "__main__":
    main()
