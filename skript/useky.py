#!/usr/bin/env python3
"""
Rozřeže trasy spočítané nástrojem pfaedle na úseky mezi sousedními zastávkami.

Vstup:  složka (nebo .zip) s GTFS z pfaedle (trips, stop_times, shapes, stops, routes)
Výstup: trasy.txt.gz      – řádky "<stop_id od>\t<stop_id do>\t<polyline>" (Google Encoded Polyline)
        kontrola.geojson  – chybějící a podezřele rovné úseky (pro kontrolu na geojson.io)
        souhrn v $GITHUB_STEP_SUMMARY (když běží v GitHub Actions)

Postup:
 1. Místo zastávky na trase: přednostně shape_dist_traveled, které zapisuje pfaedle (přesné).
    Když chybí, hledá se: zastávka musí ležet za předchozí; bere se první místo, kde trasa
    vede těsně kolem (≤ 40 m), teprve pak nejbližší místo do 150 m.
 2. Každý úsek mezi dvěma zastávkami projíždí víc spojů => sesbírají se kandidáti a vybere se
    ten s nejobvyklejší (střední) délkou; přímka jen tehdy, když nic lepšího není.
Používá jen standardní knihovnu Pythonu.
"""
import csv
import gzip
import io
import json
import math
import os
import sys
import zipfile
from collections import defaultdict

TOLERANCE_M = 2.0        # zjednodušení čáry (Douglas–Peucker)
TESNE_M = 40.0           # trasa vede „přímo kolem“ zastávky
MAX_ODCHYLKA_M = 150.0   # dál než tohle => zastávka na trase není
MAX_KANDIDATU = 7        # kolik variant úseku si pamatujeme
PRIMKA_OD_M = 250.0      # dvoubodový úsek delší než tohle je podezřele rovný


class Gtfs:
    def __init__(self, cesta):
        self.zip = zipfile.ZipFile(cesta) if cesta.endswith(".zip") else None
        self.cesta = cesta

    def ma(self, jmeno):
        if self.zip:
            return jmeno in self.zip.namelist()
        return os.path.exists(os.path.join(self.cesta, jmeno))

    def cti(self, jmeno):
        if self.zip:
            f = io.TextIOWrapper(self.zip.open(jmeno), encoding="utf-8-sig")
        else:
            f = open(os.path.join(self.cesta, jmeno), encoding="utf-8-sig")
        return csv.DictReader(f)


def xy(lat, lon, lat0):
    return lon * 111320.0 * math.cos(math.radians(lat0)), lat * 111320.0


def vzdalenost(a, b):
    lat0 = a[0]
    ax, ay = xy(a[0], a[1], lat0)
    bx, by = xy(b[0], b[1], lat0)
    return math.hypot(ax - bx, ay - by)


def delka(body):
    return sum(vzdalenost(body[i], body[i + 1]) for i in range(len(body) - 1))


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


def kumulativne(body, lat0):
    d = [0.0]
    p = [xy(a, b, lat0) for a, b in body]
    for i in range(1, len(p)):
        d.append(d[-1] + math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]))
    return d, p


def promitni(p, d, bod, od_s):
    """
    Místo zastávky na trase za vzdáleností od_s: (vzdálenost podél trasy, odchylka) nebo None.
    1) první místo, kde trasa vede těsně kolem (lokální minimum ≤ TESNE_M),
    2) jinak nejbližší místo do MAX_ODCHYLKA_M.
    """
    px, py = bod
    nej = None
    tesne = None
    for i in range(len(p) - 1):
        if d[i + 1] < od_s:
            continue
        ax, ay = p[i]
        bx, by = p[i + 1]
        dx, dy = bx - ax, by - ay
        dd = dx * dx + dy * dy
        t = 0.0 if dd == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / dd))
        s = d[i] + t * (d[i + 1] - d[i])
        if s < od_s:
            continue
        o = math.hypot(ax + t * dx - px, ay + t * dy - py)
        if nej is None or o < nej[1]:
            nej = (s, o)
        if o <= TESNE_M:
            if tesne is None or o < tesne[1]:
                tesne = (s, o)
        elif tesne is not None:
            return tesne          # trasa se od zastávky zase vzdálila => první průjezd kolem
    if tesne is not None:
        return tesne
    if nej is not None and nej[1] <= MAX_ODCHYLKA_M:
        return nej
    return None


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


def vyber_kandidata(kandidati):
    """Nejobvyklejší varianta úseku; přímka jen když nic lepšího není."""
    lepsi = [k for k in kandidati if len(k[1]) > 2]
    vyber = lepsi if lepsi else kandidati
    vyber = sorted(vyber, key=lambda k: k[0])
    return vyber[len(vyber) // 2][1]


def main():
    vstup = sys.argv[1]
    vystup = sys.argv[2]
    kontrola = sys.argv[3] if len(sys.argv) > 3 else "kontrola.geojson"
    g = Gtfs(vstup)

    zastavky = {}
    nazvy = {}
    for r in g.cti("stops.txt"):
        if r.get("stop_lat"):
            zastavky[r["stop_id"]] = (float(r["stop_lat"]), float(r["stop_lon"]))
            nazvy[r["stop_id"]] = r.get("stop_name", "")

    linky_tras = {}
    if g.ma("routes.txt"):
        linky_tras = {r["route_id"]: r.get("route_short_name", "") for r in g.cti("routes.txt")}

    # tvary (i se vzdálenostmi od pfaedle, pokud jsou)
    tvary = defaultdict(list)
    ma_dist_tvaru = True
    for r in g.cti("shapes.txt"):
        sd = r.get("shape_dist_traveled", "")
        if sd == "":
            ma_dist_tvaru = False
        tvary[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]),
                                     float(r["shape_pt_lon"]), float(sd) if sd else 0.0))
    for k in tvary:
        tvary[k].sort()
    print("tvarů:", len(tvary), "| vzdálenosti v shapes.txt:", "ano" if ma_dist_tvaru else "ne")

    trip_tvar = {}
    trip_linka = {}
    for r in g.cti("trips.txt"):
        trip_tvar[r["trip_id"]] = r.get("shape_id", "")
        trip_linka[r["trip_id"]] = linky_tras.get(r.get("route_id", ""), "")

    spoje = defaultdict(list)
    dist_zastavek = 0
    for r in g.cti("stop_times.txt"):
        sd = r.get("shape_dist_traveled", "")
        if sd != "":
            dist_zastavek += 1
        spoje[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], float(sd) if sd else None))
    pouzit_dist = ma_dist_tvaru and dist_zastavek > 0
    print("vzdálenosti zastávek od pfaedle:", "ano – použiji je" if pouzit_dist else "ne – dohledám místa sám")

    kandidati = defaultdict(list)          # (a, b) -> [(délka, body)]
    linky_useku = defaultdict(set)         # (a, b) -> {linky}
    hotove = set()
    for trip, l in spoje.items():
        l.sort()
        ids = [s for _, s, _ in l]
        linka = trip_linka.get(trip, "")
        for a, b in zip(ids, ids[1:]):
            linky_useku[(a, b)].add(linka)

        tvar = trip_tvar.get(trip)
        if not tvar or tvar not in tvary or len(tvary[tvar]) < 2:
            continue
        klic = (tvar, tuple(ids))
        if klic in hotove:
            continue
        hotove.add(klic)
        if all(len(kandidati[(a, b)]) >= MAX_KANDIDATU for a, b in zip(ids, ids[1:])):
            continue

        radky = tvary[tvar]
        body = [(a, b) for _, a, b, _ in radky]
        lat0 = body[0][0]
        d_vlastni, p = kumulativne(body, lat0)

        mista = []
        if pouzit_dist and all(sd is not None for _, _, sd in l):
            # pfaedle: vzdálenost podél tvaru => přepočet na naše metry (lineárně mezi body)
            d_pf = [x for _, _, _, x in radky]
            for _, _, sd in l:
                if sd <= d_pf[0]:
                    mista.append(0.0)
                    continue
                if sd >= d_pf[-1]:
                    mista.append(d_vlastni[-1])
                    continue
                lo, hi = 0, len(d_pf) - 1
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    if d_pf[mid] <= sd:
                        lo = mid
                    else:
                        hi = mid
                u = d_pf[hi] - d_pf[lo]
                t = 0 if u == 0 else (sd - d_pf[lo]) / u
                mista.append(d_vlastni[lo] + t * (d_vlastni[hi] - d_vlastni[lo]))
        else:
            posledni = 0.0
            for sid in ids:
                z = zastavky.get(sid)
                m = promitni(p, d_vlastni, xy(z[0], z[1], lat0), posledni) if z else None
                if m is None:
                    mista.append(None)
                    continue
                posledni = m[0]
                mista.append(m[0])

        for i in range(len(ids) - 1):
            a, b = ids[i], ids[i + 1]
            if len(kandidati[(a, b)]) >= MAX_KANDIDATU:
                continue
            if mista[i] is None or mista[i + 1] is None or mista[i + 1] <= mista[i]:
                continue
            cast = douglas_peucker(vyrez(body, d_vlastni, mista[i], mista[i + 1]), TOLERANCE_M, lat0)
            kandidati[(a, b)].append((delka(cast), cast))

    useky = {k: vyber_kandidata(v) for k, v in kandidati.items() if v}

    # ---------- kontrola ----------
    prvky = []
    podle_linky = defaultdict(lambda: [0, 0, 0])   # linka -> [úseků, chybí, rovných]
    chybi = rovne = 0
    for (a, b), linky in linky_useku.items():
        if a not in zastavky or b not in zastavky:
            continue
        vzdusne = vzdalenost(zastavky[a], zastavky[b])
        stav = None
        if (a, b) not in useky:
            stav = "chybí"
            chybi += 1
        elif len(useky[(a, b)]) <= 2 and vzdusne > PRIMKA_OD_M:
            stav = "rovný"
            rovne += 1
        for ln in linky:
            podle_linky[ln][0] += 1
            if stav == "chybí":
                podle_linky[ln][1] += 1
            elif stav == "rovný":
                podle_linky[ln][2] += 1
        if stav:
            prvky.append({
                "type": "Feature",
                "properties": {
                    "stav": stav,
                    "linky": ", ".join(sorted(x for x in linky if x)),
                    "od": f"{nazvy.get(a, '')} ({a})",
                    "do": f"{nazvy.get(b, '')} ({b})",
                    "vzdusne_m": round(vzdusne),
                    "stroke": "#ff3b30" if stav == "chybí" else "#ffcc00",
                },
                "geometry": {"type": "LineString", "coordinates": [
                    [zastavky[a][1], zastavky[a][0]], [zastavky[b][1], zastavky[b][0]]]},
            })
    with open(kontrola, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": prvky}, f, ensure_ascii=False)

    with gzip.open(vystup, "wt", encoding="utf-8", compresslevel=9) as f:
        for (a, b), body in sorted(useky.items()):
            f.write(f"{a}\t{b}\t{zakoduj(body)}\n")

    celkem = len(linky_useku)
    souhrn = [
        "## Trasy linek – kontrola",
        "",
        f"- úseků v jízdním řádu: **{celkem}**",
        f"- spočítaných úseků: **{len(useky)}**",
        f"- chybí (appka nakreslí rovně): **{chybi}**",
        f"- podezřele rovné (přes {int(PRIMKA_OD_M)} m jen přímka; část jsou opravdu rovné ulice): **{rovne}**",
        f"- vzdálenosti zastávek od pfaedle: **{'ano' if pouzit_dist else 'ne'}**",
        f"- velikost souboru: **{os.path.getsize(vystup) // 1024} kB**",
        "",
        "| linka | úseků | chybí | rovné |",
        "|---|---:|---:|---:|",
    ]
    nejhorsi = sorted(podle_linky.items(), key=lambda kv: -(kv[1][1] + kv[1][2]))
    for ln, (n, ch, ro) in nejhorsi[:25]:
        if ch + ro == 0:
            break
        souhrn.append(f"| {ln or '?'} | {n} | {ch} | {ro} |")
    text = "\n".join(souhrn)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
