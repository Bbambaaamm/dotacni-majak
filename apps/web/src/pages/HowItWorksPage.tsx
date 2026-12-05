export function HowItWorksPage() {
  return (
    <article className="results-page">
      <header className="results-head"><h1>Jak to funguje</h1></header>
      <section className="detail-section">
        <h2>Jak Maják vybere výzvy?</h2>
        <p>Hledání porovnává slova ze záměru s textem výzev v katalogu. U známých témat
          zahrne i související výrazy. Například pro tenisové kurty může hledat také sportovní infrastrukturu.
          Na kartě výsledku najdete důvod shody.</p>
      </section>
      <section className="detail-section">
        <h2>Které výzvy se mohou zobrazit?</h2>
        <p>Výsledky vycházejí z načtených výzev, které mají v zachycené verzi stav otevřeno,
          vyhlášeno nebo plánováno. Nabídku můžete zúžit podle poskytovatele, stavu či termínu.
          Přehled zdrojů ukazuje rozsah dostupných dat a jejich omezení.</p>
        <p><a href="/pokryti">Zobrazit pokrytí zdrojů</a></p>
      </section>
      <section className="detail-section">
        <h2>Jak zjistím, jestli můžu žádat?</h2>
        <p>Otevřete detail výzvy a přejděte na oficiální podmínky. U poskytovatele ověřte
          typ žadatele, území, podporované náklady a termín příjmu žádostí. O způsobilosti
          projektu rozhodují zveřejněné podmínky. Tematická podobnost sama k posouzení nestačí.</p>
        <p>Pokud Maják údaj nemá, uvádí jej jako neznámý. Při hledání bez shody zkuste jiný popis
          nebo odeberte filtry. Další možnosti podpory mohou být i mimo katalog.</p>
      </section>
      <p><a className="button button--primary button-link" href="/">Popsat vlastní záměr</a></p>
    </article>
  );
}
