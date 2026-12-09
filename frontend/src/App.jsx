import { useEffect, useMemo, useRef, useState } from "react";

const NAV_ITEMS = [
  { id: "overview", label: "Library Overview", icon: "⌂" },
  { id: "requests", label: "Reader Requests", icon: "▤" },
  { id: "books", label: "Book Catalog", icon: "▣" },
  { id: "moods", label: "Moods & Atmospheres", icon: "◌" },
  { id: "keywords", label: "Keywords", icon: "⌕" },
  { id: "lab", label: "Recommendation Lab", icon: "⚗" },
  { id: "analytics", label: "Analytics", icon: "⌁" },
  { id: "ai-insights", label: "AI Insights", icon: "✧" },
  { id: "ai-librarian", label: "AI Librarian", icon: "⚿" },
  { id: "settings", label: "Settings", icon: "⚙" },
];

const PAGE_COPY = {
  overview: ["THE ARCHIVE", "The Library Archives", "Explore the stories, moods and reading preferences of your community."],
  requests: ["READER JOURNAL", "Reader's Journal", "A living register of every story your readers are seeking."],
  books: ["THE COLLECTION", "Books in the Archive", "Books returned by the mood catalog currently available through the API."],
  moods: ["ATMOSPHERES", "Moods & Atmospheres", "The feelings kept in the archive and used by the recommendation catalog."],
  keywords: ["INDEX OF TERMS", "Keywords", "A measured view of the words recorded by the service."],
  lab: ["THE READING ROOM", "Recommendation Lab", "Explore the books connected to a selected mood in the catalog."],
  analytics: ["ARCHIVE LEDGER", "Analytics", "A live summary of requests, catalog size and recommendation outcomes."],
  "ai-insights": ["AI INSIGHTS", "Reading preferences", "A careful analysis of the moods, genres and stories readers seek."],
  "ai-librarian": ["THE READING ROOM", "AI Librarian", "Ask for a story, explore the catalog and continue your conversation."],
  settings: ["THE DESK", "Settings", "Administrative preferences for The Secret Library."],
};

const CHAT_STORAGE_KEY = "secret-library-ai-chat";

function readStoredChat() {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(CHAT_STORAGE_KEY) || "null");
    if (!saved || !Array.isArray(saved.messages)) return { threadId: null, messages: [] };
    const messages = saved.messages.filter((item) =>
      (item?.role === "user" || item?.role === "assistant") && typeof item.content === "string"
    ).slice(-60);
    return {
      threadId: typeof saved.threadId === "string" && saved.threadId.length <= 255 ? saved.threadId : null,
      messages,
    };
  } catch {
    return { threadId: null, messages: [] };
  }
}

async function readJson(response) {
  let data;
  try {
    data = await response.json();
  } catch {
    const error = new Error("INVALID_RESPONSE_JSON");
    error.status = response.status;
    throw error;
  }
  if (!response.ok) {
    const error = new Error(typeof data?.detail === "string" ? data.detail : "BACKEND_ERROR");
    error.status = response.status;
    throw error;
  }
  return data;
}

function Loading({ label = "Opening the archive" }) {
  return (
    <div className="loading-state" role="status" aria-label={label}>
      <span className="skeleton-line skeleton-line--wide" />
      <span className="skeleton-line" />
      <span className="skeleton-line skeleton-line--short" />
    </div>
  );
}

function ErrorState({ message, onRetry, title = "The archive could not be reached" }) {
  return (
    <div className="notice notice--error" role="alert">
      <span className="notice-mark">!</span>
      <div><strong>{title}</strong><p>{message}</p></div>
      {onRetry && <button className="button button--quiet" onClick={onRetry}>Try again</button>}
    </div>
  );
}

function EmptyState({ seal = "✧", title, children }) {
  return (
    <div className="empty-state">
      <span className="empty-seal" aria-hidden="true">{seal}</span>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

function renderChatInline(text) {
  const parts = text.split(/(\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\*\*[^*]+\*\*)/g);
  return parts.map((part, index) => {
    const link = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
    if (link) return <a key={`link-${index}`} href={link[2]} target="_blank" rel="noopener noreferrer">{link[1]}</a>;
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={`bold-${index}`}>{part.slice(2, -2)}</strong>;
    return part;
  });
}

function ChatAnswer({ content }) {
  const lines = content.replace(/\\([*_-])/g, "$1").split("\n");
  const blocks = [];
  for (let index = 0; index < lines.length;) {
    if (!lines[index].trim()) { index += 1; continue; }
    if (/^\s*[-*]\s+/.test(lines[index])) {
      const items = [];
      while (index < lines.length && /^\s*[-*]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^\s*[-*]\s+/, ""));
        index += 1;
      }
      blocks.push(<ul key={`list-${index}`}>{items.map((item, itemIndex) => <li key={itemIndex}>{renderChatInline(item)}</li>)}</ul>);
      continue;
    }
    const paragraph = [];
    while (index < lines.length && lines[index].trim() && !/^\s*[-*]\s+/.test(lines[index])) {
      paragraph.push(lines[index].trim());
      index += 1;
    }
    blocks.push(<p key={`paragraph-${index}`}>{renderChatInline(paragraph.join(" "))}</p>);
  }
  return <div className="chat-answer">{blocks}</div>;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function MetricCard({ icon, label, value, detail, accent = "gold" }) {
  return (
    <article className="metric-card">
      <span className={`metric-icon metric-icon--${accent}`} aria-hidden="true">{icon}</span>
      <span className="metric-label">{label}</span>
      <strong className="metric-value">{value ?? "—"}</strong>
      <small>{detail}</small>
    </article>
  );
}

function SectionHeading({ eyebrow, title, subtitle, action }) {
  return (
    <div className="section-heading">
      <div><p className="eyebrow">{eyebrow}</p><h2>{title}</h2>{subtitle && <p className="section-subtitle">{subtitle}</p>}</div>
      {action}
    </div>
  );
}

function Modal({ title, onClose, children }) {
  useEffect(() => {
    const onKeyDown = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="detail-modal" role="dialog" aria-modal="true" aria-label={title}>
        <button className="modal-close" onClick={onClose} aria-label="Close details">×</button>
        {children}
      </section>
    </div>
  );
}

function RequestTable({ rows, onOpen }) {
  if (!rows.length) {
    return <EmptyState seal="⌕" title="No entries in this part of the journal">Try changing the filters, or wait for a reader's next request.</EmptyState>;
  }
  return (
    <div className="table-scroll">
      <table>
        <thead><tr><th>READER</th><th>MOOD / REQUEST</th><th>GENRE / KEYWORDS</th><th>RECOMMENDED BOOKS</th><th>DATE</th><th><span className="sr-only">Details</span></th></tr></thead>
        <tbody>{rows.map((search) => (
          <tr key={search.id}>
            <td><div className="reader-cell"><span className="reader-seal">{(search.username || "R").replace(/^@/, "").slice(0, 1).toUpperCase()}</span><div><strong>{search.username ? `@${search.username.replace(/^@/, "")}` : "Anonymous reader"}</strong><small>Entry №{search.id}</small></div></div></td>
            <td><div className="mood-cell">{search.matched_mood && <span className="tag tag--mood">{search.matched_mood}</span>}<span className="request-quote">“{search.mood_text}”</span></div></td>
            <td><div className="preference-cell"><span>{search.genre_text || <i>Genre not recorded</i>}</span><span>{search.keyword_text || <i>Keyword not recorded</i>}</span></div></td>
            <td>{search.recommendations?.length ? <div className="recommendation-list">{search.recommendations.map((book, index) => <span key={`${book.title}-${index}`}><strong>{book.title}</strong>{book.author && <small>{book.author}</small>}</span>)}</div> : <span className="no-result"><i className="status-dot" />No books found</span>}</td>
            <td className="date-cell">{formatDate(search.created_at)}</td>
            <td><button className="icon-button" onClick={() => onOpen(search)} aria-label={`Open request ${search.id} details`}>↗</button></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function InsightList({ title, icon, items = [], lead, notes = [], className = "" }) {
  return (
    <article className={`insight-card ${className}`}>
      <h3><span aria-hidden="true">{icon}</span>{title}</h3>
      {lead && <p className="insight-lead">{lead}</p>}
      {items.length ? <ul>{items.map((item, index) => <li key={`${title}-${index}`}>{item}</li>)}</ul> : !lead && !notes.length && <p className="insight-empty">No findings in the available records.</p>}
      {notes.map((note) => <div className="insight-note" key={note.title}><strong>{note.title}</strong>{note.items.length ? <ul>{note.items.map((item, index) => <li key={`${note.title}-${index}`}>{item}</li>)}</ul> : <p className="insight-empty">No items to report.</p>}</div>)}
    </article>
  );
}

export default function App() {
  const [activeSection, setActiveSection] = useState("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [stats, setStats] = useState(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsError, setStatsError] = useState("");
  const [statsReload, setStatsReload] = useState(0);
  const [searches, setSearches] = useState([]);
  const [searchesLoading, setSearchesLoading] = useState(true);
  const [searchesError, setSearchesError] = useState("");
  const [searchReload, setSearchReload] = useState(0);
  const [moods, setMoods] = useState([]);
  const [moodsLoading, setMoodsLoading] = useState(true);
  const [moodsError, setMoodsError] = useState("");
  const [moodsReload, setMoodsReload] = useState(0);
  const [selectedMoodId, setSelectedMoodId] = useState("");
  const [result, setResult] = useState(null);
  const [resultLoading, setResultLoading] = useState(false);
  const [resultError, setResultError] = useState("");
  const [resultReload, setResultReload] = useState(0);
  const [catalogEntries, setCatalogEntries] = useState([]);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState("");
  const [catalogReload, setCatalogReload] = useState(0);
  const [userFilter, setUserFilter] = useState("");
  const [moodFilter, setMoodFilter] = useState("");
  const [genreFilter, setGenreFilter] = useState("");
  const [dateOrder, setDateOrder] = useState("newest");
  const [selectedRequest, setSelectedRequest] = useState(null);
  const [selectedBook, setSelectedBook] = useState(null);
  const [insightsState, setInsightsState] = useState({ status: "idle", data: null, error: "" });
  const [chatSession, setChatSession] = useState(readStoredChat);
  const [chatDraft, setChatDraft] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [chatError, setChatError] = useState("");
  const chatHistoryRef = useRef(null);
  const chatRequestInFlight = useRef(false);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(chatSession));
    } catch {
      // The current chat remains usable if browser storage is unavailable.
    }
  }, [chatSession]);

  useEffect(() => {
    chatHistoryRef.current?.scrollTo({ top: chatHistoryRef.current.scrollHeight, behavior: "smooth" });
  }, [chatSession.messages, chatBusy]);

  useEffect(() => {
    const syncSectionFromHash = () => {
      const section = window.location.hash.slice(1);
      setActiveSection(PAGE_COPY[section] ? section : "overview");
    };
    syncSectionFromHash();
    window.addEventListener("hashchange", syncSectionFromHash);
    return () => window.removeEventListener("hashchange", syncSectionFromHash);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setStatsLoading(true);
    setStatsError("");
    fetch("/api/summary", { signal: controller.signal }).then(readJson).then(setStats)
      .catch((error) => { if (error.name !== "AbortError") setStatsError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setStatsLoading(false); });
    return () => controller.abort();
  }, [statsReload]);

  useEffect(() => {
    const controller = new AbortController();
    setSearchesLoading(true);
    setSearchesError("");
    fetch("/api/mood-searches?limit=500", { signal: controller.signal }).then(readJson)
      .then((data) => { if (!Array.isArray(data)) throw new Error("The API returned an invalid journal."); setSearches(data); })
      .catch((error) => { if (error.name !== "AbortError") setSearchesError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setSearchesLoading(false); });
    return () => controller.abort();
  }, [searchReload]);

  useEffect(() => {
    const controller = new AbortController();
    setMoodsLoading(true);
    setMoodsError("");
    fetch("/api/users-mood", { signal: controller.signal }).then(readJson)
      .then((data) => {
        if (!Array.isArray(data)) throw new Error("The API returned an invalid mood list.");
        setMoods(data);
        setSelectedMoodId((current) => current && data.some((mood) => String(mood.id) === current) ? current : data.length ? String(data[0].id) : "");
      })
      .catch((error) => { if (error.name !== "AbortError") setMoodsError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setMoodsLoading(false); });
    return () => controller.abort();
  }, [moodsReload]);

  useEffect(() => {
    if (!selectedMoodId) { setResult(null); setResultLoading(false); return undefined; }
    const controller = new AbortController();
    setResultLoading(true);
    setResultError("");
    fetch(`/api/result?mood_id=${encodeURIComponent(selectedMoodId)}`, { signal: controller.signal }).then(readJson).then(setResult)
      .catch((error) => { if (error.name !== "AbortError") setResultError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setResultLoading(false); });
    return () => controller.abort();
  }, [selectedMoodId, resultReload]);

  useEffect(() => {
    if (activeSection !== "books" || !moods.length || catalogEntries.length) return undefined;
    const controller = new AbortController();
    setCatalogLoading(true);
    setCatalogError("");
    Promise.all(moods.map((mood) => fetch(`/api/result?mood_id=${encodeURIComponent(mood.id)}`, { signal: controller.signal })
      .then(readJson).then((data) => ({ mood: data.mood, books: data.books || [] }))))
      .then((collections) => {
        const byBook = new Map();
        collections.forEach(({ mood, books }) => books.forEach((book) => {
          const key = `${book.title}\u0000${book.author || ""}`;
          const entry = byBook.get(key) || { ...book, moods: [] };
          entry.moods.push(mood);
          byBook.set(key, entry);
        }));
        setCatalogEntries([...byBook.values()].sort((a, b) => a.title.localeCompare(b.title)));
      })
      .catch((error) => { if (error.name !== "AbortError") setCatalogError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setCatalogLoading(false); });
    return () => controller.abort();
  }, [activeSection, moods, catalogEntries.length, catalogReload]);

  const filteredSearches = useMemo(() => {
    const query = userFilter.trim().replace(/^@/, "").toLocaleLowerCase();
    return [...searches].filter((search) => {
      const matchesUser = !query || (search.username || "").toLocaleLowerCase().includes(query);
      const matchesMood = !moodFilter || (search.matched_mood || search.mood_text || "").toLocaleLowerCase() === moodFilter.toLocaleLowerCase();
      const matchesGenre = !genreFilter || (search.genre_text || "").toLocaleLowerCase() === genreFilter.toLocaleLowerCase();
      return matchesUser && matchesMood && matchesGenre;
    }).sort((a, b) => {
      const delta = new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
      return dateOrder === "newest" ? -delta : delta;
    });
  }, [searches, userFilter, moodFilter, genreFilter, dateOrder]);

  const moodOptions = useMemo(() => [...new Set(searches.map((item) => item.matched_mood || item.mood_text).filter(Boolean))].sort(), [searches]);
  const genreOptions = useMemo(() => [...new Set(searches.map((item) => item.genre_text).filter(Boolean))].sort(), [searches]);
  const page = PAGE_COPY[activeSection];
  const hasApiError = Boolean(statsError || searchesError || moodsError);
  const apiBusy = statsLoading || searchesLoading || moodsLoading;
  const apiStatus = hasApiError ? "Connection issue" : apiBusy ? "Checking archive" : "Archive connected";

  function navigate(section) {
    setActiveSection(section);
    if (window.location.hash !== `#${section}`) window.location.hash = section;
    setMobileNavOpen(false);
    setSelectedRequest(null);
    setSelectedBook(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function refreshArchive() {
    setStatsReload((key) => key + 1);
    setSearchReload((key) => key + 1);
    setMoodsReload((key) => key + 1);
    setCatalogEntries([]);
    setCatalogReload((key) => key + 1);
  }

  async function analyzeReadingTrends() {
    setInsightsState({ status: "loading", data: null, error: "" });
    try {
      const data = await fetch("/api/ai/analyze-reading-trends", { method: "POST" }).then(readJson);
      if (data.status === "insufficient_data") {
        const requestCount = data.metrics?.request_count;
        setInsightsState({
          status: "empty",
          data,
          error: "",
          emptyTitle: requestCount === 0 ? "У базі ще немає читацьких запитів" : "Недостатньо даних для надійного аналізу",
          emptyMessage: requestCount === 0
            ? "Коли з’являться користувацькі запити, запустіть аналіз знову."
            : "Запити є, але наявних даних поки недостатньо для змістовних висновків. Спробуйте пізніше.",
        });
        return;
      }
      const analysis = data.analysis;
      const listFields = ["popular_moods", "popular_genres", "top_keywords", "reader_insights", "recommendation_issues", "advice", "facts", "hypotheses", "caveats"];
      const metricFields = ["request_count", "book_count", "recommended_request_count", "no_result_request_count"];
      const validMetrics = data.metrics && metricFields.every((key) => Number.isInteger(data.metrics[key]) && data.metrics[key] >= 0);
      const validAnalysis = analysis && typeof analysis.summary === "string" &&
        listFields.every((key) => Array.isArray(analysis[key]) && analysis[key].every((item) => typeof item === "string"));
      if (data.status !== "completed" || !validMetrics || !validAnalysis) {
        const error = new Error("INVALID_ANALYSIS_JSON");
        error.status = 502;
        throw error;
      }
      setInsightsState({ status: "success", data, error: "" });
    } catch (error) {
      const message = typeof error?.message === "string" ? error.message : "";
      const status = error?.status;
      const messageIs = (part) => message.toLocaleLowerCase().includes(part.toLocaleLowerCase());
      const errorDetails = messageIs("OPENAI_API_KEY")
        ? { errorTitle: "AI-аналіз не налаштовано", error: "Сервіс AI-аналізу ще не налаштований. Зверніться до адміністратора, щоб увімкнути його." }
        : status === 504 || messageIs("timed out")
          ? { errorTitle: "Аналіз триває довше, ніж очікувалося", error: "Не вдалося отримати відповідь вчасно. Спробуйте запустити аналіз ще раз." }
          : status === 503 && messageIs("database")
            ? { errorTitle: "Не вдалося відкрити архів", error: "Не вдалося завантажити читацькі дані. Спробуйте пізніше." }
            : status === 503
              ? { errorTitle: "AI-сервіс тимчасово недоступний", error: "Не вдалося з’єднатися із сервісом аналізу. Спробуйте пізніше." }
              : messageIs("invalid") || messageIs("JSON") || messageIs("structured")
                ? { errorTitle: "Не вдалося сформувати результат аналізу", error: "Сервіс повернув результат у неочікуваному форматі. Спробуйте ще раз." }
                : status === 502
                  ? { errorTitle: "Не вдалося завершити запит до AI", error: "Сервіс аналізу не зміг обробити запит. Спробуйте ще раз трохи пізніше." }
                  : status === 503 || status === undefined
                    ? { errorTitle: "Backend тимчасово недоступний", error: "Не вдалося зв’язатися з архівом. Перевірте з’єднання та спробуйте ще раз." }
                    : { errorTitle: "Не вдалося виконати аналіз", error: "Виникла помилка під час аналізу. Спробуйте ще раз." };
      setInsightsState({ status: "error", data: null, ...errorDetails });
    }
  }

  async function sendChatTurn(value, addUserMessage = true) {
    const message = value.trim();
    if (!message) {
      setChatError("Введіть повідомлення перед надсиланням.");
      return;
    }
    if (message.length > 4000) {
      setChatError("Повідомлення не може перевищувати 4000 символів.");
      return;
    }
    if (chatRequestInFlight.current || chatBusy) return;
    chatRequestInFlight.current = true;
    if (addUserMessage) {
      setChatSession((current) => ({
        ...current,
        messages: [...current.messages, { role: "user", content: message }].slice(-60),
      }));
    }
    setChatDraft("");
    setChatError("");
    setChatBusy(true);
    try {
      const data = await fetch("/api/ai/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, thread_id: chatSession.threadId }),
      }).then(readJson);
      if (typeof data?.message !== "string" || !data.message.trim() || typeof data?.thread_id !== "string") {
        throw new Error("INVALID_CHAT_RESPONSE");
      }
      setChatSession((current) => ({
        threadId: data.thread_id,
        messages: [...current.messages, { role: "assistant", content: data.message.trim() }].slice(-60),
      }));
    } catch (error) {
      const messageText = error?.status === 429
        ? "Забагато повідомлень за короткий час. Зачекайте й спробуйте знову."
        : error?.status === 409
          ? "У цьому діалозі вже готується відповідь. Дочекайтеся її перед наступним повідомленням."
        : error?.message === "INVALID_RESPONSE_JSON" || error?.message === "INVALID_CHAT_RESPONSE"
          ? "Сервіс повернув відповідь у неочікуваному форматі. Спробуйте ще раз."
          : error?.message || "Не вдалося зв’язатися з AI Librarian. Перевірте з’єднання й повторіть спробу.";
      setChatError(messageText);
    } finally {
      chatRequestInFlight.current = false;
      setChatBusy(false);
    }
  }

  function startNewChat() {
    setChatSession({ threadId: null, messages: [] });
    setChatDraft("");
    setChatError("");
  }

  function retryLastChatTurn() {
    const lastUserMessage = [...chatSession.messages].reverse().find((item) => item.role === "user");
    if (lastUserMessage) sendChatTurn(lastUserMessage.content, false);
  }

  const nav = (
    <>
      <div className="brand-lockup"><span className="brand-seal" aria-hidden="true">⚿</span><span><strong>THE SECRET<br />LIBRARY</strong><small>Archives of Stories &amp; Moods</small></span></div>
      <div className="sidebar-rule"><span>PRIVATE COLLECTION</span></div>
      <nav className="primary-nav" aria-label="Main navigation">
        {NAV_ITEMS.map((item) => <button key={item.id} className={`nav-item ${activeSection === item.id ? "is-active" : ""}`} onClick={() => navigate(item.id)} aria-current={activeSection === item.id ? "page" : undefined}><span className="nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span>{item.id === "requests" && searches.length > 0 && <small>{searches.length}</small>}</button>)}
      </nav>
      <div className="sidebar-bottom"><div className="connection-line"><span className={`connection-dot ${hasApiError ? "is-error" : apiBusy ? "is-pending" : ""}`} />{apiStatus}</div><div className="profile-block"><span className="profile-seal">E</span><div><strong>Archive Keeper</strong><small>Administrator</small></div><span className="profile-more">⌄</span></div></div>
    </>
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">{nav}</aside>
      {mobileNavOpen && <div className="mobile-nav-backdrop" onClick={() => setMobileNavOpen(false)}><aside className="sidebar sidebar--mobile" onClick={(event) => event.stopPropagation()}>{nav}</aside></div>}
      <main className="main-content">
        <header className="topbar">
          <button className="mobile-menu-button" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation">☰</button>
          <div className="breadcrumbs"><span>THE SECRET LIBRARY</span><i>/</i>{page[0]}</div>
          <div className="topbar-actions"><span className="today-stamp">PRIVATE ARCHIVE <i>✦</i></span><button className="button button--quiet top-refresh" onClick={refreshArchive}><span>↻</span> Refresh archive</button></div>
        </header>

        <div className="page-wrap">
          <section className="page-intro"><div><p className="eyebrow">{page[0]}</p><h1>{page[1]}</h1><p className="page-subtitle">{page[2]}</p></div><div className="intro-stamp"><span>EXBOOKW</span><strong>✦</strong><small>EST. IN STORIES</small></div></section>

          {activeSection === "overview" && <>
            <section className="stats-grid" aria-label="Library summary">
              {statsError ? <div className="span-all"><ErrorState message={statsError} onRetry={() => setStatsReload((key) => key + 1)} /></div> : statsLoading ? <><Loading /><Loading /><Loading /><Loading /></> : <>
                <MetricCard icon="⌕" label="Reader Requests" value={stats?.request_count} detail="All recorded reader entries" />
                <MetricCard icon="▣" label="Books in Archive" value={stats?.book_count} detail="Titles in the book collection" accent="paper" />
                <MetricCard icon="◌" label="Moods & Keywords" value={`${stats?.mood_count ?? "—"} / ${stats?.keyword_count ?? "—"}`} detail="Unique moods / unique keywords" accent="burgundy" />
                <MetricCard icon="✦" label="Successful Recommendations" value={stats?.recommended_request_count} detail="Requests with one or more books" accent="green" />
              </>}
            </section>
            <section className="panel journal-panel">
              <SectionHeading eyebrow="RECENTLY ENTERED" title="Reader's Journal" subtitle="The latest requests, kept in order of arrival." action={<button className="button button--quiet" onClick={() => navigate("requests")}>Open journal <span>↗</span></button>} />
              {searchesLoading ? <Loading label="Loading reader journal" /> : searchesError ? <ErrorState message={searchesError} onRetry={() => setSearchReload((key) => key + 1)} /> : <RequestTable rows={searches.slice(0, 5)} onOpen={setSelectedRequest} />}
              <div className="panel-footnote"><span>✦</span> {stats?.no_result_request_count ?? "—"} requests currently have no recorded recommendations</div>
            </section>
            <section className="welcome-note"><span className="note-key">⚿</span><div><p className="eyebrow">A NOTE FROM THE ARCHIVE</p><p>Every request holds a small clue to what a reader is looking for. Follow the trail through their chosen moods, words and stories.</p></div></section>
          </>}

          {activeSection === "requests" && <section className="panel journal-panel">
            <SectionHeading eyebrow="READER JOURNAL" title="Requests & recommendations" subtitle="Search, filter and inspect recent reader entries." action={<button className="button button--gold" onClick={refreshArchive}><span>↻</span> Refresh</button>} />
            <div className="filter-bar"><label className="search-field"><span>⌕</span><input value={userFilter} onChange={(event) => setUserFilter(event.target.value)} placeholder="Search by username" aria-label="Search by username" /></label>
              <label><span className="sr-only">Filter by mood</span><select value={moodFilter} onChange={(event) => setMoodFilter(event.target.value)}><option value="">All moods</option>{moodOptions.map((mood) => <option key={mood}>{mood}</option>)}</select></label>
              <label><span className="sr-only">Filter by genre</span><select value={genreFilter} onChange={(event) => setGenreFilter(event.target.value)}><option value="">All genres</option>{genreOptions.map((genre) => <option key={genre}>{genre}</option>)}</select></label>
              <button className="button button--quiet sort-button" onClick={() => setDateOrder((value) => value === "newest" ? "oldest" : "newest")}>Date: {dateOrder === "newest" ? "newest first ↓" : "oldest first ↑"}</button>
            </div>
            {searchesLoading ? <Loading label="Loading reader journal" /> : searchesError ? <ErrorState message={searchesError} onRetry={() => setSearchReload((key) => key + 1)} /> : <RequestTable rows={filteredSearches} onOpen={setSelectedRequest} />}
            <div className="panel-footnote">Showing {searchesLoading ? "—" : filteredSearches.length} of {searchesLoading ? "—" : searches.length} entries · newest records are loaded first</div>
          </section>}

          {activeSection === "books" && <section className="collection-section">
            <div className="collection-note"><span>ⓘ</span><p>The current API provides up to five books per mood. This shelf contains the books returned by those catalog endpoints; full-catalog tags are not available yet.</p></div>
            {moodsError ? <ErrorState message={moodsError} onRetry={() => setMoodsReload((key) => key + 1)} /> : catalogError ? <ErrorState message={catalogError} onRetry={() => { setCatalogEntries([]); setCatalogReload((key) => key + 1); }} /> : catalogLoading || moodsLoading ? <div className="book-grid">{[0, 1, 2, 3].map((key) => <div className="book-skeleton" key={key}><span /><div><i /><i /><i /></div></div>)}</div> : !catalogEntries.length ? <EmptyState seal="▣" title="The shelves are quiet">No books were returned by the available mood catalog endpoints.</EmptyState> : <div className="book-grid">{catalogEntries.map((book) => <button className="book-card" key={`${book.title}-${book.author || ""}`} onClick={() => setSelectedBook(book)}>
              <span className="book-cover">{book.cover_url ? <img src={book.cover_url} alt={`Cover of ${book.title}`} /> : <span className="cover-placeholder"><i>THE SECRET LIBRARY</i><strong>{book.title.slice(0, 1)}</strong><small>ARCHIVE EDITION</small></span>}</span>
              <span className="book-card-copy"><strong>{book.title}</strong><small>{book.author || "Author not recorded"}</small><span className="tag-row">{book.moods.map((mood) => <i className="tag tag--mood" key={mood}>{mood}</i>)}</span></span>
            </button>)}</div>}
          </section>}

          {activeSection === "moods" && <section className="panel collection-panel"><SectionHeading eyebrow="INDEX OF FEELINGS" title="Moods kept in the archive" subtitle="These are the moods currently returned by the service API." action={<button className="button button--quiet" onClick={() => setMoodsReload((key) => key + 1)}>↻ Refresh list</button>} />
            {moodsLoading ? <Loading label="Loading moods" /> : moodsError ? <ErrorState message={moodsError} onRetry={() => setMoodsReload((key) => key + 1)} /> : moods.length ? <div className="mood-cloud">{moods.map((mood, index) => <button className="mood-tile" key={mood.id} onClick={() => { setSelectedMoodId(String(mood.id)); navigate("lab"); }}><span className="mood-number">{String(index + 1).padStart(2, "0")}</span><strong>{mood.name}</strong><span>Explore matching books ↗</span></button>)}</div> : <EmptyState seal="◌" title="No moods in the catalog">The API returned an empty mood list.</EmptyState>}
          </section>}

          {activeSection === "keywords" && <section className="panel collection-panel"><SectionHeading eyebrow="INDEX OF TERMS" title="Keyword register" subtitle="The service summary reports a total; the current API does not expose individual keyword records." />
            {statsError ? <ErrorState message={statsError} onRetry={() => setStatsReload((key) => key + 1)} /> : statsLoading ? <Loading label="Loading keyword summary" /> : <div className="keyword-ledger"><span className="ledger-stamp">⌕</span><div><p className="eyebrow">UNIQUE TERMS RECORDED</p><strong>{stats?.keyword_count ?? "—"}</strong><p>Keyword names are not available from the current read-only API, so this view shows the live count only.</p></div></div>}
          </section>}

          {activeSection === "lab" && <section className="lab-layout"><div className="panel lab-controls"><SectionHeading eyebrow="MOOD EXPLORER" title="Choose an atmosphere" subtitle="The current recommendation API accepts a mood from the catalog." />
            {moodsError ? <ErrorState message={moodsError} onRetry={() => setMoodsReload((key) => key + 1)} /> : moodsLoading ? <Loading label="Loading moods for the lab" /> : moods.length ? <form onSubmit={(event) => { event.preventDefault(); setResultReload((key) => key + 1); }}><label className="field-label" htmlFor="lab-mood">Catalog mood</label><select id="lab-mood" value={selectedMoodId} onChange={(event) => setSelectedMoodId(event.target.value)}>{moods.map((mood) => <option key={mood.id} value={mood.id}>{mood.name}</option>)}</select><p className="field-hint">Genre and keyword controls are unavailable because the current recommendation endpoint does not accept those filters.</p><button className="button button--gold lab-submit" type="submit">Explore recommendations <span>→</span></button></form> : <EmptyState seal="◌" title="No moods to explore" />}
          </div><div className="panel lab-results"><SectionHeading eyebrow="MATCHING SHELF" title={result?.mood || "Recommendations"} subtitle="Books associated with the selected mood in the catalog." />
            {resultLoading ? <Loading label="Searching recommendations" /> : resultError ? <ErrorState message={resultError} onRetry={() => setResultReload((key) => key + 1)} /> : result?.books?.length ? <div className="lab-book-list">{result.books.map((book, index) => <article className="lab-book" key={`${book.title}-${index}`}><span className="lab-book-index">{String(index + 1).padStart(2, "0")}</span><div><strong>{book.title}</strong><small>{book.author || "Author not recorded"}</small>{book.description && <p>{book.description}</p>}<span className="reason-line"><i>✦</i> Linked to the mood “{result.mood}” in the catalog.</span></div></article>)}</div> : <EmptyState seal="⚿" title="No matching books found">There are no books associated with this mood in the current catalog.</EmptyState>}
          </div></section>}

          {activeSection === "analytics" && <><section className="stats-grid" aria-label="Archive analytics">{statsError ? <div className="span-all"><ErrorState message={statsError} onRetry={() => setStatsReload((key) => key + 1)} /></div> : statsLoading ? <><Loading /><Loading /><Loading /></> : <>
            <MetricCard icon="⌕" label="Reader Requests" value={stats?.request_count} detail="All recorded entries" />
            <MetricCard icon="✦" label="Successful Recommendations" value={stats?.recommended_request_count} detail="At least one recommended book" accent="green" />
            <MetricCard icon="—" label="Requests without results" value={stats?.no_result_request_count} detail="No recommendation records" accent="burgundy" />
          </>}</section>{!statsLoading && !statsError && <section className="panel analytics-panel"><SectionHeading eyebrow="OUTCOME REGISTER" title="Recommendation outcomes" subtitle="Counts are calculated from the live request and recommendation records." />
            <div className="outcome-meter"><div className="meter-label"><span>With recommendations</span><strong>{stats?.recommended_request_count ?? "—"}</strong></div><div className="meter-track"><span style={{ width: `${stats?.request_count ? (stats.recommended_request_count / stats.request_count) * 100 : 0}%` }} /></div></div>
            <div className="outcome-meter"><div className="meter-label"><span>Without results</span><strong>{stats?.no_result_request_count ?? "—"}</strong></div><div className="meter-track meter-track--burgundy"><span style={{ width: `${stats?.request_count ? (stats.no_result_request_count / stats.request_count) * 100 : 0}%` }} /></div></div>
          </section>}</>}

          {activeSection === "ai-insights" && <section className="panel ai-insights-panel">
            <div className="ai-lab-notation"><span className="ai-lab-seal">✧</span><span>ANALYSIS CHAMBER</span><i /><span>LIVE ARCHIVE RECORDS</span></div>
            <SectionHeading eyebrow="AI INSIGHTS · THE READER'S ARCHIVE" title="Reading preferences" subtitle="Discover the patterns in readers’ requests, moods and book recommendations." action={<button className="button button--gold ai-run-button" onClick={analyzeReadingTrends} disabled={insightsState.status === "loading"}><span aria-hidden="true">✧</span> {insightsState.status === "loading" ? "Analyzing…" : "Проаналізувати читацькі вподобання"}</button>} />
            {insightsState.status === "idle" && <div className="ai-empty-state"><span className="ai-orbit" aria-hidden="true"><i>⚿</i></span><h3>Listen to the stories in the archive</h3><p>Run an analysis of real reader requests, catalog moods and recommendation outcomes. Begin with the button above when you are ready.</p></div>}
            {insightsState.status === "loading" && <div className="ai-loading-state" role="status" aria-live="polite"><span className="ai-spinner" aria-hidden="true">✧</span><p>Досліджуємо читацькі вподобання та книжкові історії...</p><small>The archive is gathering its records</small></div>}
            {insightsState.status === "error" && <ErrorState title={insightsState.errorTitle} message={insightsState.error} onRetry={analyzeReadingTrends} />}
            {insightsState.status === "empty" && <EmptyState seal="✧" title={insightsState.emptyTitle}>{insightsState.emptyMessage}</EmptyState>}
            {insightsState.status === "success" && <div className="ai-results">
              <div className="ai-metrics-strip" aria-label="Analysis data coverage">
                <div><span>Reader requests</span><strong>{insightsState.data.metrics.request_count}</strong></div>
                <div><span>Books in archive</span><strong>{insightsState.data.metrics.book_count}</strong></div>
                <div><span>With recommendations</span><strong>{insightsState.data.metrics.recommended_request_count}</strong></div>
                <div><span>Without results</span><strong>{insightsState.data.metrics.no_result_request_count}</strong></div>
              </div>
              <div className="ai-result-grid">
                <InsightList title="Library Overview" icon="⌂" lead={insightsState.data.analysis.summary} className="insight-card--overview" notes={[
                  { title: "Verified facts", items: insightsState.data.analysis.facts || [] },
                  { title: "Hypotheses", items: insightsState.data.analysis.hypotheses || [] },
                ]} />
                <InsightList title="Popular Moods" icon="◌" items={insightsState.data.analysis.popular_moods} />
                <InsightList title="Genre Trends" icon="▤" items={insightsState.data.analysis.popular_genres} />
                <InsightList title="Keyword Discovery" icon="⌕" items={insightsState.data.analysis.top_keywords} />
                <InsightList title="Reader Insights" icon="✧" items={insightsState.data.analysis.reader_insights} />
                <InsightList title="Recommendation Issues" icon="⚿" items={insightsState.data.analysis.recommendation_issues} />
                <InsightList title="AI Suggestions" icon="✦" items={insightsState.data.analysis.advice} />
              </div>
              <div className="ai-coverage-note"><span>✧</span><p>Analysis covers {insightsState.data.metrics.request_count} recorded requests and {insightsState.data.metrics.book_count} books. Ratings are not available in the current archive data.{insightsState.data.analysis.caveats?.length ? ` ${insightsState.data.analysis.caveats.join(" ")}` : ""}</p></div>
            </div>}
          </section>}

          {activeSection === "ai-librarian" && <section className="panel ai-chat-panel">
            <div className="ai-chat-notation"><span className="ai-chat-seal" aria-hidden="true">⚿</span><span>THE READING ROOM</span><i /><span>CATALOG ASSISTANT</span></div>
            <SectionHeading eyebrow="AI LIBRARIAN · PRIVATE READING ROOM" title="Find your next story" subtitle="Ask about books, moods or genres. The librarian searches the live catalog." action={chatSession.messages.length > 0 && <button className="button button--quiet" type="button" onClick={startNewChat} disabled={chatBusy}>＋ New conversation</button>} />
            <div className="ai-chat-history" ref={chatHistoryRef} aria-label="Conversation history" aria-live="polite">
              {!chatSession.messages.length && !chatBusy && <div className="ai-chat-welcome"><span className="ai-chat-welcome-seal" aria-hidden="true">✦</span><h3>What kind of story are you looking for?</h3><p>Try a mood, a genre, a theme or a book detail. I’ll search the library catalogue and tell you what I find.</p><div className="ai-chat-prompts"><span>“A mysterious story with an old house”</span><span>“Show me books about self-discovery”</span></div></div>}
              {chatSession.messages.map((item, index) => <article className={`chat-message chat-message--${item.role}`} key={`${item.role}-${index}`}>
                <span className="chat-message-label">{item.role === "user" ? "YOU" : "AI LIBRARIAN"}</span>
                {item.role === "assistant" ? <ChatAnswer content={item.content} /> : <p>{item.content}</p>}
              </article>)}
              {chatBusy && <article className="chat-message chat-message--assistant chat-message--pending" role="status"><span className="chat-message-label">AI LIBRARIAN</span><p><span className="chat-typing-mark" aria-hidden="true">✧</span> Checking the shelves…</p></article>}
            </div>
            {chatError && <div className="chat-error" role="alert"><span>!</span><p>{chatError}</p><button className="button button--quiet" type="button" onClick={retryLastChatTurn} disabled={chatBusy}>Try again</button></div>}
            <form className="ai-chat-composer" onSubmit={(event) => { event.preventDefault(); sendChatTurn(chatDraft); }}>
              <label className="sr-only" htmlFor="ai-chat-message">Your message to AI Librarian</label>
              <textarea id="ai-chat-message" value={chatDraft} maxLength={4000} rows={3} placeholder="Write to the librarian…" onChange={(event) => setChatDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); sendChatTurn(chatDraft); } }} disabled={chatBusy} />
              <div className="ai-chat-composer-footer"><span>Catalog answers come from the live archive.</span><span>{chatDraft.length}/4000</span><button className="button button--gold" type="submit" disabled={chatBusy || !chatDraft.trim()}><span aria-hidden="true">↗</span> Send</button></div>
            </form>
          </section>}

          {activeSection === "settings" && <section className="panel collection-panel"><SectionHeading eyebrow="THE ARCHIVIST'S DESK" title="Settings" subtitle="Connection status for the live service." />
            <div className={`settings-status ${hasApiError ? "settings-status--error" : ""}`}><span className="connection-dot" /><div><strong>{apiStatus}</strong><p>{hasApiError ? "At least one service endpoint returned an error. Check the affected section and retry." : "Status is inferred from the live summary, request and mood endpoints."}</p></div><button className="button button--quiet" onClick={refreshArchive}>Check again</button></div>
            <div className="collection-note"><span>ⓘ</span><p>Account preferences and catalog editing are not exposed by the current backend API.</p></div>
          </section>}
          <footer className="page-footer"><span>THE SECRET LIBRARY</span><i>✦</i><span>Archives of Stories &amp; Moods</span><span className="footer-right">LIVE DATA · BACKEND API</span></footer>
        </div>
      </main>

      {selectedRequest && <Modal title={`Request ${selectedRequest.id}`} onClose={() => setSelectedRequest(null)}><p className="eyebrow">READER JOURNAL · ENTRY №{selectedRequest.id}</p><h2>{selectedRequest.matched_mood || "Unmatched request"}</h2><p className="modal-date">{formatDate(selectedRequest.created_at)}</p><div className="detail-rule" /><dl className="detail-list"><div><dt>Reader</dt><dd>{selectedRequest.username ? `@${selectedRequest.username.replace(/^@/, "")}` : "Anonymous reader"}</dd></div><div><dt>Original request</dt><dd>“{selectedRequest.mood_text}”</dd></div><div><dt>Genre</dt><dd>{selectedRequest.genre_text || "Not recorded"}</dd></div><div><dt>Keyword</dt><dd>{selectedRequest.keyword_text || "Not recorded"}</dd></div></dl><h3 className="modal-subhead">Recommended books</h3>{selectedRequest.recommendations?.length ? <div className="modal-book-list">{selectedRequest.recommendations.map((book, index) => <p key={`${book.title}-${index}`}><strong>{book.title}</strong>{book.author && <span> — {book.author}</span>}</p>)}</div> : <p className="no-result">No books were found for this request.</p>}</Modal>}
      {selectedBook && <Modal title={selectedBook.title} onClose={() => setSelectedBook(null)}><p className="eyebrow">CATALOG RECORD</p><h2>{selectedBook.title}</h2><p className="modal-date">{selectedBook.author || "Author not recorded"}</p>{selectedBook.cover_url && <img className="modal-cover" src={selectedBook.cover_url} alt={`Cover of ${selectedBook.title}`} />}<div className="detail-rule" /><p className="book-description">{selectedBook.description || "No description is available from the current API."}</p><div className="detail-tags">{selectedBook.moods.map((mood) => <span className="tag tag--mood" key={mood}>{mood}</span>)}</div><p className="field-hint">Genre and keyword metadata are not provided by the current catalog endpoint.</p></Modal>}
    </div>
  );
}
