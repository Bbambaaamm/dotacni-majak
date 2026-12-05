# IROP 2021–2027 connector

Oficiální zdroj: Ministerstvo pro místní rozvoj / IROP.

- Listing: https://irop.gov.cz/cs/vyzvy-2021-2027
- Discovery: veřejný HTML listing včetně oficiálního „Načíst další“, doplněný odkazy z XLSX kalendáře
- Detail: veřejná stránka jednotlivé výzvy
- Autorita: OFFICIAL
- Refresh MVP: 4 h
- RAW-first: listing, XLSX, detail a dokumenty

## Detailní metadata

Adapter získává stav, druh výzvy, termíny, oprávněné žadatele, obecné informace, finanční alokaci/statistiky, aktuality/revize a připojené soubory.

## Coverage

HTML listing uvádí veřejný cíl stránkování v `span.js-more` (`data-target`, `data-count`, `data-page`). Adapter používá jen tento oficiální cíl, ukládá RAW snapshot každé stránky a končí při opakování celé poslední sady karet. Neúspěšná stránka, chybná struktura, částečný překryv nebo dosažení bezpečnostního limitu ukončí discovery chybou; první desítka se nevydává za kompletní katalog. XLSX kalendář doplňuje detailní odkazy, pokud jsou veřejně dostupné.
