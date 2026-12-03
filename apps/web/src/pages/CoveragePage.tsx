import { useEffect, useState } from "react";
import { safeOfficialUrl } from "../lib/safeOfficialUrl";
import "./coverage.css";

interface Source {
  code: string;
  name: string;
  url: string;
  enabled: number | null;
  registered: number;
  indexed: number;
  searchable: number;
  checkedAt: string | null;
  health: string | null;
  runAt: string | null;
  runStatus: string | null;
  scope: "PUBLIC_LISTING" | "SOURCE_QUERY" | null;
  published: number | null;
  publishedAt: string | null;
  recordLimit: number | null;
}

function isSource(row: unknown): row is Source {
  if (typeof row !== "object" || row === null) return false;
  const r = row as Record<string, unknown>;
  return [r.code, r.name, r.url].every(v => typeof v === "string" && v.trim().length > 0) &&
    ((r.registered === 0 && r.enabled === null) || (r.registered === 1 && (r.enabled === 1 || r.enabled === 0))) &&
    typeof r.indexed === "number" && Number.isSafeInteger(r.indexed) && r.indexed >= 0 &&
    typeof r.searchable === "number" && Number.isSafeInteger(r.searchable) && r.searchable >= 0 && r.searchable <= r.indexed &&
    (r.scope === null ? r.recordLimit === null && r.published === null :
      (r.scope === "SOURCE_QUERY" || r.scope === "PUBLIC_LISTING") &&
      typeof r.published === "number" && Number.isSafeInteger(r.published) && r.published > 0 &&
      (r.recordLimit === null || (typeof r.recordLimit === "number" && Number.isSafeInteger(r.recordLimit) && r.recordLimit >= r.published))) &&
    [r.checkedAt, r.runAt, r.health, r.runStatus, r.publishedAt].every(v => typeof v === "string" || v === null);
}

const dateFormat = new Intl.DateTimeFormat("cs-CZ", { dateStyle: "medium", timeStyle: "short", timeZone: "Europe/Prague" });
function dateLabel(value: string | null) {
  return value && Number.isFinite(Date.parse(value)) ? dateFormat.format(new Date(value)) : "Nedoloženo";
}

const healthLabels: Record<string, string> = {
  HEALTHY: "dostupný", DEGRADED: "omezený", UNAVAILABLE: "nedostupný",
};
const runLabels: Record<string, string> = {
  COLLECTION_FAILED: "načtení zdroje selhalo před publikací",
  COMPLETED: "dokončeno", PARTIAL_FAILED: "částečné selhání", FAILED: "selhání", SOURCE_UNAVAILABLE: "zdroj byl nedostupný",
};

function scopeDescription(source: Source) {
  switch (source.code) {
    case "OPTAK":
      return "Veřejný přehled OP TAK. Přednost mají položky označené v přehledu jako otevřené, uvnitř skupiny se vybírá podle identifikátoru výzvy. Stav vychází z detailu.";
    case "DOTACEEU":
    case "IROP":
      return "Veřejný seznam výzev včetně případného přímo dostupného kalendáře. Úplnost celého portálu není doložena.";
    case "OPZP":
      return "Pouze výzvy zveřejněné na kartách veřejného seznamu OPŽP.";
    case "EU_FT":
      return "Výzvy z dotazu na evropský katalog pro období 2021–2027. Stav výzvy vychází ze zachyceného detailu.";
    default:
      return source.scope === "PUBLIC_LISTING" ? "Rozsah je omezený na výzvy z veřejného seznamu." : "Výzvy z dotazu na oficiální katalog.";
  }
}

export function CoveragePage() {
  const [sources, setSources] = useState<Source[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch("/api/coverage", { signal: controller.signal });
        if (!response.ok) throw new Error("Coverage unavailable");
        const body = await response.json();
        if (!Array.isArray(body?.sources) || !body.sources.every(isSource)) throw new Error("Invalid coverage");
        if (!controller.signal.aborted) setSources(body.sources);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }
    void load();
    return () => controller.abort();
  }, [attempt]);

  return (
    <article className="coverage-page">
      <header className="coverage-head">
        <h1>Pokrytí katalogu</h1>
        <p>Počty vycházejí z posledních uložených verzí výzev v tomto katalogu. Hledání zahrnuje verze se zaznamenaným stavem otevřená, plánovaná nebo vyhlášená výzva. Příjem žádostí ověřte u poskytovatele.</p>
      </header>
      <section aria-labelledby="coverage-list-title">
        <h2 id="coverage-list-title">Oficiální zdroje</h2>
        {sources && sources.length > 0 && <p>
          Zdroje s indexovanými výzvami: {sources.filter(source => source.indexed > 0).length}.
          {" "}Další zdroje s doloženým pokusem o načtení před první publikací: {sources.filter(source => !source.registered).length}.
        </p>}
        {failed ? (
          <div role="alert">
            <p>Pokrytí se nepodařilo načíst. Počet zdrojů nyní nelze určit.</p>
            <button type="button" className="button button--secondary" onClick={() => { setFailed(false); setAttempt(n => n + 1); }}>Zkusit znovu</button>
          </div>
        ) : sources === null ? <p role="status">Načítám údaje o zdrojích…</p>
          : sources.length === 0 ? <p>Registr tohoto prostředí zatím neobsahuje žádný oficiální zdroj.</p>
          : <div className="coverage-list">{sources.map(source => {
            const official = safeOfficialUrl(source.url);
            return (
              <article className="coverage-card" key={source.code}>
                <div className="coverage-card__head"><div>
                  <span className="coverage-card__category">{source.indexed ? "Zdroj v katalogu" : source.registered ? "Registrován bez indexovaných výzev" : "Pokus o načtení bez publikace"}</span>
                  <h3>{source.name}</h3>
                </div></div>
                <dl>
                  <div><dt>Indexované výzvy</dt><dd>{source.indexed}</dd></div>
                  <div><dt>Z toho zahrnuto do hledání</dt><dd>{source.searchable}</dd></div>
                  <div><dt>Poslední zaznamenaný běh obnovy</dt><dd>{dateLabel(source.runAt)}{source.runStatus && " · " + (runLabels[source.runStatus] ?? "výsledek neurčen")}</dd></div>
                  <div><dt>Poslední doložená kontrola dostupnosti</dt><dd>{dateLabel(source.checkedAt)}{source.checkedAt && source.health && " · " + (healthLabels[source.health] ?? "stav neurčen")}</dd></div>
                </dl>
                {source.enabled === 0 && <p>Obnova je v registru vypnutá.</p>}
                <div>
                  <h4>Rozsah poslední publikace</h4>
                  {source.scope ? <p>
                    {scopeDescription(source)}
                    {" "}{source.recordLimit === null ? "Bez početního limitu importu." : `Omezený vzorek s limitem ${source.recordLimit} záznamů.`}
                    {" "}Záznamů zpracovaných při této publikaci: {source.published} ({dateLabel(source.publishedAt)}).
                  </p> : <p>{source.publishedAt ? "Rozsah tohoto importu není doložený." : "Publikace tohoto zdroje zatím není doložená."}</p>}
                </div>
                {official && <a href={official}>Otevřít web zdroje {source.name}</a>}
              </article>
            );
          })}</div>}
      </section>
      <section className="coverage-principle">
        <h2>Rozsah dat a plánované rozšíření</h2>
        <p>Úplnost pokrytí všech dotačních možností není doložena. Po neúspěšném stažení mohou v katalogu zůstat starší výzvy. Přehled ukazuje poslední doložený pokus o obnovu. Starší pokusy nemusí být zaznamenané.</p>
        <a href="https://github.com/Bbambaaamm/dotacni-majak/blob/main/docs/ISSUE_ROADMAP.md">Plán rozšíření zdrojů</a>
      </section>
    </article>
  );
}
