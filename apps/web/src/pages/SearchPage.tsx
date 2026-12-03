import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { RelevanceFeedback } from "../components/RelevanceFeedback";
import { SearchProvenance } from "../components/SearchProvenance";
import { ResultStatePanel } from "../components/ResultStatePanel";
import { StatusBadge } from "../components/StatusBadge";
import { OPEN_STATUS_LABEL, OPEN_STATUS_NOTE } from "../lib/capturedStatus";
import { parseDemoResultState, resultStateContent } from "../lib/resultState";
import { buildDetailSearchQuery, buildSearchUrl, readReturnResult, readSearchUrlState } from "../lib/intent";
import { deadlineTime, sourceDeadlineNeedsReview } from "../lib/deadlineTime";
import { filteredEmptyMessage } from "../lib/searchEmptyState";
import { safeOfficialUrl } from "../lib/safeOfficialUrl";
import {
  searchErrorMessage,
  searchGrants,
  type GrantSearchResponse,
} from "../lib/searchApi";
import "./results.css";

const STATUS_OPTIONS = ["OPEN", "PLANNED", "ANNOUNCED"] as const;
const INSTRUMENT_OPTIONS = ["GRANT", "LOAN", "GUARANTEE", "EQUITY", "MIXED", "OTHER"] as const;
const INSTRUMENT_LABELS: Record<typeof INSTRUMENT_OPTIONS[number], string> = {
  GRANT: "Dotace / příspěvek",
  LOAN: "Úvěr",
  GUARANTEE: "Záruka",
  EQUITY: "Kapitálový nástroj",
  MIXED: "Kombinovaný nástroj",
  OTHER: "Jiný nástroj podpory",
};
type InstrumentFilter = "ALL" | typeof INSTRUMENT_OPTIONS[number];
type StatusFilter = "ALL" | typeof STATUS_OPTIONS[number];

function statusLabel(status: string): string {
  switch (status) {
    case "OPEN":
      return OPEN_STATUS_LABEL;
    case "PLANNED":
      return "Plánovaná výzva";
    case "ANNOUNCED":
      return "Vyhlášená výzva";
    default:
      return status;
  }
}

export function SearchPage() {
  const params = new URLSearchParams(window.location.search);
  const initialSearch = readSearchUrlState(window.location.search);
  const intent = initialSearch.intent;
  const demoState = parseDemoResultState(params.get("demoState"));
  const [data, setData] = useState<GrantSearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const [loading, setLoading] = useState(Boolean(intent && !demoState));
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  const moreController = useRef<AbortController | null>(null);
  const seenCursors = useRef(new Set<string>());
  const returnResult = useRef(intent && !demoState ? readReturnResult(window.location.search) : null);
  const returnPages = useRef(0);
  const autoLoading = useRef(false);
  const [returnNotice, setReturnNotice] = useState<string | null>(null);
  const filterPanel = useRef<HTMLDetailsElement | null>(null);
  const retryButton = useRef<HTMLButtonElement | null>(null);
  const loadMoreButton = useRef<HTMLButtonElement | null>(null);
  const paginationStatus = useRef<HTMLDivElement | null>(null);
  const pendingPaginationFocus = useRef(false);
  const pendingFilterFocus = useRef<string | null>(null);
  const pendingRetryFocus = useRef(false);
  const retryLoadingButton = useRef<HTMLButtonElement | null>(null);
  const mobileFiltersOpen = useRef(false);
  const [mobileDialogOpen, setMobileDialogOpen] = useState(false);
  const [isMobile, setIsMobile] = useState(() => window.matchMedia("(max-width: 800px)").matches);
  const closeMobileFilters = useCallback(() => {
    mobileFiltersOpen.current = false;
    setMobileDialogOpen(false);
    if (filterPanel.current) {
      filterPanel.current.open = false;
      filterPanel.current.querySelector("summary")?.focus();
    }
  }, []);
  const attachFilterPanel = useCallback((node: HTMLDetailsElement | null) => {
    // A filter change unmounts the panel before its asynchronous toggle event
    // necessarily fires. Keep the actual DOM state for the replacement panel.
    if (!node && filterPanel.current && window.matchMedia("(max-width: 800px)").matches) {
      mobileFiltersOpen.current = filterPanel.current.open;
    }
    filterPanel.current = node;
    if (node) node.open = !window.matchMedia("(max-width: 800px)").matches || mobileFiltersOpen.current;
  }, []);
  useEffect(() => {
    const mobile = window.matchMedia("(max-width: 800px)");
    const update = () => {
      const panel = filterPanel.current;
      // CSS can hide the close button before this media-change event runs,
      // moving focus to body. Restore a visible target in either case.
      const active = document.activeElement;
      if (!mobile.matches && panel?.open && mobileFiltersOpen.current &&
          (panel.contains(active) || active === document.body)) {
        panel.querySelector("summary")?.focus();
      }
      mobileFiltersOpen.current = false;
      setMobileDialogOpen(false);
      setIsMobile(mobile.matches);
      if (panel) panel.open = !mobile.matches;
    };
    mobile.addEventListener("change", update);
    return () => mobile.removeEventListener("change", update);
  }, []);
  useLayoutEffect(() => {
    if (!isMobile || !mobileDialogOpen || loading || error || !filterPanel.current?.open) return;
    const root = document.documentElement;
    const body = document.body;
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    const properties = ["position", "top", "left", "width", "overflow"] as const;
    const previousBody = properties.map((property) => ({
      property, value: body.style.getPropertyValue(property), priority: body.style.getPropertyPriority(property),
    }));
    const previousRootOverflow = {
      value: root.style.getPropertyValue("overflow"), priority: root.style.getPropertyPriority("overflow"),
    };
    root.style.setProperty("overflow", "hidden");
    body.style.setProperty("position", "fixed");
    body.style.setProperty("top", `${-scrollY}px`);
    body.style.setProperty("left", `${-scrollX}px`);
    body.style.setProperty("width", "100%");
    body.style.setProperty("overflow", "hidden");
    return () => {
      for (const { property, value, priority } of previousBody) {
        if (value) body.style.setProperty(property, value, priority);
        else body.style.removeProperty(property);
      }
      if (previousRootOverflow.value) root.style.setProperty("overflow", previousRootOverflow.value, previousRootOverflow.priority);
      else root.style.removeProperty("overflow");
      window.scrollTo(scrollX, scrollY);
    };
  }, [isMobile, mobileDialogOpen, loading, error]);
  useLayoutEffect(() => {
    const panel = filterPanel.current;
    if (!isMobile || !mobileDialogOpen || !panel?.open) return;
    const changed: Array<{ element: HTMLElement; inert: boolean }> = [];
    for (let child: HTMLElement = panel; child !== document.body && child.parentElement; child = child.parentElement) {
      for (const sibling of child.parentElement.children) {
        if (sibling instanceof HTMLElement && sibling !== child) {
          changed.push({ element: sibling, inert: sibling.inert });
          sibling.inert = true;
        }
      }
    }
    const focusInside = (event: FocusEvent) => {
      if (!panel.contains(event.target as Node)) panel.querySelector<HTMLButtonElement>(".filter-panel__close")?.focus();
    };
    document.addEventListener("focusin", focusInside);
    if (!panel.contains(document.activeElement) || document.activeElement === panel.querySelector("summary")) {
      const focusKey = pendingFilterFocus.current;
      const target = (focusKey ? panel.querySelector<HTMLElement>(`[data-filter-focus="${focusKey}"]`) : null)
        ?? panel.querySelector<HTMLButtonElement>(".filter-panel__close");
      target?.focus();
      if (focusKey) pendingFilterFocus.current = null;
    }
    return () => {
      document.removeEventListener("focusin", focusInside);
      for (const { element, inert } of changed) element.inert = inert;
    };
  }, [isMobile, mobileDialogOpen, loading, data]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(initialSearch.status);
  const [instrumentFilter, setInstrumentFilter] = useState<InstrumentFilter>(initialSearch.instrument);
  const [projectBudgetCzk, setProjectBudgetCzk] = useState(initialSearch.projectBudgetCzk);
  const [projectBudgetDraft, setProjectBudgetDraft] = useState(initialSearch.projectBudgetCzk);
  const [budgetValidation, setBudgetValidation] = useState("");
  const [providerFilter, setProviderFilter] = useState(initialSearch.provider);
  const [providerDraft, setProviderDraft] = useState(initialSearch.provider);
  const [deadlineFilter, setDeadlineFilter] = useState<"ALL" | "KNOWN" | "UNKNOWN">(initialSearch.deadline);
  const [closesBy, setClosesBy] = useState(initialSearch.closesBy);
  const [closesByDraft, setClosesByDraft] = useState(initialSearch.closesBy);
  const [closesFrom, setClosesFrom] = useState(initialSearch.closesFrom);
  const [closesFromDraft, setClosesFromDraft] = useState(initialSearch.closesFrom);
  const [sortOrder, setSortOrder] = useState<"RELEVANCE" | "DEADLINE" | "DEADLINE_LATEST">(initialSearch.sort);
  const detailSearchQuery = buildDetailSearchQuery({ intent, status: statusFilter, instrument: instrumentFilter,
    projectBudgetCzk, provider: providerFilter, deadline: deadlineFilter, closesBy, closesFrom, sort: sortOrder });
  useEffect(() => {
    if (!intent || demoState) return;
    // Keep the return target across refreshes until the bounded replay finishes.
    const baseUrl = buildSearchUrl({ intent, status: statusFilter, instrument: instrumentFilter,
      projectBudgetCzk, provider: providerFilter, deadline: deadlineFilter, closesBy, closesFrom, sort: sortOrder });
    const url = returnResult.current
      ? `${baseUrl}&returnResult=${encodeURIComponent(returnResult.current)}` : baseUrl;
    if (window.location.pathname + window.location.search !== url) {
      window.history.replaceState(window.history.state, "", url + window.location.hash);
    }
  }, [intent, demoState, statusFilter, instrumentFilter, projectBudgetCzk, providerFilter, deadlineFilter, closesBy, closesFrom, sortOrder, returnNotice]);

  const loadedResults = data?.results ?? [];
  const providerOptions = data?.facets?.providers ?? [];
  const filteredResults = loadedResults;
  function beginFilterSearch() {
    returnResult.current = null;
    setReturnNotice(null);
    pendingPaginationFocus.current = false;
    const active = document.activeElement;
    if (active instanceof HTMLElement) {
      pendingFilterFocus.current = active.dataset.filterFocus
        ?? (active.closest(".active-filters, .filter-empty") ? "summary" : null);
    }
    moreController.current?.abort();
    setData(null);
    setLoading(true);
  }
  useLayoutEffect(() => {
    if (!pendingRetryFocus.current) return;
    const active = document.activeElement;
    if (active && active !== document.body && active !== document.documentElement && active.isConnected) {
      // A deliberate focus move must win over any asynchronous response.
      if (active !== retryLoadingButton.current) pendingRetryFocus.current = false;
      return;
    }
    if (loading) {
      retryLoadingButton.current?.focus();
      return;
    }
    pendingRetryFocus.current = false;
    if (!error && pendingFilterFocus.current) return;
    (error ? retryButton.current : document.querySelector<HTMLElement>(
      "#results-title, .result-state-panel__actions a, .next-action a",
    ))?.focus();
  }, [data, error, loading]);
  useLayoutEffect(() => {
    const key = pendingFilterFocus.current;
    if (!key || loading || (!data && !error)) return;
    pendingFilterFocus.current = null;
    const active = document.activeElement;
    if (active && active !== document.body && active !== document.documentElement && active.isConnected) return;
    if (error) {
      retryButton.current?.focus();
      return;
    }
    const panel = filterPanel.current;
    const target = (panel?.open ? panel.querySelector<HTMLElement>(`[data-filter-focus="${key}"]`) : null)
      ?? panel?.querySelector<HTMLElement>("summary")
      ?? document.querySelector<HTMLElement>(".result-state-panel__actions a, .next-action a");
    target?.focus();
  }, [data, error, loading]);
  useLayoutEffect(() => {
    if (!pendingPaginationFocus.current || loadingMore || !data) return;
    pendingPaginationFocus.current = false;
    if (data.nextCursor) return;
    const active = document.activeElement;
    if (active && active !== document.body && active !== document.documentElement && active.isConnected) return;
    paginationStatus.current?.focus();
  }, [data, loadingMore]);
  function changeSort(next: "RELEVANCE" | "DEADLINE" | "DEADLINE_LATEST") {
    if (next === sortOrder) return;
    beginFilterSearch();
    setSortOrder(next);
  }
  function changeStatus(next: StatusFilter) {
    if (next === statusFilter) return;
    beginFilterSearch();
    setStatusFilter(next);
  }
  function changeInstrument(next: InstrumentFilter) {
    if (next === instrumentFilter && (next === "GRANT" || !projectBudgetCzk)) return;
    beginFilterSearch();
    setInstrumentFilter(next);
    if (next !== "GRANT") {
      setProjectBudgetCzk("");
      setProjectBudgetDraft("");
      setBudgetValidation("");
    }
  }
  function applyProjectBudget() {
    const value = projectBudgetDraft;
    if (value && (!/^(0|[1-9][0-9]{0,12})$/.test(value) || !Number.isSafeInteger(Number(value) * 100))) {
      setBudgetValidation("Zadejte celé nezáporné koruny bez mezer a znaménka (nejvýše 13 číslic).");
      return;
    }
    setBudgetValidation("");
    if (value === projectBudgetCzk) return;
    beginFilterSearch();
    setProjectBudgetCzk(value);
    if (value) setInstrumentFilter("GRANT");
  }
  function changeDeadline(next: "ALL" | "KNOWN" | "UNKNOWN") {
    if (next === deadlineFilter) return;
    beginFilterSearch();
    if (next === "UNKNOWN") {
      setClosesBy("");
      setClosesByDraft("");
      setClosesFrom("");
      setClosesFromDraft("");
    }
    setDeadlineFilter(next);
  }
  function changeClosesBy(next: string) {
    if (next === closesBy) return;
    beginFilterSearch();
    setClosesBy(next);
    if (next && deadlineFilter === "UNKNOWN") setDeadlineFilter("ALL");
  }
  function changeClosesFrom(next: string) {
    if (next === closesFrom) return;
    beginFilterSearch();
    setClosesFrom(next);
    if (next && deadlineFilter === "UNKNOWN") setDeadlineFilter("ALL");
  }
  function changeProvider(next: string) {
    if (next === providerFilter) return;
    beginFilterSearch();
    setProviderFilter(next);
  }
  function clearProvider() {
    setProviderDraft("");
    changeProvider("");
  }
  function clearProjectBudget() {
    beginFilterSearch();
    setProjectBudgetCzk("");
    setProjectBudgetDraft("");
    setBudgetValidation("");
  }
  function clearAllFilters() {
    beginFilterSearch();
    setStatusFilter("ALL");
    setInstrumentFilter("ALL");
    setProjectBudgetCzk("");
    setProjectBudgetDraft("");
    setBudgetValidation("");
    setProviderFilter("");
    setProviderDraft("");
    setDeadlineFilter("ALL");
    setClosesBy("");
    setClosesByDraft("");
    setClosesFrom("");
    setClosesFromDraft("");
  }
  const activeFilters = [
    instrumentFilter !== "ALL" ? { key: "instrument", label: `Typ financování: ${INSTRUMENT_LABELS[instrumentFilter]}`, clear: () => changeInstrument("ALL") } : null,
    projectBudgetCzk ? { key: "budget", label: `Náklady projektu: ${projectBudgetCzk} Kč`, clear: clearProjectBudget } : null,
    statusFilter !== "ALL" ? { key: "status", label: `Stav: ${statusLabel(statusFilter)}`, clear: () => changeStatus("ALL") } : null,
    providerFilter ? { key: "provider", label: `Poskytovatel: ${providerFilter}`, clear: clearProvider } : null,
    deadlineFilter !== "ALL" ? { key: "deadline", label: deadlineFilter === "KNOWN" ? "Termín: uveden" : "Termín: neuveden", clear: () => changeDeadline("ALL") } : null,
    closesBy ? { key: "closesBy", label: `Uzávěrka nejpozději: ${closesBy}`, clear: () => { setClosesByDraft(""); changeClosesBy(""); } } : null,
    closesFrom ? { key: "closesFrom", label: `Uzávěrka nejdříve: ${closesFrom}`, clear: () => { setClosesFromDraft(""); changeClosesFrom(""); } } : null,
  ].filter((item): item is { key: string; label: string; clear: () => void } => item !== null);

  useEffect(() => {
    if (!intent || demoState) return;

    const controller = new AbortController();
    moreController.current?.abort();
    seenCursors.current.clear();
    setData(null);
    setLoading(true);
    setError(null);
    setLoadingMore(false);
    setMoreError(null);

    searchGrants(intent, controller.signal, undefined, statusFilter === "ALL" ? undefined : statusFilter,
      deadlineFilter === "ALL" ? undefined : deadlineFilter, providerFilter || undefined, closesBy || undefined, sortOrder, closesFrom || undefined,
      instrumentFilter === "ALL" ? undefined : instrumentFilter, projectBudgetCzk || undefined)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (result.nextCursor) seenCursors.current.add(result.nextCursor);
        setData(result);
        setLoading(false);
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        setError(searchErrorMessage(reason));
        setLoading(false);
      });

    return () => { controller.abort(); moreController.current?.abort(); };
  }, [intent, demoState, statusFilter, deadlineFilter, providerFilter, closesBy, closesFrom, sortOrder, instrumentFilter, projectBudgetCzk, retryKey]);

  async function loadMore() {
    if (!data?.nextCursor || loadingMore) return;
    pendingPaginationFocus.current = document.activeElement === loadMoreButton.current;
    const cursor = data.nextCursor;
    const controller = new AbortController();
    moreController.current = controller;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await searchGrants(intent, controller.signal, cursor,
        statusFilter === "ALL" ? undefined : statusFilter,
        deadlineFilter === "ALL" ? undefined : deadlineFilter, providerFilter || undefined, closesBy || undefined, sortOrder, closesFrom || undefined,
        instrumentFilter === "ALL" ? undefined : instrumentFilter, projectBudgetCzk || undefined,
        new Set(data.results.map((grant) => grant.grantCallVersionId)),
        new Set(data.results.map((grant) => grant.grantCallId)),
        seenCursors.current,
        data.expandedTerms,
        data.results[data.results.length - 1]?.matchKind,
        data.results[data.results.length - 1]);
      if (controller.signal.aborted) return;
      if (page.nextCursor) seenCursors.current.add(page.nextCursor);
      setData((current) => {
        if (!current || current.nextCursor !== cursor) return current;
        return { ...current, nextCursor: page.nextCursor,
          results: [...current.results, ...page.results] };
      });
    } catch (reason) {
      if (!controller.signal.aborted) setMoreError(searchErrorMessage(reason));
    } finally {
      if (!controller.signal.aborted) setLoadingMore(false);
    }
  }

  // A detail return is a hint, not cached search data. Replay at most five fresh
  // cursor pages; changed results or a failed request never imply disappearance.
  useEffect(() => {
    const targetId = returnResult.current;
    if (!targetId || !data || loading || loadingMore || autoLoading.current) return;
    const found = data.results.some((grant) => grant.grantCallVersionId === targetId);
    if (found) {
      returnResult.current = null;
      const link = Array.from(document.querySelectorAll<HTMLAnchorElement>("a[data-result-id]"))
        .find((item) => item.dataset.resultId === targetId);
      const active = document.activeElement;
      if (!active || active === document.body || active === document.documentElement) link?.focus();
      setReturnNotice("Výsledek z detailu je znovu načtený z aktuálního vyhledávání.");
      return;
    }
    if (moreError || !data.nextCursor || returnPages.current >= 5) {
      returnResult.current = null;
      setReturnNotice("Původní výsledek se v načtených stránkách nepodařilo obnovit. Výzva se mohla v indexu změnit; můžete načíst další výsledky nebo upravit hledání.");
      return;
    }
    returnPages.current += 1;
    autoLoading.current = true;
    void loadMore().finally(() => { autoLoading.current = false; });
  }, [data, loading, loadingMore, moreError]);

  const editIntentHref = `/?intent=${encodeURIComponent(intent)}#project-intent`;

  if (demoState) {
    return (
      <div className="results-page">
        <header className="results-head">
          <p className="eyebrow">QA režim výsledků</p>
          <h1>{intent || "Testovací scénář výsledků"}</h1>
          <p className="results-lead">
            QA stav je zobrazen pouze kvůli explicitnímu parametru
            <code> demoState</code>. Nejde o běžný výsledek vyhledávání.
          </p>
        </header>
        <ResultStatePanel state={resultStateContent(demoState)} />
      </div>
    );
  }

  if (!intent) {
    return (
      <div className="results-page">
        <header className="results-head">
          <p className="eyebrow">Najít veřejnou podporu</p>
          <h1>Co chcete uskutečnit?</h1>
          <p className="results-lead">
            Začněte popisem záměru. Nemusíte znát název programu ani dotační
            terminologii.
          </p>
        </header>
        <a className="button button--primary button-link" href="/">
          Zadat záměr
        </a>
      </div>
    );
  }

  return (
    <div className="results-page">
      <header className="results-head">
        <p className="eyebrow">Výsledky pro váš záměr</p>
        <h1>{intent}</h1>
        <p className="results-lead">
          Hledáme v indexovaných výzvách veřejné podpory a používáme také širší pojmy
          z oborové ontologie. Relevance není totéž co způsobilost.
        </p>
        <details className="detail-section">
          <summary>Upravit záměr</summary>
          <form action="/hledat" method="get">
            <label htmlFor="results-intent">Popis záměru</label>
            <textarea id="results-intent" name="intent" rows={3} required minLength={5}
              maxLength={500} defaultValue={intent} />
            <p className="fine-print">Nové hledání začne bez současných filtrů a řazení.</p>
            <button className="button button--primary" type="submit">Hledat upravený záměr</button>
          </form>
        </details>
      </header>

      {returnNotice ? <p role="status" aria-live="polite">{returnNotice}</p> : null}
      {loading ? (
        <section className="next-action" aria-live="polite">
          <div>
            <p className="eyebrow">Vyhledáváme</p>
            <h2>Porovnáváme váš záměr s dostupnými výzvami.</h2>
            <p>Výsledek nebude doplněn žádnými modelovými nebo vymyšlenými daty.</p>
          </div>
          {retryKey > 0 ? (
            <button ref={retryLoadingButton} className="button button--primary" type="button"
              aria-disabled="true" aria-busy="true">
              Vyhledáváme znovu…
            </button>
          ) : null}
        </section>
      ) : null}

      {error ? (
        <section className="next-action" role="alert">
          <div>
            <p className="eyebrow">Vyhledávání není dostupné</p>
            <h2>Výsledky teď neumíme bezpečně zobrazit.</h2>
            <p>{error}</p>
          </div>
          <button ref={retryButton} className="button button--primary" type="button" onClick={(event) => {
            pendingRetryFocus.current = document.activeElement === event.currentTarget;
            pendingFilterFocus.current = activeFilters.length ? "summary" : null;
            setLoading(true);
            setError(null);
            setRetryKey((key) => key + 1);
          }}>
            Zkusit vyhledávání znovu
          </button>
          {activeFilters.length > 0 || sortOrder !== "RELEVANCE" ? (
            <a className="button button--secondary button-link"
              href={`/hledat?intent=${encodeURIComponent(intent)}`}>
              Zrušit filtry a zkusit hledání znovu
            </a>
          ) : null}
          <a className="button button--secondary button-link" href={editIntentHref}>
            Upravit záměr
          </a>
        </section>
      ) : null}

      {!loading && !error && data?.indexState === "EMPTY" ? (
        <section className="next-action" role="status">
          <div>
            <p className="eyebrow">Žádné vyhledatelné aktivní výzvy</p>
            <h2>Index teď neobsahuje aktuální vyhledatelné výzvy.</h2>
            <p>
              To není důkaz, že žádná podpora neexistuje. V databázi mohou zůstat
              starší nebo neaktivní záznamy; ověřte pokrytí zdrojů a zkuste to později.
            </p>
          </div>
          <a className="button button--secondary button-link" href="/pokryti">
            Zobrazit pokrytí zdrojů
          </a>
        </section>
      ) : null}

      {!loading &&
      !error &&
      data?.indexState === "READY" &&
      data.results.length === 0 && statusFilter === "ALL" && instrumentFilter === "ALL" && !projectBudgetCzk && deadlineFilter === "ALL" && !providerFilter && !closesBy && !closesFrom ? (
        <ResultStatePanel
          state={{
            ...resultStateContent("NO_RESULTS"),
            primaryHref: editIntentHref,
          }}
        />
      ) : null}

      {!loading && !error && data?.indexState === "READY" && (data.results.length > 0 || statusFilter !== "ALL" || instrumentFilter !== "ALL" || Boolean(projectBudgetCzk) || deadlineFilter !== "ALL" || Boolean(providerFilter) || Boolean(closesBy) || Boolean(closesFrom)) ? (
        <section aria-labelledby="results-title">
          <div className="section-heading">
            <div>
              <h2 id="results-title" tabIndex={-1}>Nalezené možnosti</h2>
              <p>
                Načtené výsledky: {data.results.length}. Další mohou být dostupné.
                Relevance není posouzením způsobilosti ani výše podpory.
                Stav a uvedený termín pocházejí ze zachycené verze: před podáním ověřte aktuální příjem žádostí a uzávěrku v oficiálních podmínkách.
              </p>
              <details className="detail-section">
                <summary>Jak fungují filtry, počty a řazení?</summary>
                <p>
                  Počet načtených výsledků není počet všech odpovídajících výzev.
                  Stav, dostupnost termínu, uzávěrka nejdříve, uzávěrka nejpozději, přesný název poskytovatele a typ financování se filtrují napříč všemi odpovídajícími aktivními výzvami.
                  Filtry data zahrnují zvolené kalendářní dny (UTC); neznámý termín v nich není zahrnut. Nezaručují, že výzva stále přijímá žádosti.
                  Když jsou počty dostupné, nápověda poskytovatelů zahrnuje shody i mimo načtenou stránku. Můžete zadat i jiný přesný název.
                  Rozpočet projektu filtruje pouze výzvy s doloženým grantovým scénářem v CZK a oběma hranicemi nákladů; není to výše dotace, potřeba vlastní hotovosti ani potvrzení osobní způsobilosti. Neznámé hranice z filtru vypadnou, nikoli jako zamítnutí žadatele.
                  Řazení podle uvedeného termínu platí pro všechny odpovídající výzvy před stránkováním; neznámé termíny zůstávají na konci. Způsobilost a financování se
                  vyhodnocují odděleně a nejsou zde doplňovány odhadem.
                </p>
              </details>
            </div>
            <a
              className="button button--secondary button-link"
              href={editIntentHref}
            >
              Změnit popis projektu
            </a>
          </div>

          <div className="filter-panel-shell"
            role={isMobile && mobileDialogOpen ? "dialog" : undefined}
            aria-modal={isMobile && mobileDialogOpen ? true : undefined}
            aria-labelledby={isMobile && mobileDialogOpen ? "filter-panel-title" : undefined}>
          <details className="filter-panel" ref={attachFilterPanel}
            onToggle={(event) => {
              // A detached panel can dispatch a delayed toggle after a new search
              // has mounted its replacement; never overwrite that panel's state.
              if (event.currentTarget !== filterPanel.current) return;
              if (window.matchMedia("(max-width: 800px)").matches) {
                mobileFiltersOpen.current = event.currentTarget.open;
                setMobileDialogOpen(event.currentTarget.open);
                if (!event.currentTarget.open) event.currentTarget.querySelector("summary")?.focus();
              }
            }}
            onKeyDown={(event) => {
              if (event.key === "Tab" && isMobile && mobileDialogOpen) {
                const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
                  "summary, button:not([disabled]), select:not([disabled]), input:not([disabled])",
                )).filter((control) => control.getClientRects().length > 0);
                const first = controls[0];
                const last = controls[controls.length - 1];
                if (event.shiftKey && document.activeElement === first) {
                  event.preventDefault();
                  last?.focus();
                } else if (!event.shiftKey && document.activeElement === last) {
                  event.preventDefault();
                  first?.focus();
                }
              }
              if (event.key !== "Escape" || !filterPanel.current?.open ||
                  !window.matchMedia("(max-width: 800px)").matches) return;
              event.preventDefault();
              closeMobileFilters();
            }}>
            <summary id="filter-panel-title" data-filter-focus="summary">Upravit filtry a řazení</summary>
            <button className="filter-panel__close" type="button" onClick={closeMobileFilters}>Zavřít filtry</button>
            <div className="result-filters" aria-label="Filtrovat výsledky">
            {data.facets === null ? <p className="fine-print" role="status">Počty pro filtry nejsou dostupné, protože hledání má příliš mnoho shod. Filtry můžete dál používat.</p> : null}
            <label>
              Typ financování
              <select aria-label="Typ financování" data-filter-focus="instrument" value={instrumentFilter}
                onChange={(event) => changeInstrument(event.target.value as InstrumentFilter)}>
                <option value="ALL">Všechny typy</option>
                {INSTRUMENT_OPTIONS.map((type) => <option key={type} value={type}>{INSTRUMENT_LABELS[type]}</option>)}
              </select>
            </label>
            <form onSubmit={(event) => { event.preventDefault(); applyProjectBudget(); }}>
              <label htmlFor="project-budget-filter">Náklady projektu (celé Kč)</label>
              <input id="project-budget-filter" data-filter-focus="budget-input" type="text" inputMode="numeric" autoComplete="off"
                maxLength={13} aria-describedby={budgetValidation ? "project-budget-help project-budget-error" : "project-budget-help"}
                aria-invalid={Boolean(budgetValidation)} value={projectBudgetDraft}
                onChange={(event) => { setProjectBudgetDraft(event.target.value); setBudgetValidation(""); }} />
              <button type="submit" data-filter-focus="budget-submit">Použít rozpočet projektu</button>
              <p id="project-budget-help" className="fine-print">Jen doložený interval nákladů grantového projektu v CZK. Nejde o dotaci ani posouzení způsobilosti. Prázdné pole filtr zruší.</p>
              {budgetValidation ? <p id="project-budget-error" role="alert">{budgetValidation}</p> : null}
            </form>
            <label>
              Stav výzvy
              <select
                aria-label="Stav výzvy"
                data-filter-focus="status"
                value={statusFilter}
                onChange={(event) => changeStatus(event.target.value as StatusFilter)}
              >
                <option value="ALL">Všechny aktivní stavy</option>
                {STATUS_OPTIONS.map((status) => (
                  <option key={status} value={status}>
                    {statusLabel(status)}{data.facets ? ` (${data.facets.status[status]})` : ""}
                  </option>
                ))}
              </select>
            </label>
            <form onSubmit={(event) => { event.preventDefault(); changeProvider(providerDraft.trim()); }}>
              <label htmlFor="provider-filter">Přesný název poskytovatele</label>
              <input id="provider-filter" data-filter-focus="provider-input" type="text" list="search-providers" maxLength={200}
                value={providerDraft} onChange={(event) => setProviderDraft(event.target.value)} />
              <datalist id="search-providers">
                {providerOptions.map((provider) => <option key={provider.name} value={provider.name} />)}
              </datalist>
              <button type="submit" data-filter-focus="provider-submit">Použít poskytovatele</button>
              <p className="fine-print provider-facet-note">{data.facets
                ? `Dostupní poskytovatelé pro ostatní filtry: ${providerOptions.map((item) => `${item.name} (${item.count})`).join(", ") || "žádní"}.`
                : "Nápověda poskytovatelů není dostupná. Zadejte přesný název ručně."}
                {data.facets?.providersTruncated ? " Zobrazeno prvních 20; další poskytovatelé mohou odpovídat. Zadejte jejich přesný název." : ""}</p>
            </form>
            <label>
              Termín podání
              <select aria-label="Termín podání" data-filter-focus="deadline" value={deadlineFilter}
                onChange={(event) => changeDeadline(event.target.value as "ALL" | "KNOWN" | "UNKNOWN")}>
                <option value="ALL">Všechny termíny</option>
                <option value="KNOWN">Termín uveden{data.facets ? ` (${data.facets.deadline.KNOWN})` : ""}</option>
                <option value="UNKNOWN">Termín neuveden{data.facets ? ` (${data.facets.deadline.UNKNOWN})` : ""}</option>
              </select>
            </label>
            <form onSubmit={(event) => { event.preventDefault(); changeClosesBy(closesByDraft); }}>
              <label htmlFor="closes-by-filter">Uzávěrka nejpozději (včetně dne, UTC)</label>
              <input id="closes-by-filter" data-filter-focus="closes-by-input" type="date" value={closesByDraft}
                min={closesFrom || undefined}
                onChange={(event) => setClosesByDraft(event.target.value)} />
              <button type="submit" data-filter-focus="closes-by-submit">Použít datum uzávěrky</button>
            </form>
            <form onSubmit={(event) => { event.preventDefault(); changeClosesFrom(closesFromDraft); }}>
              <label htmlFor="closes-from-filter">Uzávěrka nejdříve (včetně dne, UTC)</label>
              <input id="closes-from-filter" data-filter-focus="closes-from-input" type="date" value={closesFromDraft}
                max={closesBy || undefined}
                onChange={(event) => setClosesFromDraft(event.target.value)} />
              <button type="submit" data-filter-focus="closes-from-submit">Použít datum od</button>
            </form>
            <label>
              Řazení všech odpovídajících výsledků
              <select aria-label="Řazení všech odpovídajících výsledků" data-filter-focus="sort" value={sortOrder}
                onChange={(event) => changeSort(event.target.value as "RELEVANCE" | "DEADLINE" | "DEADLINE_LATEST")}>
                <option value="RELEVANCE">Původní pořadí relevance</option>
                <option value="DEADLINE">Nejbližší uvedený termín</option>
                <option value="DEADLINE_LATEST">Nejpozdější uvedený termín</option>
              </select>
            </label>
            <p className="fine-print">Termín bez uvedeného data není považován za prošlý ani za otevřený.</p>
            </div>
          </details>
          </div>
          {activeFilters.length > 0 ? (
            <div className="active-filters" aria-label="Aktivní filtry">
              {activeFilters.map((filter) => (
                <button key={filter.key} type="button" className="filter-chip"
                  onClick={filter.clear} aria-label={`Zrušit filtr ${filter.label}`}>
                  {filter.label} ×
                </button>
              ))}
              <button type="button" className="filter-reset" onClick={clearAllFilters}>Zrušit všechny filtry</button>
            </div>
          ) : null}

          {filteredResults.length === 0 ? (
            <div className="filter-empty" role="status">
              <p>{filteredEmptyMessage(projectBudgetCzk)}</p>
              {projectBudgetCzk ? (
                <button type="button" className="button button--secondary" onClick={clearProjectBudget}>
                  Zrušit pouze filtr nákladů projektu
                </button>
              ) : null}
              <button type="button" className="button button--secondary" onClick={clearAllFilters}>
                Zrušit všechny filtry a hledat znovu
              </button>
            </div>
          ) : null}

          <div className="results-list">
            {filteredResults.map((grant) => (
              <article className="grant-card" key={grant.grantCallVersionId}>
                <div className="grant-card__top">
                  <div>
                    <StatusBadge kind="info" label={statusLabel(grant.status)} />
                    <h3>{grant.title}</h3>
                    <p>{grant.providerName}</p>
                  </div>
                  <span className="match-label">
                    {grant.matchKind === "DIRECT"
                      ? "Přímá tematická shoda"
                      : "Nalezeno přes širší význam"}
                  </span>
                </div>

                {grant.summary ? (
                  <p className="results-lead">{grant.summary}</p>
                ) : null}
                {grant.status === "OPEN" ? <p className="fine-print">{OPEN_STATUS_NOTE}</p> : null}

                <div className="grant-grid">
                  <section>
                    <h4>Proč ji vidíte</h4>
                    <ul className="reason-list">
                      <li>
                        <StatusBadge
                          kind="success"
                          label={
                            grant.matchKind === "DIRECT"
                              ? "Text výzvy odpovídá slovům vašeho záměru"
                              : "Výzva odpovídá širším pojmům odvozeným z vašeho záměru"
                          }
                        />
                        {grant.matchedExcerpt ? (
                          <p>Ve vyhledávaných údajích se našel text „{grant.matchedExcerpt}“.</p>
                        ) : null}
                      </li>
                      <li>
                        <StatusBadge
                          kind="unknown"
                          label="Způsobilost konkrétního žadatele zatím není v tomto výsledku vyhodnocena"
                        />
                      </li>
                    </ul>
                  </section>

                  <section className="facts">
                    <h4>Rychlý přehled</h4>
                    <dl>
                      <div>
                        <dt>Stav</dt>
                        <dd>{statusLabel(grant.status)}</dd>
                      </div>
                      <div>
                        <dt>Termín podání</dt>
                        <dd>{deadlineTime(grant.submissionCloseAt)}</dd>
                      </div>
                      <div>
                        <dt>Poskytovatel</dt>
                        <dd>{grant.providerName}</dd>
                      </div>
                    </dl>
                    <SearchProvenance capturedAt={grant.capturedAt} verificationStatus={grant.verificationStatus} />
                    {sourceDeadlineNeedsReview(grant.submissionCloseAt) ? (
                      <p className="fine-print" role="note">
                        Zdroj uvádí termín, ale jeho formát nelze automaticky ověřit. Ověřte uzávěrku v oficiálních podmínkách; nejde o potvrzené datum.
                      </p>
                    ) : null}
                  </section>
                </div>

                <div className="grant-card__actions">
                  <a
                    className="button button--primary button-link"
                    href={`/dotace/${encodeURIComponent(grant.grantCallId)}?${detailSearchQuery}&returnResult=${encodeURIComponent(grant.grantCallVersionId)}`}
                    data-result-id={grant.grantCallVersionId}
                    aria-label={`Zobrazit detail: ${grant.title}`}
                  >
                    Zobrazit detail
                  </a>
                  {safeOfficialUrl(grant.officialDetailUrl) ? (
                    <a
                      className="button button--secondary button-link"
                      href={safeOfficialUrl(grant.officialDetailUrl)!}
                      aria-label={`Oficiální zdroj: ${grant.title} (otevře se v nové kartě)`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Oficiální zdroj ↗
                    </a>
                  ) : null}
                </div>
                {!safeOfficialUrl(grant.officialDetailUrl) ? (
                  <p className="fine-print" role="note">
                    Přímý odkaz na oficiální stránku této výzvy není dostupný. Ověřte údaje
                    a dostupné zdroje v detailu; chybějící odkaz neznamená zrušení výzvy.
                  </p>
                ) : null}

                <RelevanceFeedback
                  grantCallVersionId={grant.grantCallVersionId}
                  grantTitle={grant.title}
                  matcherVersion="fts-ontology-v1"
                />
              </article>
            ))}
          </div>
          <div ref={paginationStatus} tabIndex={-1} aria-live="polite" role="status">
            Načteno {data.results.length} výsledků{data.nextCursor ? "; další mohou být dostupné." : "."}
          </div>
          {moreError ? <p role="alert">Další výsledky se nepodařilo načíst. Dosud načtené výsledky zůstávají zobrazené. {moreError}</p> : null}
          {data.nextCursor ? (
            <button ref={loadMoreButton} className="button button--secondary" type="button" onClick={loadMore}
              aria-disabled={loadingMore} aria-busy={loadingMore}>
              {loadingMore ? "Načítáme další výsledky…" : moreError ? "Zkusit načíst další znovu" : "Načíst další výsledky"}
            </button>
          ) : null}
        </section>
      ) : null}

      {data?.expandedTerms.length ? (
        <details className="detail-section">
          <summary>Jaké širší pojmy Maják použil?</summary>
          <p>{data.expandedTerms.join(" · ")}</p>
        </details>
      ) : null}
    </div>
  );
}
