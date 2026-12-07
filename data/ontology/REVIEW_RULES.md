# Pravidla revize ontologie Dotačního majáku (governance)

Tento dokument stanovuje pravidla, jakými se verzuje a prověřuje česká
dotační ontologie. Ontologie je **auditovatelná data**, nikoli ad-hoc
synonyma v kódu. Veškeré rozhodování o elibility/finance z ní vyplývající je
deterministické — není zde místo pro skrytá LLM rozhodnutí.

## 1. Základní invarianty (fail-closed)

- `official source = source of truth` — ontologie je jediným zdrojem pravdy
  pro významové rozšíření záměrů.
- `UNKNOWN != FAIL` — neznámý výraz se nevyhodnotí jako korespondující termín.
- `relevance != eligibility` — ontologie napomáhá relevantnost, nerozhoduje o
  zkušitelnosti dotačního podmínky.
- `parser failure nesmí provést destructive changes` — porucha ontologie
  nesmí zničit platná data ani skrýt selhání jako úspěch.

## 2. Verze a versioning

- Verze ontologie je určena souborem **`data/ontology/v1/VERSION`** (semver,
  např. `1.0.0`). Tento soubor je autoritativní zdroj verze.
- Každý z datových souborů (`terms.json`, `edges.json`, `synonyms.json`)
  obsahuje pole `"version"`; musí být **totožné** s obsahem `VERSION`.
- Náporu verze `1.x` vede k novému adresáři `data/ontology/v2/` — nikdy se v
  místě nerovní `1.0.0` nepřepisuje historická verze. Změny jsou immutable.
- Změna verze vyžaduje souhlasné review (viz sekce 4).

## 3. Struktura dat

- `terms.json` — seznam termínů (code, name, domain, active). `code` je
  unikátní identifikátor. `active=false` označený termín se načítá, ale
  runtime‑matcher jej ignoruje.
- `edges.json` — orientované hrany mezi termíny s relací
  (`BROADER` | `NARROWER` | `RELATED` | `PART_OF`) a `weight` ∈ (0, 1].
  `BROADER` musí být **asi ložitý (acyklický)**.
- `synonyms.json` — synonymum (term, text, type, weight, language). Klíč
  `(term, language, casefold(text))` je unikátní.
- Všechny kódy odkazované v `edges` i `synonyms` musí existovat v `terms`.

## 4. Review a schválení změn

- Každá změna ontologie (přidání/úprava/odebrání terménu, hrany či synonyma)
  musí být doprovázena **reviewed PR** a **zelenými testy**
  (`scripts/validate_ontology.py` + `tests/python/test_ontology_governance.py`
  + `scripts/ontology_impact_report.py`).
- Změna verze `1.0.0` → `1.0.1` (patch) nezvyšuje požadavek na breaking review;
  verze `1.x.0` → `1.y.0` (minor) vyžadovala dokumentovaný dopad na golden
  dataset; `2.0.0` (major) je breaking a vyžadovala ADR + kanonický review.
- Vedení `weight` a směrů hran má dopad na **deterministické rozhodování**,
  proto jejich úprava prochází jako **dopad na eligibilitu/finance** —
  vyžaduje se explicitní zdůvodnění a regression na golden datasetu.

## 5. Regression a golden dataset

- `scripts/ontology_impact_report.py` porovnává chování ontologie na
  **golden datasetu** (`data/golden/search-v1.json`): pro každé dotazy
  ověří, že se rozliší očekávané termíny a že **relevantní kandidát má
  vyšší skóre než irelevantní**. Selhání = regression, návrat kódu 1.
- Golden dataset je povinnou součástí každé recese. Nové dotazy do něj
  patří předem, ne z retrospektivy.

## 6. Provenance

- V provenance zóně (eligibility/finance) rozhodování nesmí spoléhatnout pouze
  na ontologické skóre — musí být doplněno o deterministické pravidlo a
  zdroj (kanonický dokument / podmínka). Ontologie poskytuje `source`
  (např. `CANONICAL_NAME`, `SYNONYM:EXACT`) pro každý match, který je
  zahrnovařován v explicítě vysvětlitelném výsledku.
- Každá verze ontologie je označena `VERSION` + commitem; diff verzí je
  možný reprodukovatelně reprodukovat.

## 7. Bezpečnost / soukromí a přístupnost

- Ontologie neobsahuje osobní údaje ani externí dynamické vstupy.
- Validace neprovádí žádné síťové ani LLM volání — je lokální a deterministická.
- UI/textové reprezentace termínů a synonom musí mít strojový (`code`) i
  čitelný (`name`/`text`) tvar; nezávislý na jazyce rozhraní.
