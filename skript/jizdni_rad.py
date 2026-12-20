#!/usr/bin/env python3
"""
Z jízdního řádu IDS JMK (GTFS) vyrobí malou databázi SQLite pro appku Odjezdy.

Úspora místa: místo jednoho řádku za každý odjezd každého spoje (přes milion řádků)
se ukládají VZORY JÍZD. Vzor = posloupnost zastávek s časovými rozestupy od výjezdu
spoje. Spoje se stejným vzorem (stejná trasa, stejné jízdní doby) ho sdílejí a u spoje
se ukládá jen čas výjezdu: odjezd ze zastávky = výjezd spoje + posun ve vzoru.

Vzory a seznamy vzorů u zastávek jsou uložené jako krátká binární data (varint),
což je zhruba 3× méně místa než tabulka s řádkem pro každou zastávku.

  vzory.data  = pro každou zastávku vzoru v pořadí jízdy: uzel, sloupek, posun, nástup (0/1)
  uzly.data   = pro každou zastávku vzoru v uzlu, kde se dá nastoupit: vzor, pořadí, sloupek, posun
  (vše varint; posun v jednotkách meta.jednotka sekund od výjezdu spoje)

Použití: jizdni_rad.py gtfs.zip vystup.db [YYYYMMDD]
  YYYYMMDD = „dnes“ (výchozí: dnešek v Praze); spoje, které od včerejška už nejedou, se vynechají.
"""
import csv
import datetime as dt
import io
import re
import sqlite3
import sys
import unicodedata
import zipfile
from zoneinfo import ZoneInfo

FORMAT = 1  # verze formátu databáze; appka odmítne neznámý formát

RE_UZEL = re.compile(r"^U(\d+)")
RE_SPOJ = re.compile(r"trip_id:\s*(\S+)/(\d+)\s*=\s*(\d+)")


def uzel(stop_id):
    m = RE_UZEL.match(stop_id)
    return int(m.group(1)) if m else -1


def sloupek(stop_id):
    i = stop_id.rfind("Z")
    if i < 0:
        return 0
    try:
        return int(stop_id[i + 1:])
    except ValueError:
        return 0


def cas(t):
    p = t.strip().split(":")
    return int(p[0]) * 3600 + int(p[1]) * 60 + (int(p[2]) if len(p) > 2 else 0)


def barva(hexa, vychozi):
    h = (hexa or "").strip().lstrip("#")
    if len(h) != 6:
        return vychozi
    try:
        return 0xFF000000 | int(h, 16)
    except ValueError:
        return vychozi


def varint(b, x):
    """Číslo >= 0 jako varint (7 bitů na bajt, nejvyšší bit = pokračuje)."""
    while True:
        bajt = x & 0x7F
        x >>= 7
        if x:
            b.append(bajt | 0x80)
        else:
            b.append(bajt)
            return


def bez_diakritiky(s):
    # stejně jako v appce: NFD, bez diakritických znamének, malými písmeny
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn").lower()


def cti(z, nazev):
    with z.open(nazev) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def int_nebo(s, vychozi=None):
    try:
        return int(s)
    except (TypeError, ValueError):
        return vychozi


def main():
    zdroj, cil = sys.argv[1], sys.argv[2]
    dnes = (dt.datetime.strptime(sys.argv[3], "%Y%m%d").date() if len(sys.argv) > 3
            else dt.datetime.now(ZoneInfo("Europe/Prague")).date())
    od_dne = int((dnes - dt.timedelta(days=1)).strftime("%Y%m%d"))  # včera (spoje po půlnoci)

    z = zipfile.ZipFile(zdroj)

    # ---------- kalendář: které služby ještě někdy pojedou ----------
    sluzby = {}  # service_id -> číslo

    def sluzba(sid):
        return sluzby.setdefault(sid, len(sluzby) + 1)

    kalendar = []
    for r in cti(z, "calendar.txt"):
        dny = "".join(r[d] for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))
        kalendar.append((r["service_id"], dny, int(r["start_date"]), int(r["end_date"])))
    vyjimky = [(r["service_id"], int(r["date"]), int(r["exception_type"])) for r in cti(z, "calendar_dates.txt")]

    def dny_sluzby():
        """service_id -> množina dnů (od včerejška), kdy služba jede."""
        vysledek = {}
        for sid, dny, od, do in kalendar:
            d = dt.datetime.strptime(str(max(od, od_dne)), "%Y%m%d").date()
            konec = dt.datetime.strptime(str(do), "%Y%m%d").date()
            while d <= konec:
                if dny[d.weekday()] == "1":
                    vysledek.setdefault(sid, set()).add(int(d.strftime("%Y%m%d")))
                d += dt.timedelta(days=1)
        for sid, d, typ in vyjimky:
            if d < od_dne:
                continue
            if typ == 1:
                vysledek.setdefault(sid, set()).add(d)
            else:
                vysledek.get(sid, set()).discard(d)
        return vysledek

    jede = {sid for sid, dny in dny_sluzby().items() if dny}

    # ---------- linky ----------
    linky = {}  # route_id -> číslo
    radky_linek = []
    for r in cti(z, "routes.txt"):
        rid = r["route_id"]
        linky[rid] = len(linky) + 1
        radky_linek.append((linky[rid], rid, r["route_short_name"], int_nebo(r.get("route_type"), 3),
                            barva(r.get("route_color"), 0xFF2C82C8), barva(r.get("route_text_color"), 0xFFFFFFFF)))

    # ---------- spoje ----------
    cile = {}  # text cíle -> číslo
    spoje = {}  # trip_id -> [linka, služba, cíl, bezbariérový]
    for r in cti(z, "trips.txt"):
        tid = int_nebo(r["trip_id"])
        if tid is None or r["service_id"] not in jede:
            continue
        spoje[tid] = [linky.get(r["route_id"], 0), sluzba(r["service_id"]),
                      cile.setdefault(r["trip_headsign"], len(cile) + 1),
                      int_nebo(r.get("wheelchair_accessible"), 0)]

    # párování s živými daty: "linka/číslo spoje" -> trip_id
    cisla = {}
    if "api.txt" in z.namelist():
        with z.open("api.txt") as f:
            for radek in io.TextIOWrapper(f, encoding="utf-8"):
                m = RE_SPOJ.search(radek)
                if m and int(m.group(3)) in spoje:
                    cisla[int(m.group(3))] = (m.group(1), int(m.group(2)))

    # ---------- zastávky spojů -> vzory jízd ----------
    zastavky = {}  # trip_id -> [(pořadí, uzel, sloupek, odjezd, nástup)]
    for r in cti(z, "stop_times.txt"):
        tid = int_nebo(r["trip_id"])
        if tid not in spoje:
            continue
        sid = r["stop_id"]
        zastavky.setdefault(tid, []).append(
            (int_nebo(r.get("stop_sequence"), 0), uzel(sid), sloupek(sid), cas(r["departure_time"]),
             r.get("pickup_type") != "1"))

    vzory = {}  # klíč vzoru -> číslo
    radky_spoju = []
    for tid in sorted(zastavky):
        z_spoje = sorted(zastavky[tid], key=lambda x: x[0])
        start = z_spoje[0][3]
        posledni = len(z_spoje) - 1
        # nástup = dá se nastoupit (ne konečná, ne zastávka jen pro výstup)
        klic = tuple((u, s, d - start, 1 if (n and i != posledni) else 0)
                     for i, (_, u, s, d, n) in enumerate(z_spoje))
        vzor = vzory.setdefault(klic, len(vzory) + 1)
        linka, sl, cil_id, bezb = spoje[tid]
        lc, cs = cisla.get(tid, (None, None))
        radky_spoju.append((tid, vzor, start, linka, sl, cil_id, bezb, lc, cs))

    # ---------- zápis ----------
    db = sqlite3.connect(cil)
    db.execute("PRAGMA page_size = 4096")
    db.execute("PRAGMA journal_mode = OFF")
    db.executescript("""
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID;
        CREATE TABLE stops(stop_id TEXT PRIMARY KEY, node INTEGER, name TEXT, norm TEXT, lat REAL, lon REAL, zona TEXT);
        CREATE TABLE routes(id INTEGER PRIMARY KEY, route_id TEXT, short TEXT, typ INTEGER, color INTEGER, text_color INTEGER);
        CREATE TABLE cile(id INTEGER PRIMARY KEY, text TEXT);
        CREATE TABLE calendar(service INTEGER, dny TEXT, od_d INTEGER, do_d INTEGER);
        CREATE TABLE calendar_dates(service INTEGER, d INTEGER, typ INTEGER);
        CREATE TABLE vzory(vzor INTEGER PRIMARY KEY, data BLOB);
        CREATE TABLE uzly(node INTEGER PRIMARY KEY, data BLOB);
        CREATE TABLE trips(trip_id INTEGER PRIMARY KEY, vzor INTEGER, start INTEGER, route INTEGER, service INTEGER,
                           cil INTEGER, wheelchair INTEGER, linka TEXT, spoj INTEGER);
    """)
    db.execute("BEGIN")
    for r in cti(z, "stops.txt"):
        if (r.get("location_type") or "0") not in ("", "0"):
            continue
        sid, jmeno = r["stop_id"], r["stop_name"]
        try:
            lat, lon = float(r["stop_lat"]), float(r["stop_lon"])
        except ValueError:
            lat = lon = 0.0
        db.execute("INSERT OR REPLACE INTO stops VALUES (?,?,?,?,?,?,?)",
                   (sid, uzel(sid), jmeno, bez_diakritiky(jmeno), lat, lon, r.get("zone_id") or ""))
    db.executemany("INSERT INTO routes VALUES (?,?,?,?,?,?)", radky_linek)
    db.executemany("INSERT INTO cile VALUES (?,?)", [(i, t) for t, i in cile.items()])
    db.executemany("INSERT INTO calendar VALUES (?,?,?,?)",
                   [(sluzby[s], dny, od, do) for s, dny, od, do in kalendar if s in sluzby])
    db.executemany("INSERT INTO calendar_dates VALUES (?,?,?)",
                   [(sluzby[s], d, typ) for s, d, typ in vyjimky if s in sluzby and d >= od_dne])
    # posuny v minutách, když jsou všechny časy na celé minuty (1 bajt místo 2)
    jednotka = 60 if all(p % 60 == 0 for klic in vzory for (_, _, p, _) in klic) else 1
    data_uzlu = {}
    radky_vzoru = []
    for klic, v in vzory.items():
        b = bytearray()
        for i, (u, s, p, n) in enumerate(klic):
            varint(b, u); varint(b, s); varint(b, p // jednotka); b.append(n)
            if n:
                d = data_uzlu.setdefault(u, bytearray())
                varint(d, v); varint(d, i + 1); varint(d, s); varint(d, p // jednotka)
        radky_vzoru.append((v, bytes(b)))
    db.executemany("INSERT INTO vzory VALUES (?,?)", radky_vzoru)
    db.executemany("INSERT INTO uzly VALUES (?,?)", [(u, bytes(d)) for u, d in sorted(data_uzlu.items())])
    db.executemany("INSERT INTO trips VALUES (?,?,?,?,?,?,?,?,?)", radky_spoju)

    plati_do = db.execute("SELECT MAX(do_d) FROM calendar").fetchone()[0]
    db.executemany("INSERT INTO meta VALUES (?,?)", [
        ("format", str(FORMAT)),
        ("den", str(int(dnes.strftime("%Y%m%d")))),  # obsah se mění jen s jízdním řádem a dnem
        ("plati_do", str(plati_do)),
        ("spoju", str(len(radky_spoju))),
        ("jednotka", str(jednotka)),
    ])
    db.executescript("""
        CREATE INDEX ix_stops_norm ON stops(norm);
        CREATE INDEX ix_stops_name ON stops(name);
        CREATE INDEX ix_stops_node ON stops(node);
        CREATE INDEX ix_trips_vzor ON trips(vzor, start);
        CREATE INDEX ix_trips_spoj ON trips(linka, spoj);
        CREATE INDEX ix_cd ON calendar_dates(d);
    """)
    db.commit()
    db.execute("ANALYZE")
    db.commit()
    db.execute("VACUUM")
    db.close()

    print(f"Spojů: {len(radky_spoju)}, vzorů: {len(vzory)}, "
          f"řádků vzorů: {sum(len(k) for k in vzory)}, cílů: {len(cile)}, platí do: {plati_do}")


if __name__ == "__main__":
    main()
