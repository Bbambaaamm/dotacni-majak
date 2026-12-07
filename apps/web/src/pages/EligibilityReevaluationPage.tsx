import { StatusBadge } from "../components/StatusBadge";
import {
  recomputeEligibility,
  type PropertyOwnershipAnswer,
  type EligibilityReevaluationResult,
} from "../lib/eligibility-recompute";
import { useState } from "react";

export function EligibilityReevaluationPage() {
  const [statusBefore, setStatusBefore] = useState<"NEEDS_INFORMATION" | "UNKNOWN">(
    "NEEDS_INFORMATION",
  );
  const [lastResult, setLastResult] = useState<EligibilityReevaluationResult | null>(null);
  const [answer, setAnswer] = useState<PropertyOwnershipAnswer | null>(null);

  function handleAnswer(selected: PropertyOwnershipAnswer) {
    setAnswer(selected);
    const result = recomputeEligibility(statusBefore, selected);
    setLastResult(result);
  }

  function handleReset() {
    setAnswer(null);
    setLastResult(null);
  }

  const statusLabel =
    statusBefore === "NEEDS_INFORMATION"
      ? "Potřebujeme ověřit vztah k nemovitosti"
      : "Zatím neznámé";

  return (
    <div className="reevaluation-page">
      <header className="results-head">
        <p className="eyebrow">Demo ověření způsobilosti</p>
        <h1>Jedna odpověď — přepočet způsobilosti</h1>
        <p className="results-lead">
          Toto je demonstrace. Maják se ptá na jednu konkrétní skutečnost
          a podle vašeho odpovědi přepočítá způsobilost — deterministicky,
          bez AI, bez odhadů.
        </p>
      </header>

      <section className="reevaluation-section" aria-labelledby="question-heading">
        <h2 id="question-heading">
          {statusLabel}
        </h2>
        <p className="results-lead">
          Některé dotační výzvy podmíněné jsou vztahem k nemovitosti.
          Dokážete potvrdit, že máte vztah k nemovitosti, na kterou se
          tento projekt vztahuje?
        </p>

        <div className="answer-options" role="group" aria-label="Odpověď na otázku">
          <button
            className="button button--primary answer-button"
            onClick={() => handleAnswer("OWNED")}
            aria-pressed={answer === "OWNED"}
          >
            Ano, vlastním nemovitost
          </button>
          <button
            className="button button--secondary answer-button"
            onClick={() => handleAnswer("NOT_OWNED")}
            aria-pressed={answer === "NOT_OWNED"}
          >
            Ne, nemám vztah k nemovitosti
          </button>
        </div>

        {lastResult && (
          <article className="reevaluation-result" aria-live="polite">
            <StatusBadge
              kind={lastResult.statusAfter === "ELIGIBLE" ? "success" : "error"}
              label={lastResult.evidenceLabel}
            />
            <h3>
              {lastResult.statusAfter === "ELIGIBLE"
                ? "Podmínka splněna — výzva může být způsobilá"
                : "Podmínka nesplněna — výzva není způsobilá z tohoto důvodu"}
            </h3>
            <p>{lastResult.reason}</p>
            <p className="fine-print">
              <strong>Deterministický přepočet:</strong> {" "}
              {lastResult.changed
                ? `Zhodnotilo se z „${lastResult.statusBefore}" na „${lastResult.statusAfter}" `
                : `Stav se neměnil — zůstal „${lastResult.statusBefore}" `}
              po odpovědi „{lastResult.answer === "OWNED" ? "vlastním" : "nevnístvím"}".
              Stejná odpověď vždy vede k stejnému výsledku. Bez AI, bez odhadů.
            </p>
            <button className="button button--secondary" onClick={handleReset}>
              Zpět k otázce
            </button>
          </article>
        )}
      </section>

      <section className="how-section">
        <h2>Chybový scénář — co se stane, když neodpovíte?</h2>
        <p>
          Pokud neodpovíte, stav zůstane „Potřebujeme ověřit vztah k nemovitosti".
          Nevytvoříme falešnou jistotu ani neoznačíme výzvu za způsobilou bez
          vaší odpovědi. Tlačítla jsou volba — nezbytnost.
        </p>
      </section>

      <section className="next-action" aria-labelledby="reeval-next">
        <div>
          <p className="eyebrow">Co dělat teď</p>
          <h2 id="reeval-next">Jak to funguje v praxi</h2>
          <p>
            Odpověď se ukládá pouze ve vaší prohlížečové relaci. Server nemá
            vaše data. Po zavření okna začnete znovu z nulovým stavem.
          </p>
        </div>
        <a className="button button--primary button-link" href="/jak-to-funguje">
          Proč se ptáme?
        </a>
        <a className="button button--secondary button-link" href="/hledat">
          Zpět na hledání
        </a>
      </section>
    </div>
  );
}
