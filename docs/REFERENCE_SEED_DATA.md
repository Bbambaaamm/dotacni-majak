# Reference seed data a enum registry

Issue: **#227** — *M1 · Reference seed data a enum registry*
Fáze: **M1**, Priority: **P1**, Area: **data**.

Cíl: spravovat referenční (enum) data **verzovaně a reprodukovatelně** a
poskytnout je jako určitý zdroj pravdy (registry) pro kanonický model i pro
běh ingestionu.

## Základní invarianty

- `official source = source of truth`, `UNKNOWN != FAIL`, `relevance != eligibility`,
  `parser failure nesmí provádět destruktivní změny` — viz `ARCHITECTURE.md`.
- Seed je **deterministický a idempotentní**: stejný vstup vždycky produkuje
  stejný stav DB (dokonce i `sha256` snapshotu se nezmění).
- Seed **nemění kanonické kontrakty retroaktivně** — jen naplní existující
  referenční tabulky a přidá `reference` registry jako *code-level* zrcadlo
  existujících `CHECK` constraintů.
- Nevzniká žádná placená služba ani auto-pay.

## Co #227 doručuje (tento slice)

1. **Referenční seed data pro `applicant_types`** — nová migrace
   `migrations/0028_seed_reference_data.sql` naplní kanonskou tabulku
   `applicant_types` (vytvořenou v `0023_geography_applicant_rules.sql`).
   - `INSERT OR IGNORE` → idempotentní, bezpečné pro znovuaplicování včetně
     `migrated_connection()` v testech a `dev:db:migrate` lokálně i v D1.
   - Řádky jsou vloženy **rodičem před potomkem**, takže `parent_id -> id`
     (ON DELETE RESTRICT) platí i v rámci jednoho statementu; při případném
     porušení `INSERT OR IGNORE` selže „fail-closed“ (osamocené dítě se
     přeskočí, nikdy ne zapíše).
   - Uzavírá závislost zaznamenanou v `migrations/README.md`:
     `applicant_type_id` je *"additive and nullable until seed data/mapping (#227)
     is available"* → seed nyní existuje.

2. **Enum registry (code-level)** — modul
   `pipelines/ingestion/src/dotacni_majak_ingestion/reference/__init__.py`
   (čistě stdlib, bez volitelných závislostí):
   - `REFERENCE_DATA_VERSION` (`"1.0.0"`) — verze referenčního datového souboru.
   - `APPLICANT_TYPE_CODES` — kódy semencované v migraci `0028`.
   - `FUNDING_INSTRUMENT_TYPES`, `GRANT_CALL_STATUSES`,
     `GRANT_REQUIREMENT_TYPES`, `GRANT_REQUIREMENT_NECESSITIES` — hodnoty
     odpovídající `CHECK` constraintům v migracích `0014`, `0001`, `0003`.
   - `BASE_ONTOLOGY_TERMS` — základní "kotvy" pro budoucí tabulku
     `ontology_terms` (viz `DATA_MODEL.md`); plná ontologie se plní oficiálními
     zdroji zvlášť.
   - `reference_data_fingerprint()` — deterministický `sha256` přes celý registry.
   - Registry **neupravují canonical DB kontrakty** (nejsou reference tabulky).
     Slouží k validaci scrapovaných hodnot a jsou viaženy k DB through testy.

   Registry je *code-level* doplněk, ne náhrada za `CHECK` constraint. Pro
   hodnoty, které nejsou v registry, se použíná `UNKNOWN` a rozhodování
   necháváme eligibilní finanční vrstvě (nikdy ne `FAIL` implicitně).

## Provenance (provázání)

- Každý semenitý řádek `applicant_types` je určen v migraci `0028` — migrace
  je imunní auditní stopa (číslo, git hash, autor).
- `REFERENCE_DATA_VERSION` a `reference_data_fingerprint()` umožňují v logech
  a migracích odhalit posunutí referenčních hodnot.
- `tests/python/test_reference_seed.py` assertuje **registry ↔ DB ↔ seed
  data** synchron.

## Testy

`python3 -m unittest tests.python.test_reference_seed` (plus `test_migrations`
jako regressní kontrola). Testy jsou deterministické a nepracují s živým webem:

- `test_applicant_types_are_seeded` / `test_seed_hierarchy_is_valid` — data jsou
  naplněna, hierarchie je konzistentní (rodičovské reference, žádné cykly,
  kódy odpovídají `^[A-Z][A-Z0-9_]*$`).
- `test_seed_is_deterministic` / `test_seed_is_idempotent` — reprodukovatelnost a
  bezpečné znovuaplicování.
- `test_seeded_rows_conform_to_canonical_schema` — každý řádek má formu
  platného `ApplicantType` dle `schemas/v1/applicant-type.schema.json`.
- `test_enum_registry_matches_*` — registry odpovídá `CHECK` constraintům v
  migracích `0001`, `0014`, `0003`.
- `test_invalid_applicant_type_codes_rejected` / `test_self_parent_rejected` /
  `test_unknown_parent_rejected` — `UNKNOWN`/chybové vstupy se DB
  **fail-closed** (CHECK + FK odmítají).

## Postup pro přidání nebo změnu referenčních hodnot

1. Otevřít issue a ADR, pokud se mění canonical kontrakt.
2. Přidat hodnotu do příslušné migrace (`00NN`) a/nebo registry
   (`reference/__init__.py`).
3. Přidat/odpovídající test do `test_reference_seed.py`.
4. `npm run test:schema` a `python3 -m unittest tests/python/test_reference_seed
   tests.python.test_migrations` musí být zelené.

## Následné kroky (zbytkový scope #227 — pro další slice)

- Připojit registry k normalizační vrstvě (`normalization.py`) — nahradit
  natvrdo napsané enumy konstantami z registry.
- (Volitelně) TS-registry pro API/UI v `packages/canonical-schema` nebo
  `apps/api`.
- Variantní `ontology_terms` tabulka a seed (zatím pouze `BASE_ONTOLOGY_TERMS`).
