// A canonical status describes the captured call, not a live guarantee that applications are open.
// Source-record disappearance must never be interpreted as cancellation.
export function grantDetailAction(status: string, requirementsKnown: boolean, requirementCount: number, sourcePresenceCaution = false) {
  switch (status) {
    case "OPEN":
      if (sourcePresenceCaution) return {
        heading: "Ověřte aktuální dostupnost výzvy u poskytovatele.",
        explanation: "Zachycený stav OPEN nepotvrzuje dnešní příjem žádostí. Výskyt u zdroje není doložen nebo se zdrojové záznamy rozcházejí; to samo o sobě neznamená zrušení výzvy. "
          + (requirementsKnown
            ? "Známé podmínky lze porovnat s projektem; způsobilost tím není potvrzena."
            : "Úplné podmínky nemáme normalizované; způsobilost neoznačujeme jako splněnou ani nesplněnou."),
        applicationCandidate: true,
      };
      return {
        heading: "Ověřte podmínky výzvy u poskytovatele.",
        explanation: requirementsKnown
          ? `Počet doložených požadavků v detailu: ${requirementCount}. U poskytovatele ověřte celý seznam a aktuální termín podání.`
          : "Úplné podmínky nemáme doložené. Proto způsobilost neoznačujeme jako splněnou ani nesplněnou.",
        applicationCandidate: true,
      };
    case "PLANNED":
    case "ANNOUNCED":
      return {
        heading: "Ověřte u poskytovatele, kdy začne příjem žádostí.",
        explanation: "Výzva je plánovaná nebo vyhlášená, nikoli označená jako otevřená. Termín a úplné podmínky ověřte v oficiálním zdroji; způsobilost tím není potvrzena.",
        applicationCandidate: false,
      };
    case "PAUSED":
      return {
        heading: "Příjem je pozastaven. Ověřte, zda a kdy se obnoví.",
        explanation: "Podle zachycené verze nelze předpokládat, že lze právě podat žádost. Aktuální stav a podmínky ověřte u poskytovatele.",
        applicationCandidate: false,
      };
    case "CLOSED":
      return {
        heading: "Příjem skončil. Ověřte případné další kolo u poskytovatele.",
        explanation: "Zachycená výzva není otevřená pro nové žádosti. Další kolo ani možnost podání nepředpokládáme bez oficiálního potvrzení.",
        applicationCandidate: false,
      };
    case "CANCELLED":
      return {
        heading: "Výzva byla zrušena. Ověřte rozhodnutí u poskytovatele.",
        explanation: "Zrušení je stav zachycené verze, ne závěr ze zmizení z výpisu. Nepokračujte v přípravě žádosti bez nové oficiální výzvy.",
        applicationCandidate: false,
      };
    default:
      return {
        heading: "Stav výzvy není potvrzen. Ověřte jej u poskytovatele.",
        explanation: "Neznámý nebo archivní stav není potvrzení možnosti podat žádost ani posouzení způsobilosti.",
        applicationCandidate: false,
      };
  }
}
