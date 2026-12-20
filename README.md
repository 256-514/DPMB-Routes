# Trasy linek IDS JMK
 
Každou noc se tu automaticky spočítají trasy linek IDS JMK po silnicích a kolejích
a zveřejní se jako soubor `trasy.txt.gz` ve vydání **trasy**. Používá je appka Odjezdy.
 
- jízdní řád: KORDIS JMK, CC BY 4.0 (data.brno.cz)
- mapa: © přispěvatelé OpenStreetMap, ODbL
- výpočet: [pfaedle](https://github.com/ad-freiburg/pfaedle) (Uni Freiburg, GPL-3.0)
 
Formát: každý řádek `zastávka_od<TAB>zastávka_do<TAB>polyline` (Google Encoded Polyline).
 
## Jízdní řád
 
Dvakrát denně se tu z jízdního řádu IDS JMK (GTFS) vyrobí malá databáze SQLite pro appku
Odjezdy a zveřejní se jako `jizdni_rad.db.gz` ve vydání **jizdni-rad** (workflow
`jizdni-rad.yml`, skript `skript/jizdni_rad.py`). Odjezdy jsou uložené jako vzory jízd
(trasa + jízdní doby) a u spoje je jen čas výjezdu – databáze má asi 7 MB místo 30 MB.
Zveřejní se jen databáze, která projde kontrolou; když se obsah nezmění, nic se nenahrává.
