# Plzeňský kraj — eDotace connector

## Autoritativní zdroj
https://dotace.plzensky-kraj.cz/verejnost

Portál veřejně publikuje otevřené a připravované krajské dotační tituly a na detailu uvádí podmínky, žadatele, termíny, finance, administrátory a přílohy.

## Discovery
Server-rendered HTML index. Detailní URL má stabilní tvar:
`/verejnost/dotacnititul/{numeric_id}/`

Source external identity:
`PLK-{numeric_id}`

## Normalizovaná metadata
Connector získává:
- title
- publication/application dates
- status podle explicitních application dates
- purpose/reason text
- eligible applicants text
- total allocation
- maximum requested grant
- region CZ032
- attachments

Peníze jsou v RAW fields uloženy jako integer minor units.

## Safety
- RAW-first
- GuardedHttpClient
- disappearance from index != CLOSED/CANCELLED
- application status se odvozuje pouze z explicitních termínů
- attachment download zůstává na allowlisted official hostu
- fixtures + separate live smoke

## Local refresh
`scripts/local_ingest_plzensky.py` staže oba gridy a detaily, znormalizuje je a vygeneruje `.local/plzensky-import.sql`. RAW snapshoty jsou v `.local/raw/raw/PLK/...` (6 unikátních snímků: 2 gridy + 4 detaily; k tomu JSON metadata).

Do celkové obnovy je PLK zapsaný v `scripts/local_refresh_data.mjs`. Po úspěšné generaci SQL se import aplikuje do lokálního D1 jednou transakcí přes `scripts/local_apply_import.py`. Selhání fetch/normalizace nevrátí SQL a znamená, že refresh zdroj zachová data z posledního úspěšného běhu; selhání aplikace zruší transakci a katalog zůstane nedotčený.

Normalizace drží:
- čistý název z `<title>`/discovery (ne první bannerový heading),
- explicitní termíny a odvozený stav,
- finance v minor units a lidsky čitelný `eligible_costs`,
- účel, důvod a žadatele do search textu,
- region `CZ032`, poskytovatele `Plzeňský kraj` a typ `REGIONAL`.

## Coverage
Index veřejně rozlišuje otevřené a připravované tituly. Historicky ukončené tituly nejsou primárním cílem monitoringu nových příležitostí. Detaily s chybějícími strukturovanými podmínkami zůstávají jako zdrojové záznamy a web je označí jako částečně pokryté, nikoli jako splněné podmínky.
