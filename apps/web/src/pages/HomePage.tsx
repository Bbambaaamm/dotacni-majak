import "./homepage.css";
import { buildIntentSearchUrl, intentExamples, readSearchUrlState } from "../lib/intent";

export function HomePage() {
  const { intent } = readSearchUrlState(window.location.search);
  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero__content">
        <h1 id="hero-title">Najděte dotaci <span>pro svůj projekt</span></h1>
        <p className="hero__lead">
          Popište, co chcete uskutečnit. Maják vyhledá tematicky blízké výzvy
          v připojených zdrojích a ukáže, kde ověřit jejich podmínky.
        </p>
        <form className="intent-box" action="/hledat" method="get">
          <label htmlFor="project-intent">Co chcete uskutečnit?</label>
          <textarea id="project-intent" name="intent" rows={3} required minLength={5} maxLength={500}
            defaultValue={intent} aria-describedby="intent-help"
            placeholder="Jsme spolek a chceme rekonstruovat tenisové kurty." />
          <p id="intent-help" className="field-help">Stačí napsat, kdo projekt připravuje a co má vzniknout nebo se změnit.</p>
          <div className="intent-box__actions">
            <button className="button button--primary" type="submit">Najít možnosti</button>
            <a className="text-link" href="/jak-to-funguje">Jak to funguje</a>
          </div>
        </form>
        <nav className="example-links" aria-label="Příklady záměrů">
          <span>Zkuste třeba</span>
          {intentExamples.map((example) => (
            <a key={example} href={buildIntentSearchUrl(example)}>{example}</a>
          ))}
        </nav>
        <p><a className="text-link" href="/pokryti">Které zdroje Maják prohledává?</a></p>
      </div>
      <div className="beacon-visual" aria-hidden="true">
        <div className="beacon-visual__beam beacon-visual__beam--one" />
        <div className="beacon-visual__beam beacon-visual__beam--two" />
        <div className="beacon-visual__tower"><div className="beacon-visual__light" /></div>
        <div className="beacon-visual__ground" />
      </div>
    </section>
  );
}
