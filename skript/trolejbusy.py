#!/usr/bin/env python3
"""
Přepíše v GTFS trolejbusy (route_type 800 / 11) na autobusy (3).

pfaedle vede trolejbusy jen po silnicích s trolejovým vedením zakresleným v OSM
(trolley_wire), které v Brně často chybí – pak vrátí rovnou čáru. Jako autobusy je
najde po běžné silniční síti, po které trolejbusy stejně jezdí.
Mění se jen sloupec route_type v routes.txt, ostatní soubory se kopírují beze změny.
"""
import csv
import io
import os
import sys
import zipfile

cesta = sys.argv[1]
docasny = cesta + ".tmp"
zmeneno = 0

with zipfile.ZipFile(cesta) as zin, zipfile.ZipFile(docasny, "w", zipfile.ZIP_DEFLATED) as zout:
    for polozka in zin.infolist():
        data = zin.read(polozka.filename)
        if polozka.filename == "routes.txt":
            text = data.decode("utf-8-sig")
            cteni = csv.DictReader(io.StringIO(text))
            vystup = io.StringIO()
            zapis = csv.DictWriter(vystup, fieldnames=cteni.fieldnames, lineterminator="\n")
            zapis.writeheader()
            for r in cteni:
                if r.get("route_type") in ("800", "11"):
                    r["route_type"] = "3"
                    zmeneno += 1
                zapis.writerow(r)
            data = vystup.getvalue().encode("utf-8")
        zout.writestr(polozka.filename, data)

os.replace(docasny, cesta)
print("trolejbusových linek přepsáno na autobusy:", zmeneno)
