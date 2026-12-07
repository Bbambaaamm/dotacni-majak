import { StatusBadge } from "../components/StatusBadge";

function formatDeterministicNote(): string {
  return "Výsledek je deterministický — stejná odpověď vždy vedie k stejnému výsledku. Bez AI, bez odhadů.";
}

export function HowItWorksPage() {
  return (
    <div className="how-it-works-page">
      <header className="results-head">
        <p className="eyebrow">Jak to funguje</p>
        <h1>Proč se ptáme na jedny údaje a neusuzujeme zdaleka</h1>
        <p className="results-lead">
          Každý dotaz, který Maják vás položí, má jeden konkrétní důvod.
          Odpověď na jeden údaj může změnit způsobilost pro více výzev najednou —
          a to způsobem, který umíte předvídět.
        </p>
      </header>

      <section className="how-section">
        <h2>1. Některé podmínky závisí na konkrétní skutečnosti</h2>
        <p>
          Některé dotační výzvy podmíněné jsou vztahem k nemovitosti —
          vlastnictví, dlouhodobý vztah, nebo sídlost v dané obci. Tyto
          podmínky nemůžeme odvodit z obecných informací o projektu.
          Musíme se zeptat na konkrétní skutečnost.
        </p>
        <p>
          Bez této odpovědi nemůžeme s jistotou říct, zda je výzva
          způsobilá, ani zda není. Neznámý údaj nepovažujeme automaticky
          za splněný ani za nesplněný — držíme se toho, co známe.
          Proto je stav <strong>„Potřebujeme ověřit vztah k nemovitosti"</strong>
          otevřený, ne zavřený.
        </p>
      </section>

      <section className="how-section">
        <h2>2. Jedna odpověď, přepočet na více výzev</h2>
        <p>
          Jakmile doplníte informaci o vztahu k nemovitosti, Maják ji použije
          pro všechny výzvy, u kterých je toto kritérium rozhodující. Jedna
          odpověď může změnit způsobilost na více výzev najednou — a to
          způsobem, který umíte předvídět.
        </p>
        <ul>
          <li>
            <strong>Před odpovědí:</strong> Maják ukáže
            „Potřebujeme ověřit vztah k nemovitosti“ a způsobilost je
            neznámá. Nemůžeme říct, zda je výzva pro vás způsobilá.
          </li>
          <li>
            <strong>Po odpovědi „ano, vlastním nemovitost":</strong> Maják
            přepočítá způsobilost. Podmínka je splněna a výzva může být
            způsobilá.
          </li>
          <li>
            <strong>Po odpovědi „ne, nemám vztah":</strong> Maják ukáže,
            že podmínka není splněna, a výzva není pro vás způsobilá
            z tohoto důvodu.
          </li>
        </ul>
        <p>
          Stejná odpověď může ovlivnit více výzev — např. pokud sledujete
          několik výzev v téže obci, které mají stejnou podmínku vztahu
          k nemovitosti.
        </p>
      </section>

      <section className="how-section">
        <h2>3. Jak funguje přepočet — bez AI, bez odhadů</h2>
        <p>
          Přepočet je <strong>deterministický</strong>. Ten samý údaj při
          stejných podmínkách vždy vyvodí ten samý výsledek. Nemáme černou
          skříně, nemáme pravděpodobné odhady a nemyslíme doporučení na
          základě toho, co jiní udělali.
        </p>
        <p>
          Pravidla jsou konkrétní: pokud výzva vyžaduje vlastníka nemovitosti
          a vy ho potvrzujete, je podmínka splněna. Pokud ji nepotvrzujete,
          podmínka není splněna. Žádný odhad mezi.
        </p>
        <p>
          Pokud nemáte všechny údaje, zůstává způsobilost v stavu
          „potřebujeme další informace". Maják nestouří nejistotu do
          „pravděpodobně způsobilé" a nevytváří falešnou jistotu.
        </p>
      </section>

      <section className="how-section">
        <h2>4. Co s tímto údajem se dělá</h2>
        <p>
          Vaše odpovědi se ukládají pouze ve vaší prohlížečové relaci
          (sessionStorage). Nejsou odesílány na server, nejsou sdíleny
          s třetími stranami a nejsou přenášeny do jiných služeb.
          Po zavření prohlížeče relace končí.
        </p>
        <p>
          Tím pádem:
        </p>
        <ul>
          <li>server nemá vaše odpovědi ani jejich hashes,</li>
          <li>nikdo vás nemůže zařídit na základě vašich odpovědí,</li>
          <li>po zavření okna začnete znovu z nulovým stavem.</li>
        </ul>
        <p>
          Pokud chcete, aby Maják hlížel nové výzvy a upozornil vás na
          změny, můžete projekt uložit a zapnout hlídání. Pak potřebujete
          správcovský klíč, který je vylosován jednou a po uzavření relace
          ho Maják neumožňuje obnovit — stejný zásadní přístup jako u
          ostatních údajů.
        </p>
      </section>

      <section className="how-section">
        <h2>5. Jak ověřit, že výsledek je správný</h2>
        <p>
          Každý přepočítaný výsledek ukazuje, co se změnilo a proč.
          Nemáte čurhat o černý skříně — uvídíte konkrétní důvod.
          Před podáním žádosti vždy doporučujeme ověřit oficiální
          podmínky v zdroji poskytovatele.
        </p>
        <p>
          Maják nenahrazuje oficiální zdroje. Je to nástroj, který
          pomáhá porovnávat a filtrovat — rozhodující jsou vždy
          oficiální podmínky příslušného poskytovatele.
        </p>
      </section>

      <section className="next-action" aria-labelledby="how-next">
        <div>
          <p className="eyebrow">Co dělat teď</p>
          <h2 id="how-next">Zkoušejte si to na demo ověření způsobilosti</h2>
          <p>
            Přepněte na demo stránku, kde Livě zadáte jednu odpověď
            a uvidíte, jak se způsobilost přepočítává — bez zbytečného
            klikání a bez zásobníku.
          </p>
        </div>
        <a className="button button--primary button-link" href="/eligibility-reevaluation">
          Přepít na demo ověření způsobilosti
        </a>
        <a className="button button--secondary button-link" href="/hledat">
          Zpět na hledání
        </a>
      </section>
    </div>
  );
}
