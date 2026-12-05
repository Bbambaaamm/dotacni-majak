# ADR-0001: Canonical schema a immutable versioning

## Status
Accepted

## Decision
GrantCall je stabilní identita výzvy. GrantCallVersion je immutable snapshot jejích normalizovaných podmínek. DocumentVersion je rovněž immutable. Canonical schema má explicitní verzi.

## Consequences
- změny jsou auditovatelné,
- lze reprodukovat historické vyhodnocení,
- konektory nesmějí zapisovat přímo do canonical DB,
- změny schema vyžadují migration/compatibility review.

## Oprava normalizace nad stejným RAW (#589)

Publikátor zachovává veřejné ID výzvy. Identitu zveřejněné verze tvoří výzva, SHA-256 zdrojové odpovědi a normalizovaný obsah včetně dokladů a vstupů vyhledávací projekce. Čas opakovaného načtení nevstupuje do identity obsahu. Změna termínu, textu podmínky nebo zdrojového dokladu vytváří novou verzi. Odkazy uložené v předchozích hodnoceních dál vedou k tehdejší verzi a dokladům. Ručně ověřený doklad staré verze se při opravě automaticky nepřenáší.

`grant_version_publications` uchovává normalizační vstup každé nové verze, důvod publikace, ID předchozí aktivní verze a dostupné ID zdrojového běhu. Vytvoření verze, zápis dokladů, přesun ukazatele na aktuální verzi a požadavek na obnovu vyhledávání chrání jedna transakce. Po opakování stejného běhu zůstane stejná verze. Návrat zdroje k již zpracované verzi ji může znovu aktivovat. Událost v outboxu zaznamená předchozí a obnovenou verzi.

Migrace 0033 zachovává existující ID, historické vazby a již publikovanou vyhledávací projekci. Původní normalizační vstup zůstává u těchto verzí neznámý (`LEGACY_UNKNOWN`), protože i záznam stagingu označený jako publikovaný mohl obsahovat další rozpracovanou změnu. První doložená normalizace po migraci dostane vlastní ID. Od této chvíle se shodná normalizace použije opakovaně. Do té doby lze ponechat odpovídající existující index. Chybějící či nekonzistentní index se obnoví až z doložených vstupů. Historii přepsanou před migrací nelze zpětně spolehlivě sestavit.

Historické hodnoty a původ opravy konkrétní výzvy lze přečíst tímto dotazem.

```sql
SELECT v.id, v.version_number, v.content_hash, v.submission_close_at,
       p.reason, p.previous_version_id, p.source_run_id
FROM grant_call_versions v
LEFT JOIN grant_version_publications p ON p.version_id = v.id
WHERE v.grant_call_id = ?
ORDER BY v.version_number;
```
