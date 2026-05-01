import { useEffect, useMemo, useState } from "react";
import bookLogo from "./assets/logo.png";

const DEFAULT_API_BASE =
  window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8080"
    : "https://ai-research-production-0703.up.railway.app";
const API_BASE = import.meta.env.VITE_API_BASE || DEFAULT_API_BASE;

async function api(path, method = "GET", token = "", body, params) {
  const query = params ? `?${new URLSearchParams(params).toString()}` : "";
  let resp;
  try {
    resp = await fetch(`${API_BASE}${path}${query}`, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error(`Cannot reach API at ${API_BASE}`);
  }

  const text = await resp.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!resp.ok) {
    throw new Error(data?.detail || data?.message || `HTTP ${resp.status}`);
  }
  return data;
}

export default function App() {
  const [token, setToken] = useState(localStorage.getItem("token") || "");
  const [me, setMe] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [authMode, setAuthMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");

  const [topics, setTopics] = useState([]);
  const [selectedTopicId, setSelectedTopicId] = useState(null);
  const [topicTitle, setTopicTitle] = useState("");
  const [topicDescription, setTopicDescription] = useState("");

  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(10);
  const [searchMode, setSearchMode] = useState("live");
  const [isSearching, setIsSearching] = useState(false);
  const [results, setResults] = useState([]);
  const [readingItems, setReadingItems] = useState([]);
  const [reviewText, setReviewText] = useState("");
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewMeta, setReviewMeta] = useState(null);
  const [annotationsDraft, setAnnotationsDraft] = useState({});
  const [mainTab, setMainTab] = useState("research");

  const [users, setUsers] = useState([]);
  const [userDraft, setUserDraft] = useState({});
  const [confirmDelete, setConfirmDelete] = useState({});

  const selectedTopic = useMemo(
    () => topics.find((t) => t.id === selectedTopicId) || null,
    [topics, selectedTopicId]
  );

  useEffect(() => {
    if (!token) {
      setMe(null);
      return;
    }
    (async () => {
      try {
        const profile = await api("/auth/me", "GET", token);
        setMe(profile);
        setError("");
      } catch (e) {
        setError(e.message);
        logout();
      }
    })();
  }, [token]);

  useEffect(() => {
    if (!token) return;
    refreshTopics();
  }, [token]);

  useEffect(() => {
    if (!token || !selectedTopicId) return;
    refreshReadingList();
  }, [token, selectedTopicId]);

  useEffect(() => {
    if (!token || !me?.is_admin) return;
    refreshUsers();
  }, [token, me?.is_admin]);

  async function refreshTopics() {
    try {
      const data = await api("/topics", "GET", token);
      setTopics(data);
      if (data.length > 0 && !selectedTopicId) {
        setSelectedTopicId(data[0].id);
      }
    } catch (e) {
      setError(e.message);
    }
  }

  async function refreshReadingList() {
    try {
      const data = await api("/reading-list", "GET", token, null, {
        topic_id: selectedTopicId,
      });
      setReadingItems(data);
    } catch (e) {
      setError(e.message);
    }
  }

  async function generateLiteratureReview() {
    if (!selectedTopicId) return;
    setReviewLoading(true);
    setError("");
    try {
      const data = await api("/literature-review", "POST", token, {
        topic_id: selectedTopicId,
      });
      setReviewText(data.review || "");
      setReviewMeta({
        paperCount: data.paper_count || 0,
        cached: !!data.cached,
        topicTitle: data.topic_title || selectedTopic?.title || "",
      });
    } catch (e) {
      setError(e.message);
    } finally {
      setReviewLoading(false);
    }
  }

  async function refreshUsers() {
    try {
      const data = await api("/admin/users", "GET", token);
      setUsers(data);
      const draft = {};
      data.forEach((u) => {
        draft[u.id] = {
          full_name: u.full_name,
          is_admin: u.is_admin,
          is_active: u.is_active,
        };
      });
      setUserDraft(draft);
    } catch (e) {
      setError(e.message);
    }
  }

  async function doAuth() {
    setError("");
    setNotice("");
    try {
      const payload = authMode === "register"
        ? { email, password, full_name: fullName }
        : { email, password };
      const data = await api(
        authMode === "register" ? "/auth/register" : "/auth/login",
        "POST",
        "",
        payload
      );
      localStorage.setItem("token", data.access_token);
      setToken(data.access_token);
    } catch (e) {
      setError(e.message);
    }
  }

  function logout() {
    localStorage.removeItem("token");
    setToken("");
    setTopics([]);
    setSelectedTopicId(null);
    setResults([]);
    setReadingItems([]);
    setReviewText("");
    setReviewMeta(null);
    setUsers([]);
  }

  async function createTopic() {
    try {
      await api("/topics", "POST", token, {
        title: topicTitle,
        description: topicDescription,
      });
      setNotice("Topic created");
      setTopicTitle("");
      setTopicDescription("");
      await refreshTopics();
    } catch (e) {
      setError(e.message);
    }
  }

  async function runSearch() {
    setIsSearching(true);
    try {
      const data = await api("/search", "POST", token, {
        topic_id: selectedTopicId,
        query,
        top_k: Number(topK),
        search_mode: searchMode,
      });
      setResults(data.results || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setIsSearching(false);
    }
  }

  async function savePaper(item) {
    try {
      await api("/reading-list/save", "POST", token, {
        topic_id: selectedTopicId,
        ...item,
      });
      setNotice("Paper saved to reading list");
      await refreshReadingList();
    } catch (e) {
      setError(e.message);
    }
  }

  async function saveAnnotation(itemId) {
    const note = annotationsDraft[itemId] || "";
    if (!note.trim()) return;
    try {
      await api(`/reading-list/${itemId}/annotations`, "POST", token, { note });
      setAnnotationsDraft((prev) => ({ ...prev, [itemId]: "" }));
      await refreshReadingList();
    } catch (e) {
      setError(e.message);
    }
  }

  async function exportCitations(format) {
    try {
      const data = await api("/reading-list/export", "GET", token, null, {
        topic_id: selectedTopicId,
        format,
      });
      const blob = new Blob([data.content || ""], { type: "text/plain;charset=utf-8" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `citations_${selectedTopicId}.${format}.txt`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (e) {
      setError(e.message);
    }
  }

  async function updateUser(userId) {
    try {
      const payload = userDraft[userId];
      await api(`/admin/users/${userId}`, "PATCH", token, payload);
      setNotice("User updated");
      await refreshUsers();
      const profile = await api("/auth/me", "GET", token);
      setMe(profile);
    } catch (e) {
      setError(e.message);
    }
  }

  async function deleteUser(userId) {
    if (!confirmDelete[userId]) {
      setError("Tick confirm delete first");
      return;
    }
    try {
      await api(`/admin/users/${userId}`, "DELETE", token);
      setNotice("User deleted");
      await refreshUsers();
    } catch (e) {
      setError(e.message);
    }
  }

  if (!token || !me) {
    return (
      <div className="auth-shell">
        <div className="bg-orb bg-orb-a" />
        <div className="bg-orb bg-orb-b" />
        <div className="auth-card">
          <h1>Research Recommender</h1>
          <p className="subtitle">Academic discovery workspace</p>
          <div className="mode-switch">
            <button className={authMode === "login" ? "active" : ""} onClick={() => setAuthMode("login")}>Login</button>
            <button className={authMode === "register" ? "active" : ""} onClick={() => setAuthMode("register")}>Register</button>
          </div>

          <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" />
          <input value={password} onChange={(e) => setPassword(e.target.value)} type="password" placeholder="Password" />
          {authMode === "register" && (
            <input value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Full name" />
          )}

          <button className="primary" onClick={doAuth}>
            {authMode === "register" ? "Create Account" : "Login"}
          </button>

          {error && <p className="error">{error}</p>}
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div>
          <h2 className="brand-logo" aria-label="Research logo" title="Research">
            <img src={bookLogo} alt="Research book logo" />
          </h2>
          <p>{me.full_name}</p>
          <span className="pill">{me.is_admin ? "Admin" : "User"}</span>
        </div>

        <section>
          <h3>Topic Area</h3>
          <p className="section-note">Create and manage research topics.</p>
          <input value={topicTitle} onChange={(e) => setTopicTitle(e.target.value)} placeholder="Topic title" />
          <textarea value={topicDescription} onChange={(e) => setTopicDescription(e.target.value)} placeholder="Topic description" rows={3} />
          <button className="primary" onClick={createTopic}>Add Topic</button>
        </section>

        <section>
          <h3>Your Topics</h3>
          <div className="topic-list">
            {topics.map((topic) => (
              <button
                key={topic.id}
                className={selectedTopicId === topic.id ? "topic active" : "topic"}
                onClick={() => setSelectedTopicId(topic.id)}
              >
                {topic.title}
              </button>
            ))}
          </div>
        </section>

        <button className="ghost" onClick={logout}>Logout</button>
      </aside>

      <main className="main-content">
        <header className="page-header">
          <div>
            <h1>{selectedTopic?.title || "Select a topic"}</h1>
            <p>{selectedTopic?.description || "Start by creating a topic in the left panel."}</p>
          </div>
          <div className="mode-switch main-mode-switch">
            <button
              className={mainTab === "research" ? "active" : ""}
              onClick={() => setMainTab("research")}
            >
              Research Console
            </button>
            <button
              className={mainTab === "review" ? "active" : ""}
              onClick={() => setMainTab("review")}
            >
              Literature Review
            </button>
            {me.is_admin && (
              <button
                className={mainTab === "admin" ? "active" : ""}
                onClick={() => setMainTab("admin")}
              >
                Admin Center
              </button>
            )}
          </div>
        </header>

        {error && <div className="alert error">{error}</div>}
        {notice && <div className="alert success">{notice}</div>}

        {(!me.is_admin || mainTab === "research") && (
          <>
            <section className="panel">
              <h2>Keyword Input Area</h2>
              <p className="section-note">Live search pulls fresh candidates from Semantic Scholar and arXiv, then ranks them by the best matching chunk.</p>
              <div className="search-grid">
                <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Describe your research need" />
                <input type="number" min={5} max={30} value={topK} onChange={(e) => setTopK(e.target.value)} />
                <select value={searchMode} onChange={(e) => setSearchMode(e.target.value)}>
                  <option value="live">Live source search</option>
                  <option value="indexed">Indexed Qdrant search</option>
                </select>
                <button className="primary" onClick={runSearch} disabled={!selectedTopicId || isSearching}>
                  {isSearching ? "Searching..." : "Run Search"}
                </button>
              </div>
            </section>

            <section className={`panel results-panel ${isSearching ? "loading" : ""}`}>
              <h2>Research Results Area</h2>
              <p className="section-note">Review candidate papers, relevance, and save useful results.</p>
              {isSearching && (
                <div className="loading-overlay" role="status" aria-live="polite">
                  <div className="spinner" />
                  <p>Searching research papers...</p>
                </div>
              )}
              <div className="card-grid">
                {results.map((item) => (
                  <article className="paper-card" key={`${item.provider}-${item.provider_id}`}>
                    <h3>{item.title}</h3>
                    <p className="meta">{item.provider} | score {Number(item.relevance_score).toFixed(3)}</p>
                    {item.matched_chunk && <p className="meta">Matched chunk: {item.matched_chunk}</p>}
                    <p>{item.relevance_summary}</p>
                    <div className="paper-actions">
                      {item.url && <a href={item.url} target="_blank" rel="noreferrer">Open</a>}
                      <button onClick={() => savePaper(item)} className="primary">Save</button>
                    </div>
                  </article>
                ))}
              </div>
            </section>
          </>
        )}

        {mainTab === "review" && (
          <>
            <section className="panel">
              <h2>Literature Review</h2>
              <p className="section-note">Generate a draft literature review from papers you have saved for this topic.</p>
              <div className="inline-actions">
                <button className="primary" onClick={generateLiteratureReview} disabled={!selectedTopicId || reviewLoading}>
                  {reviewLoading ? "Generating..." : "Generate Review"}
                </button>
                <button className="ghost" onClick={() => exportCitations("bibtex")} disabled={!selectedTopicId}>
                  Export BibTeX
                </button>
                <button className="ghost" onClick={() => exportCitations("apa")} disabled={!selectedTopicId}>
                  Export APA
                </button>
              </div>
              <div className="alert" style={{ marginTop: 12 }}>
                Saved papers: {readingItems.length} {reviewMeta ? `| Cached: ${reviewMeta.cached ? "yes" : "no"}` : ""}
              </div>
              <div className="review-box">
                {reviewText ? <pre>{reviewText}</pre> : <p className="section-note">Click Generate Review to write a literature review from the current saved papers.</p>}
              </div>
            </section>

            <section className="panel">
              <h2>Saved Papers</h2>
              <p className="section-note">These are the sources used for the literature review.</p>
              <div className="card-grid">
                {readingItems.map((item) => (
                  <article className="paper-card" key={item.id}>
                    <h3>{item.title}</h3>
                    <p>{item.relevance_summary}</p>
                    <textarea
                      rows={3}
                      placeholder="Write annotation"
                      value={annotationsDraft[item.id] || ""}
                      onChange={(e) =>
                        setAnnotationsDraft((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                    />
                    <button className="primary" onClick={() => saveAnnotation(item.id)}>Save Annotation</button>
                    {item.annotations?.length > 0 && (
                      <ul>
                        {item.annotations.map((a) => (
                          <li key={a.id}>{a.note}</li>
                        ))}
                      </ul>
                    )}
                  </article>
                ))}
              </div>
            </section>
          </>
        )}

        {me.is_admin && mainTab === "admin" && (
          <section className="panel">
            <h2>Admin Center</h2>
            <p className="section-note">Manage user roles, access status, and account lifecycle.</p>
            <div className="user-grid">
              {users.map((u) => (
                <article className="user-card" key={u.id}>
                  <h3>{u.email}</h3>
                  <input
                    value={userDraft[u.id]?.full_name || ""}
                    onChange={(e) =>
                      setUserDraft((prev) => ({
                        ...prev,
                        [u.id]: { ...prev[u.id], full_name: e.target.value },
                      }))
                    }
                  />
                  <label>
                    <input
                      type="checkbox"
                      checked={!!userDraft[u.id]?.is_admin}
                      onChange={(e) =>
                        setUserDraft((prev) => ({
                          ...prev,
                          [u.id]: { ...prev[u.id], is_admin: e.target.checked },
                        }))
                      }
                    />
                    Is admin
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={!!userDraft[u.id]?.is_active}
                      onChange={(e) =>
                        setUserDraft((prev) => ({
                          ...prev,
                          [u.id]: { ...prev[u.id], is_active: e.target.checked },
                        }))
                      }
                    />
                    Is active
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={!!confirmDelete[u.id]}
                      onChange={(e) =>
                        setConfirmDelete((prev) => ({ ...prev, [u.id]: e.target.checked }))
                      }
                    />
                    Confirm delete
                  </label>
                  <div className="inline-actions">
                    <button className="primary" onClick={() => updateUser(u.id)}>Update</button>
                    <button className="danger" onClick={() => deleteUser(u.id)}>Delete</button>
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
