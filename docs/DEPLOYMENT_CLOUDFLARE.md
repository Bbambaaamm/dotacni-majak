# Cloudflare deployment foundation

Dotační maják používá **Wrangler v4** a `wrangler.jsonc`, které Cloudflare doporučuje pro nové Workers projekty.

## Bindings

API Worker očekává:

- `DB` — D1 canonical databáze,
- `RAW` — R2 bucket pro RAW snapshots,
- `SEARCH` — Vectorize index pro aktivní SearchProfile,
- `ENVIRONMENT` — local/staging/production,
- `RELEASE_SHA` — auditovatelný release identifikátor.

Repository obsahuje pouze **lokální placeholder bindings**. Produkční IDs/secrets se nesmí commitovat.

## Zero-cost bezpečnost

- Repository nikdy automaticky nevytváří placené zdroje.
- CI používá pouze `wrangler deploy --dry-run`.
- Skutečné vytvoření D1/R2/Vectorize je explicitní administrativní krok.
- Žádný workflow neprovádí `wrangler deploy` bez explicitně přidaných Cloudflare credentials.
- UsageBudgetManager (#39) je další povinná vrstva před production release.

## Provisioning — explicitně, ručně/řízeným release workflow

Před prvním deployem:

```bash
npx wrangler@4 d1 create dotacni-majak-prod
npx wrangler@4 r2 bucket create dotacni-majak-raw-prod
npx wrangler@4 vectorize create dotacni-majak-search-prod --dimensions=<MODEL_DIMENSIONS> --metric=cosine
```

Výstupy se promítnou do produkční konfigurace/secrets mimo repository.

## Migrations

D1 migrations musí být aplikovány explicitně před kódem, který je vyžaduje. Storage rollback není součástí Worker rollbacku.

## Deploy doporučený postup

1. CI + migrations compatibility.
2. `wrangler versions upload` pro vytvoření testovatelné verze.
3. Smoke test Version URL.
4. `wrangler versions deploy` nebo řízený deployment.
5. Zkontrolovat `/health` a `/ready`.

## Rollback

Worker lze vrátit pomocí:

```bash
npx wrangler@4 rollback <VERSION_ID> --message "rollback: <reason>"
```

Pozor: rollback Workeru **nevrací stav D1/R2/Vectorize**. Každá DB migration proto musí být navržena s kompatibilitou předchozí verze nebo samostatným recovery plánem.

## Credentials

Minimální práva se mají omezit pouze na konkrétní Worker/resources. Secrets se přidávají pomocí Cloudflare secret managementu a nikdy přes git.

## Secrets & rotace

- **Lokalizace secrets**: Cloudflare Workers secrets (`wrangler secret put`) a GitHub repository secrets (pro CI). Žádné secret se nesmí commitovat do repozitáře.
- **Git guard (fail-closed)**: `scripts/check_no_tracked_secrets.py` v CI ověřuje, že žádný `.dev.vars` / `.env*` soubor není v revizi a že `.gitignore` pokrývá lokální secret soubory. Gate je fail-closed — při porušení exit != 0 (CI selže).
- **Konzervativní sken**: skript skenuje commitované textové soubory na běžné sekretní formáty (dlouhé tokeny v quotovaných hodnotách) a flaguje možné úniky pro revizi — bez výpisu hodnoty. Scan je výchozí povolen; `--no-scan` ho vypne (deterministická gate zůstane aktivní).
- **Lokální dev**: šablona `apps/api/.dev.vars.example` dokumentuje proměnné pro lokální vývoj. `.dev.vars` musí být v `.gitignore` a nikdy v revizi.
- **Rotace**: při kompromitaci/rotaci — Cloudflare secret přes `wrangler secret put` (přepsání), GitHub secret v repository settings. Staré secret v Workeru přestane fungovat až po deploy s novým; Worker rollback neví o secrets (rollback je safe, ale nevrací D1/R2/Vectorize).
- **Fail-closed na konfiguraci**: pokud Worker nelze spustit s konfigurací (chybějící povinná binding / nesprávné ENVIRONMENT), servis vrátí 503 a nezpracuje žádný požadavek. Implementace v `apps/api/src/` (další slice).
- **Log redaction**: žádný secret/PII se nedeje do logů; Worker vrací generické chybové kódy. Redaction helper v `apps/api/src/env.ts` (další slice).
- **Pokud se secret dostane do revize**: odebrat z git (`git rm --cached <soubor>`), přidat do `.gitignore`, rotovat expirující secret, zachovat audit bez raw hodnoty, incident review podle sekce 11.
