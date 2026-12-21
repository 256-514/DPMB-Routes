#!/usr/bin/env python3
"""
Kontrola staženého jízdního řádu (GTFS) před použitím.

Použití: kontrola_gtfs.py gtfs.zip
  Konec 0 = jízdní řád je v pořádku (případně opravený), 1 = nepoužitelný (workflow pak vezme zálohu).

Kontroluje, že ZIP jde přečíst a obsahuje všechny potřebné soubory s daty.
Když jsou soubory v podsložce (zdroj občas mění strukturu archivu), přebalí je do kořene.
Při chybě vypíše, co v archivu skutečně je – ať je v logu hned vidět příčina.
"""
import os
import sys
import zipfile

POTREBNE = ("stops.txt", "routes.txt", "trips.txt", "stop_times.txt", "calendar.txt")
MIN_RADKU = {"trips.txt": 1000, "stop_times.txt": 10000, "stops.txt": 100}


def chyba(text, z=None):
    print(f"::warning::Stažený jízdní řád je nepoužitelný: {text}")
    if z is not None:
        print("Obsah archivu:")
        for i in z.infolist()[:50]:
            print(f"  {i.file_size:>12}  {i.filename}")
    sys.exit(1)


def main():
    cesta = sys.argv[1]
    try:
        z = zipfile.ZipFile(cesta)
        spatny = z.testzip()
    except (zipfile.BadZipFile, OSError) as e:
        chyba(f"není to platný ZIP ({e})")
    if spatny:
        chyba(f"poškozený soubor {spatny} v archivu", z)

    # jméno souboru -> cesta v archivu (soubory můžou být i v podsložce)
    soubory = {}
    for jmeno in z.namelist():
        if not jmeno.endswith("/"):
            soubory.setdefault(os.path.basename(jmeno), jmeno)

    chybi = [s for s in POTREBNE if s not in soubory]
    if chybi:
        chyba("chybí " + ", ".join(chybi), z)

    for s, minimum in MIN_RADKU.items():
        with z.open(soubory[s]) as f:
            radku = sum(1 for _ in f)
        if radku < minimum:
            chyba(f"{s} má jen {radku} řádků (čekám aspoň {minimum})", z)

    # soubory v podsložce => přebalit do kořene, ať je skripty i pfaedle najdou
    if any(cesta_v_zipu != jmeno for jmeno, cesta_v_zipu in soubory.items()):
        print("Soubory jsou v podsložce – přebaluji do kořene archivu")
        docasny = cesta + ".novy"
        with zipfile.ZipFile(docasny, "w", zipfile.ZIP_DEFLATED) as novy:
            for jmeno, cesta_v_zipu in soubory.items():
                novy.writestr(jmeno, z.read(cesta_v_zipu))
        z.close()
        os.replace(docasny, cesta)

    print("Jízdní řád je v pořádku")


if __name__ == "__main__":
    main()
