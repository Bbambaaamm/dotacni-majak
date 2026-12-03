import { describe, expect, it } from "vitest";
import type { GrantEvidenceDetail } from "../lib/grantDetailApi";
import { sourceDocumentLinks } from "./SourceDocumentList";

function evidence(fieldPath: string, evidenceText: string): GrantEvidenceDetail {
  return {
    id: "document-list", fieldPath, evidenceText, pageFrom: null, pageTo: null,
    verificationStatus: "AUTO_EXTRACTED", documentTitle: "Oficiální stránka výzvy",
    sourceUrl: "https://opzp.cz/dotace/vyzva", retrievedAt: "2026-12-03T12:00:00Z",
  };
}

describe("source document references", () => {
  it("uses only titled HTTPS references and leaves unrelated evidence alone", () => {
    const link = { title: "Text výzvy", url: "https://opzp.cz/files/text-vyzvy.pdf" };
    const rows = [
      evidence("/summary", JSON.stringify([{ ...link, url: "https://opzp.cz/other" }])),
      evidence("/documents/references", "missing"),
      evidence("/documents/references", JSON.stringify([
        link, link, { ...link, url: "/relative" }, { ...link, url: "http://opzp.cz/file" },
        { ...link, title: "" },
      ])),
    ];
    expect([...sourceDocumentLinks(rows)]).toEqual([[link.url, link.title]]);
  });
});
