import type { DocumentReferenceEvidence } from "../lib/grantDetailApi";
import { safeOfficialUrl } from "../lib/safeOfficialUrl";

export function sourceDocumentLinks(evidence: readonly DocumentReferenceEvidence[]) {
  const links = new Map<string, string>();
  for (const row of evidence) {
    let items: unknown;
    try {
      items = JSON.parse(row.evidenceText);
    } catch {
      continue;
    }
    if (!Array.isArray(items)) continue;
    for (const item of items.slice(0, 30)) {
      if (typeof item?.title !== "string" || !item.title.trim() || typeof item.url !== "string") continue;
      const href = safeOfficialUrl(item.url);
      if (href?.startsWith("https://") && !links.has(href)) links.set(href, item.title);
      if (links.size === 30) return links;
    }
  }
  return links;
}

export function SourceDocumentList({ evidence }: { evidence: readonly DocumentReferenceEvidence[] }) {
  const links = sourceDocumentLinks(evidence);
  return (
    <section aria-labelledby="grant-documents-title">
      <h3 id="grant-documents-title">Dokumenty k výzvě</h3>
      {links.size ? <>
        <p>Tyto dokumenty odkazuje zachycená stránka výzvy. Zobrazujeme nejvýše 30 odkazů z pěti posledních doložených seznamů této verze. Úplný aktuální seznam ověřte u poskytovatele.</p>
        <ul>{Array.from(links, ([href, title]) =>
          <li key={href}><a href={href} target="_blank" rel="noreferrer">{title}</a></li>
        )}</ul>
      </> : <p>Samostatné odkazy na dokumenty nemáme doložené. Podmínky a přílohy najdete na oficiální stránce výzvy, pokud je poskytovatel zveřejnil.</p>}
    </section>
  );
}
