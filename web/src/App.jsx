import { useEffect, useMemo, useState } from "react";
import bookLogo from "./assets/logo.png";
import { useAuth } from "./contexts/AuthContext";

const DEFAULT_API_BASE =
  window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8080"
    : "https://research-rag-760679907616.asia-southeast1.run.app";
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
  const { user, loading: authLoading, getToken, logout: firebaseLogout } = useAuth();
  const [token, setToken] = useState("");
  const [me, setMe] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [currentPage, setCurrentPage] = useState("home");

  const [topics, setTopics] = useState([]);
  const [selectedTopicId, setSelectedTopicId] = useState(null);
  const [topicTitle, setTopicTitle] = useState("");
  const [topicDescription, setTopicDescription] = useState("");

  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(10);
  const [isSearching, setIsSearching] = useState(false);
  const [results, setResults] = useState([]);
  const [readingItems, setReadingItems] = useState([]);
  const [reviewText, setReviewText] = useState("");
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewMeta, setReviewMeta] = useState(null);
  const [annotationsDraft, setAnnotationsDraft] = useState({});
  const [excludedKeywordsByTopic, setExcludedKeywordsByTopic] = useState({});

  const [users, setUsers] = useState([]);
  const [userDraft, setUserDraft] = useState({});
  const [confirmDelete, setConfirmDelete] = useState({});

  const [isLoading, setIsLoading] = useState(false);
  const [loadingMessage, setLoadingMessage] = useState("");
  const [editingTopicId, setEditingTopicId] = useState(null);
  const [editingTopicTitle, setEditingTopicTitle] = useState("");
  const [editingTopicDescription, setEditingTopicDescription] = useState("");

  const [userProfile, setUserProfile] = useState(null);
  const [usePersonalization, setUsePersonalization] = useState(true);
  const [aiExtractedKeywords, setAiExtractedKeywords] = useState([]);
  const [selectedKeywords, setSelectedKeywords] = useState([]);
  const [isExtractingKeywords, setIsExtractingKeywords] = useState(false);

  const selectedTopic = useMemo(
    () => topics.find((t) => t.id === selectedTopicId) || null,
    [topics, selectedTopicId]
  );

  const excludedKeywords = selectedTopicId ? excludedKeywordsByTopic[selectedTopicId] || [] : [];

  useEffect(() => {
    if (!user) {
      setToken("");
      setMe(null);
      return;
    }
    (async () => {
      try {
        const idToken = await getToken();
        if (!idToken) {
          setToken("");
          return;
        }
        setToken(idToken);
        const profile = await api("/auth/me", "GET", idToken);
        setMe(profile);
        setError("");
      } catch (e) {
        setError(e.message);
        logout();
      }
    })();
  }, [user, getToken]);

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

  useEffect(() => {
    if (!token || !selectedTopicId) return;
    refreshUserProfile();
  }, [token, selectedTopicId]);

  async function refreshUserProfile() {
    try {
      const profile = await api("/user-profile", "GET", token, null, {
        topic_id: selectedTopicId,
      });
      setUserProfile(profile);
    } catch (e) {
      console.error("Failed to load user profile:", e.message);
    }
  }

  function toggleExcludedKeyword(keyword) {
    if (!selectedTopicId) return;
    setExcludedKeywordsByTopic((prev) => {
      const current = prev[selectedTopicId] || [];
      const normalized = keyword.trim().toLowerCase();
      const next = current.some((item) => item.trim().toLowerCase() === normalized)
        ? current.filter((item) => item.trim().toLowerCase() !== normalized)
        : [...current, keyword];
      return {
        ...prev,
        [selectedTopicId]: next,
      };
    });
  }

  async function deleteKeywordPermanently(keyword) {
    if (!selectedTopicId) return;
    try {
      setIsLoading(true);
      setLoadingMessage("Deleting keyword...");
      await api(`/user-profile/keywords/${encodeURIComponent(keyword)}`, "DELETE", token, null, {
        topic_id: selectedTopicId,
      });
      setExcludedKeywordsByTopic((prev) => ({
        ...prev,
        [selectedTopicId]: (prev[selectedTopicId] || []).filter(
          (item) => item.trim().toLowerCase() !== keyword.trim().toLowerCase()
        ),
      }));
      setNotice(`Deleted keyword ${keyword} permanently`);
      await refreshUserProfile();
    } catch (e) {
      setError(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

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
    setIsLoading(true);
    setLoadingMessage("Generating literature review...");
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
      setIsLoading(false);
      setLoadingMessage("");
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

  async function logout() {
    await firebaseLogout();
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
      setIsLoading(true);
      setLoadingMessage("Creating topic...");
      const newTopic = await api("/topics", "POST", token, {
        title: topicTitle,
        description: topicDescription,
      });
      setNotice("Topic created");
      setTopicTitle("");
      setTopicDescription("");
      await refreshTopics();
      // Select the newly created topic and navigate to research tab
      setSelectedTopicId(newTopic.id);
      setCurrentPage("research");
    } catch (e) {
      setError(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function deleteTopic(topicId) {
    if (!confirm("Delete this topic? This cannot be undone.")) return;
    try {
      await api(`/topics/${topicId}`, "DELETE", token);
      setNotice("Topic deleted");
      if (selectedTopicId === topicId) setSelectedTopicId(null);
      await refreshTopics();
    } catch (e) {
      setError(e.message);
    }
  }

  function editTopic(topicId) {
    const topic = topics.find((t) => t.id === topicId);
    if (topic) {
      setEditingTopicId(topicId);
      setEditingTopicTitle(topic.title);
      setEditingTopicDescription(topic.description || "");
    }
  }

  async function updateTopic(topicId) {
    try {
      setIsLoading(true);
      setLoadingMessage("Updating topic...");
      await api(`/topics/${topicId}`, "PUT", token, {
        title: editingTopicTitle,
        description: editingTopicDescription,
      });
      setNotice("Topic updated");
      setEditingTopicId(null);
      setEditingTopicTitle("");
      setEditingTopicDescription("");
      await refreshTopics();
    } catch (e) {
      setError(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  function cancelEditTopic() {
    setEditingTopicId(null);
    setEditingTopicTitle("");
    setEditingTopicDescription("");
  }

  async function runSearch() {
    setIsSearching(true);
    setIsLoading(true);
    setLoadingMessage("Searching papers...");
    try {
      const data = await api("/search", "POST", token, {
        topic_id: selectedTopicId,
        query,
        top_k: Number(topK),
        search_mode: "live",
        use_personalization: usePersonalization,
        excluded_keywords: excludedKeywords,
        ai_extracted_keywords: selectedKeywords,
      });
      setResults(data.results || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setIsSearching(false);
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function extractKeywordsFromQuery() {
    if (!query.trim() || !token) return;
    setIsExtractingKeywords(true);
    try {
      const data = await api("/extract-keywords", "POST", token, { query });
      setAiExtractedKeywords(data.keywords || []);
      setSelectedKeywords(data.keywords || []);
    } catch (e) {
      console.error("Failed to extract keywords:", e.message);
    } finally {
      setIsExtractingKeywords(false);
    }
  }

  function toggleKeyword(keyword) {
    setSelectedKeywords((prev) => {
      if (prev.includes(keyword)) {
        return prev.filter((k) => k !== keyword);
      }
      return [...prev, keyword];
    });
  }

  function removeKeyword(keyword) {
    setSelectedKeywords((prev) => prev.filter((k) => k !== keyword));
    setAiExtractedKeywords((prev) => prev.filter((k) => k !== keyword));
  }

  async function savePaper(item) {
    try {
      setIsLoading(true);
      setLoadingMessage("Saving paper...");
      await api("/reading-list/save", "POST", token, {
        topic_id: selectedTopicId,
        ...item,
      });
      setNotice("Paper saved to reading list");
      await refreshReadingList();
    } catch (e) {
      setError(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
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

  if (authLoading || !user || !token || !me) {
    return <div className="loading">Loading your workspace...</div>;
  }

  const navItems = [
    { id: "home", label: "Home" },
    { id: "topic", label: "Topic" },
    { id: "research", label: "Research" },
    { id: "review", label: "Review" },
    { id: "contact", label: "Contact" },
  ];

  return (
    <div className="research-app">
      <div className="research-shell">
        <header className="research-header">
          <div>
            <p className="research-eyebrow">Research discovery workspace</p>
            <h1>Find papers, organize topics, and draft reviews</h1>
          </div>
          <div className="research-header-actions">
            <span className="research-user">{me.full_name}</span>
            <button className="button button-ghost" onClick={logout}>
              Logout
            </button>
          </div>
        </header>

        <nav className="research-nav" aria-label="Main navigation">
          {navItems.map((item) => (
            <button
              key={item.id}
              className={currentPage === item.id ? "button button-nav active" : "button button-nav"}
              onClick={() => setCurrentPage(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        {error && <div className="alert alert-error">{error}</div>}
        {notice && <div className="alert alert-success">{notice}</div>}

        {isLoading && (
          <div className="loading-notification">
            <svg className="loading-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8"></circle>
              <path d="m21 21-4.35-4.35"></path>
            </svg>
            <span>{loadingMessage}</span>
          </div>
        )}

        {currentPage === "home" && (
          <section className="hero-layout">
            <div className="hero-frame">
              <div className="hero-grid">
                <div className="hero-left">
                  <div className="hero-badge-row">
                    <img src={bookLogo} alt="Research logo" className="hero-logo" />
                    <p className="hero-kicker">Semantic research platform</p>
                  </div>

                  <h2 className="hero-title">
                    SEARCH <span>SMARTER</span> TO BUILD <span>BETTER</span> REVIEWS
                  </h2>

                  <p className="hero-copy">
                    A clean workspace for creating topics, running semantic discovery, saving useful papers, and turning them into literature reviews.
                  </p>

                  <div className="hero-actions">
                    <button className="button button-primary" onClick={() => setCurrentPage("research")}>Start Research</button>
                    <button className="button button-secondary" onClick={() => setCurrentPage("topic")}>Manage Topics</button>
                  </div>
                </div>

                <div className="hero-right">
                  <div className="hero-visual">
                    <div className="hero-visual-pattern" />
                    <div className="hero-visual-card">
                      <p className="hero-visual-label">Today</p>
                      <strong>Semantic discovery</strong>
                      <span>Topic-first research workflow</span>
                    </div>
                  </div>
                  <div className="hero-note">
                    <p>Use the Topic tab to add/delete topics before running research or generating a review.</p>
                  </div>
                </div>
              </div>
            </div>
          </section>
        )}

        {currentPage === "topic" && (
          <section className="page-grid">
            <div className="panel panel-tight">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Topic</p>
                  <h2>Manage your research topics</h2>
                </div>
              </div>
              <div className="form-stack">
                <input
                  className="field"
                  value={topicTitle}
                  onChange={(e) => setTopicTitle(e.target.value)}
                  placeholder="Topic title"
                />
                <textarea
                  className="field field-textarea"
                  value={topicDescription}
                  onChange={(e) => setTopicDescription(e.target.value)}
                  placeholder="Topic description"
                  rows={4}
                />
                <div className="form-actions">
                  <button className="button button-primary" onClick={createTopic}>Add topic</button>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Library</p>
                  <h2>Saved topics</h2>
                </div>
              </div>
              <div className="topic-grid">
                {topics.length === 0 ? (
                  <div className="empty-state">No topics yet. Add your first topic to begin.</div>
                ) : (
                  topics.map((topic) => (
                    <article key={topic.id} className={selectedTopicId === topic.id ? "topic-card topic-card-active" : "topic-card"}>
                      {editingTopicId === topic.id ? (
                        <>
                          <div className="topic-card-top">
                            <input
                              className="field"
                              value={editingTopicTitle}
                              onChange={(e) => setEditingTopicTitle(e.target.value)}
                              placeholder="Topic title"
                            />
                          </div>
                          <textarea
                            className="field field-textarea"
                            value={editingTopicDescription}
                            onChange={(e) => setEditingTopicDescription(e.target.value)}
                            placeholder="Topic description"
                            rows={3}
                          />
                          <div className="topic-card-actions">
                            <button className="button button-primary button-small" onClick={() => updateTopic(topic.id)}>Save</button>
                            <button className="button button-secondary button-small" onClick={cancelEditTopic}>Cancel</button>
                          </div>
                        </>
                      ) : (
                        <>
                          <div className="topic-card-top">
                            <h3>{topic.title}</h3>
                            <div className="topic-card-actions-top">
                              <button className="button button-secondary button-small" onClick={() => editTopic(topic.id)}>Edit</button>
                              <button className="button button-danger button-small" onClick={() => deleteTopic(topic.id)}>Delete</button>
                            </div>
                          </div>
                          <p>{topic.description || "No description added."}</p>
                          <div className="topic-card-actions">
                            <button className="button button-secondary button-small" onClick={() => { setSelectedTopicId(topic.id); setCurrentPage("research"); }}>Select</button>
                          </div>
                        </>
                      )}
                    </article>
                  ))
                )}
              </div>
            </div>
          </section>
        )}

        {currentPage === "research" && (
          <section className="page-grid">
            <div className="panel panel-tight">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Research</p>
                  <h2>Semantic search</h2>
                </div>
              </div>

              {selectedTopic ? (
                <>
                  <p className="muted-line">Current topic: <strong>{selectedTopic.title}</strong></p>
                  
                  <div className="filter-section" style={{ marginBottom: "1.5rem", padding: "1rem", backgroundColor: "#f5f5f5", borderRadius: "4px" }}>
                    <h4 style={{ marginTop: 0, marginBottom: "0.75rem" }}>Active Filters</h4>
                    {userProfile ? (
                      <div>
                        <div style={{ marginBottom: "0.75rem" }}>
                          <strong>Keywords:</strong> 
                          <span style={{ color: "#777", marginLeft: "0.5rem" }}>
                            Click a keyword to exclude it from the next search, or use del to delete it permanently.
                          </span>
                          {Object.keys(userProfile.keywords).length > 0 ? (
                            <div style={{ marginTop: "0.5rem", display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
                              {Object.entries(userProfile.keywords)
                                .slice(0, 10)
                                .map(([keyword, weight]) => (
                                  <div key={keyword} style={{ display: "inline-flex", alignItems: "stretch" }}>
                                    <button
                                      type="button"
                                      className="keyword-tag"
                                      onClick={() => toggleExcludedKeyword(keyword)}
                                      title="Remove this keyword from the next search"
                                      style={{
                                        display: "inline-flex",
                                        alignItems: "center",
                                        gap: "0.5rem",
                                        padding: "0.25rem 0.75rem",
                                        backgroundColor: excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase())
                                          ? "#d6e4ff"
                                          : "#e0e0e0",
                                        border: "1px solid #c7c7c7",
                                        borderRight: "none",
                                        borderRadius: "20px 0 0 20px",
                                        fontSize: "0.85rem",
                                        cursor: "pointer",
                                      }}
                                    >
                                      <span>{keyword} ({Number(weight).toFixed(2)})</span>
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => deleteKeywordPermanently(keyword)}
                                      title="Delete keyword permanently"
                                      style={{
                                        padding: "0.25rem 0.6rem",
                                        backgroundColor: "#f8d7da",
                                        border: "1px solid #c7c7c7",
                                        borderRadius: "0 20px 20px 0",
                                        fontSize: "0.8rem",
                                        cursor: "pointer",
                                      }}
                                    >
                                      del
                                    </button>
                                  </div>
                                ))}
                            </div>
                          ) : (
                            <span style={{ color: "#999", marginLeft: "0.5rem" }}>No keywords yet</span>
                          )}
                        </div>
                        {excludedKeywords.length > 0 ? (
                          <div style={{ marginBottom: "0.75rem" }}>
                            <strong>Excluded for search:</strong>
                            <div style={{ marginTop: "0.5rem", display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
                              {excludedKeywords.map((keyword) => (
                                <button
                                  key={keyword}
                                  type="button"
                                  className="keyword-tag"
                                  onClick={() => toggleExcludedKeyword(keyword)}
                                  title="Restore this keyword"
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: "0.5rem",
                                    padding: "0.25rem 0.75rem",
                                    backgroundColor: "#fff3cd",
                                    border: "1px solid #f1d38d",
                                    borderRadius: "20px",
                                    fontSize: "0.85rem",
                                    cursor: "pointer",
                                  }}
                                >
                                  <span>{keyword}</span>
                                  <span aria-hidden="true">x</span>
                                </button>
                              ))}
                            </div>
                          </div>
                        ) : null}
                        <div style={{ marginBottom: "0.75rem" }}>
                          <strong>Embedding:</strong> {userProfile.embedding.length > 0 ? `${userProfile.embedding.length}-dim vector` : "Not available"}
                        </div>
                      </div>
                    ) : (
                      <span style={{ color: "#999" }}>Loading profile...</span>
                    )}
                    <div style={{ marginTop: "1rem", display: "flex", alignItems: "center", gap: "0.75rem" }}>
                      <input 
                        type="checkbox" 
                        id="use-personalization" 
                        checked={usePersonalization} 
                        onChange={(e) => setUsePersonalization(e.target.checked)}
                        style={{ cursor: "pointer" }}
                      />
                      <label htmlFor="use-personalization" style={{ cursor: "pointer", margin: 0 }}>
                        Use personalization for search ranking
                      </label>
                    </div>
                  </div>

                  <div className="search-bar">
                    <input className="field" value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { extractKeywordsFromQuery(); } }} placeholder="Describe the research question (Press Enter to extract keywords)" />
                    <button 
                      className="button button-secondary" 
                      onClick={extractKeywordsFromQuery} 
                      disabled={isExtractingKeywords || !query.trim()}
                      style={{ whiteSpace: "nowrap" }}
                    >
                      {isExtractingKeywords ? "Extracting..." : "AI Extract"}
                    </button>
                    <input className="field field-small" type="number" min="5" max="30" value={topK} onChange={(e) => setTopK(e.target.value)} />
                    <div className="search-source-pill">Semantic Scholar + arXiv</div>
                    <button className="button button-primary" onClick={runSearch} disabled={isSearching}>
                      {isSearching ? "Searching..." : "Search"}
                    </button>
                  </div>
                  {aiExtractedKeywords.length > 0 && (
                    <div style={{ marginTop: "0.75rem", padding: "0.75rem", backgroundColor: "#e8f5e9", borderRadius: "4px", border: "1px solid #c8e6c9" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.5rem" }}>
                        <strong>AI Extracted Keywords:</strong>
                        <span style={{ color: "#666", fontSize: "0.85rem" }}>(check/uncheck to include in search)</span>
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
                        {aiExtractedKeywords.map((keyword) => (
                          <div key={keyword} style={{ display: "inline-flex", alignItems: "center", gap: "0" }}>
                            <label style={{ display: "flex", alignItems: "center", gap: "0.25rem", padding: "0.25rem 0.5rem", backgroundColor: selectedKeywords.includes(keyword) ? "#4caf50" : "#fff", border: "1px solid #4caf50", borderRight: "none", borderRadius: "4px 0 0 4px", cursor: "pointer", fontSize: "0.85rem", color: selectedKeywords.includes(keyword) ? "#fff" : "#333" }}>
                              <input 
                                type="checkbox" 
                                checked={selectedKeywords.includes(keyword)}
                                onChange={() => toggleKeyword(keyword)}
                                style={{ display: "none" }}
                              />
                              {keyword}
                            </label>
                            <button
                              type="button"
                              onClick={() => removeKeyword(keyword)}
                              title="Remove keyword"
                              style={{ padding: "0.2rem 0.4rem", backgroundColor: selectedKeywords.includes(keyword) ? "#388e3c" : "#fff3cd", border: "1px solid #4caf50", borderLeft: "none", borderRadius: "0 4px 4px 0", fontSize: "0.8rem", cursor: "pointer", color: selectedKeywords.includes(keyword) ? "#fff" : "#666" }}
                            >
                              ×
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="search-hint">Semantic search is scoped to the selected topic and returns ranked papers.</div>
                </>
              ) : (
                <div className="empty-state">Select a topic first, then search papers semantically.</div>
              )}
            </div>

            <div className="panel">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Results</p>
                  <h2>Relevant papers</h2>
                </div>
              </div>
              <div className="results-grid">
                {results.length === 0 ? (
                  <div className="empty-state">No results yet.</div>
                ) : (
                  results.map((item) => (
                    <article key={`${item.provider}-${item.provider_id}`} className="paper-card">
                      <p className="paper-meta">{item.provider} · Score {Number(item.relevance_score).toFixed(3)}</p>
                      <h3>{item.title}</h3>
                      <p>{item.relevance_summary}</p>
                      <div className="paper-actions">
                        {item.url && <a className="link" href={item.url} target="_blank" rel="noreferrer">Open</a>}
                        <button className="button button-secondary button-small" onClick={() => savePaper(item)}>Save</button>
                      </div>
                    </article>
                  ))
                )}
              </div>
            </div>
          </section>
        )}

        {currentPage === "review" && (
          <section className="page-grid">
            <div className="panel panel-tight">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Topics</p>
                  <h2>Select a topic</h2>
                </div>
              </div>
              <div className="topic-grid">
                {topics.length === 0 ? (
                  <div className="empty-state">No topics yet. Create a topic first.</div>
                ) : (
                  topics.map((topic) => (
                    <button
                      key={topic.id}
                      className={selectedTopicId === topic.id ? "topic-card topic-card-button active" : "topic-card topic-card-button"}
                      onClick={() => { setSelectedTopicId(topic.id); setCurrentPage("research"); }}
                    >
                      <h3>{topic.title}</h3>
                      <p>{topic.description || "No description"}</p>
                    </button>
                  ))
                )}
              </div>
            </div>

            <div className="panel panel-tight">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Review</p>
                  <h2>Literature review</h2>
                </div>
              </div>

              {selectedTopic ? (
                <>
                  <p className="muted-line">Current topic: <strong>{selectedTopic.title}</strong></p>
                  <div className="button-row">
                    <button className="button button-primary" onClick={generateLiteratureReview} disabled={reviewLoading}>
                      {reviewLoading ? "Generating..." : "Generate review"}
                    </button>
                    <button className="button button-secondary" onClick={() => exportCitations("bibtex")}>Export BibTeX</button>
                    <button className="button button-secondary" onClick={() => exportCitations("apa")}>Export APA</button>
                  </div>
                  <div className="review-box">
                    {reviewText ? <pre>{reviewText}</pre> : <p>Generate a review from the current topic's saved papers.</p>}
                  </div>
                </>
              ) : (
                <div className="empty-state">Select a topic first to generate a literature review.</div>
              )}
            </div>

            <div className="panel">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Saved papers</p>
                  <h2>Annotations</h2>
                </div>
              </div>
              <div className="results-grid">
                {readingItems.length === 0 ? (
                  <div className="empty-state">No saved papers yet.</div>
                ) : (
                  readingItems.map((item) => (
                    <article key={item.id} className="paper-card">
                      <h3>{item.title}</h3>
                      <p>{item.relevance_summary}</p>
                      <textarea
                        className="field field-textarea"
                        rows={3}
                        placeholder="Add annotation"
                        value={annotationsDraft[item.id] || ""}
                        onChange={(e) => setAnnotationsDraft((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      />
                      <button className="button button-secondary button-small" onClick={() => saveAnnotation(item.id)}>Save annotation</button>
                      {item.annotations?.length > 0 && (
                        <div className="annotation-list">
                          {item.annotations.map((a) => (
                            <p key={a.id} className="annotation-item">{a.note}</p>
                          ))}
                        </div>
                      )}
                    </article>
                  ))
                )}
              </div>
            </div>
          </section>
        )}

        {currentPage === "contact" && (
          <section className="page-grid">
            <div className="panel panel-tight">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Contact</p>
                  <h2>Get in touch</h2>
                </div>
              </div>
              <div className="contact-card">
                <p>Questions about the research workflow or demo?</p>
                <p>Email: support@research.local</p>
                <p>GitHub: github.com/research-rag</p>
              </div>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
