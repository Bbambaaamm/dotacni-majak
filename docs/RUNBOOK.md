# Production runbook

Issue: #41

Tento runbook je provozní podklad pro staging/production candidate. Neznamená,
že v1.0 gate již prošel.

## 1. První triage

Při incidentu nejdřív určete dopad:

- **SEV-1** — únik/změna citlivých dat, nesprávná autorizace, hromadná destrukce
  canonical dat, falešné kritické dotační tvrzení s širokým dopadem.
- **SEV-2** — hlavní search/workspace/API nefunguje, zdrojové pokrytí je významně
  omezené, ale integrita posledních ověřených dat zůstává.
- **SEV-3** — dílčí zdroj/funkce omezená, existuje bezpečný fallback.

Priorita je integrita a bezpečnost, ne dostupnost za každou cenu.

## 2. Zdroj/parser incident

Pokud se zlomí connector, parser nebo source page:

1. označit zdroj DEGRADED/UNAVAILABLE,
2. ponechat last-known-good canonical data,
3. zablokovat destructive reconciliation,
4. zkontrolovat RAW snapshot a SourceRun quality violations,
5. pokud gate degraduje kvůli collapsed records, ověřit rolling baseline: je to bootstrap (příliš málo stejných-adapterových-verze běhů, is_bootstrapped = 1, stav UNKNOWN a bez úprav) nebo se skutečně klesl record count — v případě bootstrapu deadline, ne opravu parseru.
5. opravit parser na fixture/regression testu,
6. teprve potom reprocessnout RAW,
7. Source Health vrátit na HEALTHY až po úspěšném ověření.

Zmizení záznamu ze zdroje není důkaz CLOSED/CANCELLED.

## 3. Chybné canonical údaje

1. zastavit publikaci navazujících notifications/reindex eventů, pokud mohou šířit chybu,
2. identifikovat GrantCallVersion + provenance,
3. nepřepisovat historický immutable snapshot,
4. publikovat novou opravenou verzi s audit trail,
5. vyvolat change/watch reevaluation,
6. pokud chybná informace mohla ovlivnit uživatele, připravit incident notice.

## 4. API / Worker incident

Kontrola:
- `/health`
- `/ready`
- release SHA
- D1 binding/read
- poslední deployment/version

Při `503 API_OVERLOADED` hledejte ve sbíraných Worker logách událost
`api_admission_overload`. `lane=ordinary` znamená zaplnění 16 běžných slotů
v jednom izolátu; `lane=ready` zaplnění 2 samostatných slotů D1 readiness.
`occupancy` je obsazení při odmítnutí a `cap` limit stejného izolátu.
Událost se zapíše nejvýše jednou za minutu na izolát a lane při odmítnutí,
ne při běžném přijetí ani při jiných `503` (například selhání D1 readiness).
`rejectedSinceLast` sdružuje odmítnutí od posledního úspěšného volání loggeru
v daném izolátu; není to globální čítač. Platformní invocation log může obsahovat
URL a query, i když vlastní payload této události žádná vstupní data neobsahuje.
Počet viditelných záznamů závisí na konfiguraci a dostupnosti sběru Worker logů;
bez sběru nebo při vzorkování nemusí být vidět. Nejde o přesný agregovaný či
distribuovaný čítač napříč izoláty a samotné záznamy neurčují počet klientů.

Rollback Workeru používejte podle `docs/DEPLOYMENT_CLOUDFLARE.md`.

Rollback Workeru **nevrací D1/R2/Vectorize data**. Nikdy tedy neprovádět rollback
kódu přes nekompatibilní DB migration bez recovery plánu.

## 5. D1 recovery

Před destruktivním zásahem:
- exportovat aktuální stav,
- zaznamenat release SHA + migration level,
- ověřit scope poškození,
- preferovat forward-fix migration před ručním přepisem.

Release gate vyžaduje samostatný tabletop/restore rehearsal s konkrétní evidencí.
Secrets ani produkční dumpy se necommitují do repozitáře.

## 6. R2 RAW recovery

RAW snapshoty jsou immutable/content-addressed. Při poškození downstream dat:
- ověřit SHA-256,
- znovu spustit parser/extractor nad existujícím RAW,
- nestahovat stejný externí obsah bez potřeby.

Chybějící/poškozený RAW u kritického zdroje je data-quality incident.

## 7. Vector/Search incident

Vectorize není source of truth.

Při výpadku nebo vyčerpání budgetu:
- vypnout semantic retrieval,
- použít FTS + ontology + structured filters,
- canonical data a eligibility zůstávají funkční,
- veřejně nekomunikovat relevance jako eligibility.

Index lze znovu vystavět z canonical SearchProfile.

## 8. Outbox / notification incident

Outbox je at-least-once:
- FAILED/PENDING eventy lze retry,
- handler musí být idempotentní,
- dedupe_key zabraňuje duplicitnímu logickému eventu.

Před hromadným replay notifications nejdřív ověřit, že původní příčina byla
opravena a že replay neposílá zastaralé informace.

## 9. Share/owner capability incident

Při podezření na kompromitaci:
- revokovat/rotovat owner capability konkrétního projektu,
- revokovat relevantní share links,
- raw tokeny nikdy nelogovat,
- neodhalovat existenci projektu podle invalid tokenu.

Share link je read-only; jakýkoli write přes share token je SEV-1.

## 10. Free-tier / cost incident

Nikdy nezapínat placený tarif automaticky.

Při překročení budget threshold:
1. cache/batch/index optimalizace,
2. nižší refresh cadence neurgentních zdrojů,
3. semantic fallback,
4. dočasné omezení náročné vedlejší funkce,
5. transparentní status, pokud je uživatelský dopad.

## 11. Security incident

- omezit/odstavit zasaženou cestu,
- zachovat potřebné audit logy bez raw secrets,
- rotovat secrets/capabilities podle scope,
- nevkládat exploit detail do veřejného issue před opravou,
- po fixu přidat regression test,
- provést incident review.

Preventivní kontrola integrity konfigurace/secrets: CI gate `python3 scripts/check_no_tracked_secrets.py` (fail-closed, exit != 0 při porušení) ověřuje, že žádný `.dev.vars` / `.env*` soubor není v revizi a že `.gitignore` pokrývá lokální secret soubory; šablona `.dev.vars.example` (v `apps/api/`) dokumentuje lokální proměnné; lokální `.dev.vars` je v `.gitignore` a nikdy v revizi. Pokud se secret dostane do revize: `git rm --cached <soubor>`, přidat do `.gitignore`, rotovat expirující secret a zachovat audit bez raw hodnoty. Detailní postup a fail-closed definice viz `docs/DEPLOYMENT_CLOUDFLARE.md` (sekce Credentials a Secrets & rotace).

## 12. Release rollback checklist

- [ ] určit poslední známou dobrou Worker verzi
- [ ] ověřit DB migration kompatibilitu
- [ ] rollback/upload/deploy podle Cloudflare postupu
- [ ] ověřit /health a /ready
- [ ] smoke test search + detail + source
- [ ] ověřit project/share autorizaci
- [ ] ověřit Source Health
- [ ] zaznamenat incident/release SHA

## 13. Recovery tabletop před v1.0

Bez produkčních dat/secrets simulovat minimálně:
- rozbitý parser → last-known-good,
- chybný release Workeru → rollback,
- výpadek Vectorize → FTS fallback,
- failed outbox event → safe retry,
- kompromitovaný share link → revoke,
- DB restore/export scénář.

Každý scénář musí mít datum, účastníka/reviewer, výsledek a follow-up findings.
