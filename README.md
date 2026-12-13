# Trasy linek IDS JMK

Každou noc se tu automaticky spočítají trasy linek IDS JMK po silnicích a kolejích
a zveřejní se jako soubor `trasy.txt.gz` ve vydání **trasy**. Používá je appka Odjezdy.

- jízdní řád: KORDIS JMK, CC BY 4.0 (data.brno.cz)
- mapa: © přispěvatelé OpenStreetMap, ODbL
- výpočet: [pfaedle](https://github.com/ad-freiburg/pfaedle) (Uni Freiburg, GPL-3.0)

Formát: každý řádek `zastávka_od<TAB>zastávka_do<TAB>polyline` (Google Encoded Polyline).
