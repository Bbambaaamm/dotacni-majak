import { describe, expect, it } from "vitest";
import type { DocumentReferenceEvidence } from "../lib/grantDetailApi";
import { sourceDocumentLinks } from "./SourceDocumentList";

function evidence(evidenceText: string): DocumentReferenceEvidence {
  return { evidenceText, sourceUrl: "https://opzp.cz/dotace/vyzva" };
}

describe("source document references", () => {
  it("uses only titled HTTPS references", () => {
    const link = { title: "Text výzvy", url: "https://opzp.cz/files/text-vyzvy.pdf" };
    const rows = [
      evidence("missing"),
      evidence(JSON.stringify([
        link, link, { ...link, url: "/relative" }, { ...link, url: "http://opzp.cz/file" },
        { ...link, title: "" },
      ])),
    ];
    expect([...sourceDocumentLinks(rows)]).toEqual([[link.url, link.title]]);
  });
});
