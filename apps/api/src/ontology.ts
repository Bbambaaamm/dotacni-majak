import termsPayload from "../../../data/ontology/v1/terms.json";
import synonymsPayload from "../../../data/ontology/v1/synonyms.json";
import edgesPayload from "../../../data/ontology/v1/edges.json";

interface TermItem {
  code: string;
  name: string;
  domain: string;
  active?: boolean;
}

interface SynonymItem {
  term: string;
  text: string;
  weight?: number;
}

interface EdgeItem {
  from: string;
  to: string;
  relation: string;
  weight?: number;
}

function normalize(value: string): string {
  return value
    .toLocaleLowerCase("cs-CZ")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

const terms = (termsPayload.terms as TermItem[]).filter((item) => item.active !== false);
const termByCode = new Map(terms.map((item) => [item.code, item]));
const synonyms = synonymsPayload.synonyms as SynonymItem[];
const edges = edgesPayload.edges as EdgeItem[];

const phrases = [
  ...terms.map((item) => ({
    term: item.code,
    normalized: normalize(item.name),
    weight: 1,
  })),
  ...synonyms.map((item) => ({
    term: item.term,
    normalized: normalize(item.text),
    weight: item.weight ?? 1,
  })),
].map((phrase) => ({ ...phrase, tokens: phrase.normalized.split(" ") }))
  .sort((a, b) => b.tokens.length - a.tokens.length || b.weight - a.weight);

const outgoing = new Map<string, EdgeItem[]>();
for (const edge of edges) {
  const list = outgoing.get(edge.from) ?? [];
  list.push(edge);
  outgoing.set(edge.from, list);
}

export function expandIntentTerms(project: string, actor?: string) {
  const words = normalize(project).split(" ");
  const covered = new Set<number>();
  const scores = new Map<string, number>();
  for (const phrase of phrases) {
    for (let i = 0; i <= words.length - phrase.tokens.length; i++) {
      if (!phrase.tokens.every((token, j) => !covered.has(i + j) && words[i + j] === token)) continue;
      // The longest phrase owns its span: "cyklistická doprava" must not also
      // seed independent matches on "doprava" in an unrelated transport call.
      for (let j = 0; j < phrase.tokens.length; j++) covered.add(i + j);
      scores.set(phrase.term, Math.max(scores.get(phrase.term) ?? 0, phrase.weight));
    }
  }

  const literalObject = words.filter((_, i) => !covered.has(i)).join(" ");
  const hasOnlyActivities = scores.size > 0 &&
    [...scores.keys()].every((code) => termByCode.get(code)?.domain === "ACTIVITY");
  let contextualActor: string | undefined;
  if (actor && hasOnlyActivities && !literalObject) {
    // When the object is generic equipment, the school can supply its context.
    // Once a specific subject is present, applicant identity is independent.
    const context = phrases.find((p) => p.normalized === normalize(actor));
    if (context && termByCode.get(context.term)?.domain !== "ACTIVITY") {
      scores.set(context.term, context.weight);
      contextualActor = actor;
    }
  }

  const queue = [...scores.entries()].map(([term, score]) => ({ term, score, depth: 0 }));
  while (queue.length) {
    const current = queue.shift()!;
    if (current.depth >= 3) continue;
    for (const edge of outgoing.get(current.term) ?? []) {
      if (!["BROADER", "RELATED", "PART_OF"].includes(edge.relation)) continue;
      const score = current.score * (edge.weight ?? 1) * 0.95;
      if (score < 0.5) continue;
      if ((scores.get(edge.to) ?? 0) >= score) continue;
      scores.set(edge.to, score);
      queue.push({ term: edge.to, score, depth: current.depth + 1 });
    }
  }

  const resolvedCodes = [...scores.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([code]) => code);

  // An action on its own does not identify the subject of a project.
  // Keep alternative terms within each group; search requires both groups when present.
  const subjects = new Set<string>();
  const activities = new Set<string>();
  for (const code of resolvedCodes) {
    const term = termByCode.get(code);
    if (!term) continue;
    const group = term.domain === "ACTIVITY" ? activities : subjects;
    group.add(term.name);
    for (const synonym of synonyms) {
      if (synonym.term === code && (synonym.weight ?? 1) >= 0.75) {
        group.add(synonym.text);
      }
    }
  }

  // If only the activity is known, retain the actual object as a lexical constraint.
  // For example, producing biomethane must never expand to unrelated production.
  if (!subjects.size && activities.size && literalObject) subjects.add(literalObject);
  const groups = [subjects, activities].filter((group) => group.size > 0);
  // Preserve the public response bound and reserve space for each required group.
  const labelsByGroup = groups.map((group) => {
    const labels = new Map<string, string>();
    for (const label of group) {
      const key = normalize(label);
      if (!labels.has(key)) labels.set(key, label);
    }
    return [...labels.values()].slice(0, groups.length === 2 ? 12 : 16);
  });
  return { groups: labelsByGroup, contextualActor };
}
