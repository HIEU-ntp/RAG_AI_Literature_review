import { useEffect, useMemo, useState } from "react";
import bookLogo from "./assets/logo.png";
import { useAuth } from "./contexts/AuthContext";

const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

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

const WEIGHT_TO_SCORE_FIELD = {
  base: "base_score",
  embedding: "embedding_score",
  keyword: "keyword_score",
  ai_keyword: "ai_keyword_score",
  original: "original_query_score",
  expanded: "expanded_query_score",
  facet: "facet_coverage_score",
  topic: "topic_profile_score",
  recency: "recency_score",
  paper: "paper_profile_score",
  relation: "relation_score",
};

function formatScoreFormula(weights) {
  if (!weights || typeof weights !== "object" || Object.keys(weights).length === 0) return null;
  return Object.entries(weights)
    .map(([name, w]) => `${(Number(w) * 100).toFixed(0)}% × ${name}`)
    .join(" + ");
}

function hasUnansweredClarifyingQuestions(plan, answers) {
  return (plan?.clarifying_questions || []).some((q) => {
    const value = answers[q.id];
    if (Array.isArray(value)) {
      return value.length === 0;
    }
    return !value || String(value).trim().length === 0;
  });
}

function initVariantIndicesFromPlan(plan) {
  const n = (plan?.query_variants || []).length;
  return Array.from({ length: n }, (_, i) => i);
}

function ClarifyingAnswerField({ q, clarifyingAnswers, setClarifyingAnswers }) {
  const type = q.expected_answer_type || "free_text";
  const options = q.options || [];
  const id = q.id;
  if (type === "single_choice" && options.length > 0) {
    return (
      <select
        className="field"
        style={{ marginTop: "4px", width: "100%", maxWidth: "480px" }}
        value={clarifyingAnswers[id] || ""}
        onChange={(e) =>
          setClarifyingAnswers((prev) => ({ ...prev, [id]: e.target.value }))
        }
      >
        <option value="">Select an option</option>
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
    );
  }
  if (type === "multi_choice" && options.length > 0) {
    const selected = String(clarifyingAnswers[id] || "")
      .split("||")
      .filter(Boolean);
    return (
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "4px" }}>
        {options.map((opt) => (
          <label key={opt} style={{ fontSize: "13px" }}>
            <input
              type="checkbox"
              checked={selected.includes(opt)}
              onChange={(e) => {
                const next = e.target.checked
                  ? [...selected, opt]
                  : selected.filter((x) => x !== opt);
                setClarifyingAnswers((prev) => ({
                  ...prev,
                  [id]: next.join("||"),
                }));
              }}
            />{" "}
            {opt}
          </label>
        ))}
      </div>
    );
  }
  return (
    <input
      className="field"
      style={{ marginTop: "4px", width: "100%", maxWidth: "480px" }}
      value={clarifyingAnswers[id] || ""}
      onChange={(e) =>
        setClarifyingAnswers((prev) => ({ ...prev, [id]: e.target.value }))
      }
      placeholder="Your answer"
    />
  );
}

export default function App() {
  const { user, loading: authLoading, getToken, logout: firebaseLogout } = useAuth();
  const [token, setToken] = useState("");
  const [me, setMe] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [currentPage, setCurrentPage] = useState("home");
  const [toast, setToast] = useState(null);

  function showToast(message, type = "success") {
    setToast({ message, type });
    setTimeout(() => setToast(null), 3000);
  }

  function setErrorWithToast(msg) {
    setError(msg);
    showToast(msg, "error");
  }

  function setNoticeWithToast(msg) {
    setNotice(msg);
    showToast(msg, "success");
  }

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
  const [reviewRunDetail, setReviewRunDetail] = useState(null);
  const [reviewRuns, setReviewRuns] = useState([]);
  const [isLoadingReviewRuns, setIsLoadingReviewRuns] = useState(false);
  const [isLoadingReviewRunDetail, setIsLoadingReviewRunDetail] = useState(false);
  const [preparedReviewPlan, setPreparedReviewPlan] = useState(null);
  const [editableReviewPlan, setEditableReviewPlan] = useState(null);
  const [isPreparingReviewPlan, setIsPreparingReviewPlan] = useState(false);
  const [isApprovingReviewPlan, setIsApprovingReviewPlan] = useState(false);
  const [isGeneratingApprovedReview, setIsGeneratingApprovedReview] = useState(false);
  const [reviewPlanWarnings, setReviewPlanWarnings] = useState([]);
  const [reviewGaps, setReviewGaps] = useState([]);
  const [expansionQueries, setExpansionQueries] = useState([]);
  const [expansionCandidates, setExpansionCandidates] = useState([]);
  const [selectedExpansionCandidateIds, setSelectedExpansionCandidateIds] = useState([]);
  const [isDetectingReviewGaps, setIsDetectingReviewGaps] = useState(false);
  const [isSearchingExpansion, setIsSearchingExpansion] = useState(false);
  const [isApprovingExpansion, setIsApprovingExpansion] = useState(false);
  const [isRefreshingPlanAfterExpansion, setIsRefreshingPlanAfterExpansion] = useState(false);
  const [selectedReviewEvaluation, setSelectedReviewEvaluation] = useState(null);
  const [isEvaluatingReview, setIsEvaluatingReview] = useState(false);
  const [reviewFeedback, setReviewFeedback] = useState({
    rating_overall: 4,
    rating_structure: 4,
    rating_evidence: 4,
    rating_writing: 4,
    rating_citation_quality: 4,
    accepted: null,
    edited: false,
    feedback_text: "",
    issue_tags: [],
  });
  const [reviewBudget, setReviewBudget] = useState({
    max_papers: 20,
    max_sections: 5,
    chunk_k_per_paper: 3,
    enable_cache: true,
    force_refresh_evidence: false,
    include_metadata_only: true,
    enforce_cost_limit: true,
    max_estimated_cost_usd: 0.1,
  });
  const [lastReviewCostInfo, setLastReviewCostInfo] = useState(null);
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
  const [annotationKeywords, setAnnotationKeywords] = useState([]);
  const [showScoreModal, setShowScoreModal] = useState(false);
  const [selectedScoreItem, setSelectedScoreItem] = useState(null);
  const [isEditingReview, setIsEditingReview] = useState(false);
  const [editedReview, setEditedReview] = useState("");
  const [isSavingReview, setIsSavingReview] = useState(false);
  const [expandedPapers, setExpandedPapers] = useState({});

  const [searchMode, setSearchMode] = useState("simple_live");
  const [paperContextId, setPaperContextId] = useState(null);
  const [uploadedPaperName, setUploadedPaperName] = useState("");
  const [uploadedPaperProfile, setUploadedPaperProfile] = useState(null);
  const [relationTypes, setRelationTypes] = useState([
    "same_problem",
    "same_method",
    "improve_limitation",
  ]);
  const [clarifyingAnswers, setClarifyingAnswers] = useState({});
  const [lastSearchMeta, setLastSearchMeta] = useState(null);
  const [queryPlanPreview, setQueryPlanPreview] = useState(null);
  const [previewPlanLoading, setPreviewPlanLoading] = useState(false);
  const [queryPlanStale, setQueryPlanStale] = useState(false);
  const [queryPlanApproved, setQueryPlanApproved] = useState(false);
  const [clarifyingSnapshotAtPlan, setClarifyingSnapshotAtPlan] = useState({});
  const [enabledVariantIndices, setEnabledVariantIndices] = useState([]);
  const [searchHistory, setSearchHistory] = useState([]);
  const [selectedSearchRun, setSelectedSearchRun] = useState(null);
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);

  const selectedTopic = useMemo(
    () => topics.find((t) => t.id === selectedTopicId) || null,
    [topics, selectedTopicId]
  );

  const relationTypesSig = useMemo(
    () => [...relationTypes].slice().sort().join("|"),
    [relationTypes]
  );

  const excludedKeywords = selectedTopicId ? excludedKeywordsByTopic[selectedTopicId] || [] : [];

  async function loadSearchHistory() {
    if (!selectedTopicId || !token) return;
    setIsLoadingHistory(true);
    try {
      const data = await api("/search-history", "GET", token, null, {
        topic_id: String(selectedTopicId),
        limit: "30",
      });
      setSearchHistory(data || []);
    } catch (err) {
      setErrorWithToast(err.message || "Failed to load search history");
    } finally {
      setIsLoadingHistory(false);
    }
  }

  async function openSearchRun(searchRunId) {
    try {
      const data = await api(`/search-history/${searchRunId}`, "GET", token);
      setSelectedSearchRun(data);
    } catch (err) {
      setErrorWithToast(err.message || "Failed to open search run");
    }
  }

  useEffect(() => {
    if (searchMode === "paper_aware") return;

    const t = setTimeout(() => {
      setQueryPlanPreview(null);
      setClarifyingAnswers({});
      setQueryPlanStale(false);
      setQueryPlanApproved(false);
      setClarifyingSnapshotAtPlan({});
      setEnabledVariantIndices([]);
    }, 700);
    return () => clearTimeout(t);
  }, [query, searchMode]);

  useEffect(() => {
    setQueryPlanPreview(null);
    setClarifyingAnswers({});
    setQueryPlanStale(false);
    setQueryPlanApproved(false);
    setClarifyingSnapshotAtPlan({});
    setEnabledVariantIndices([]);
    setSelectedSearchRun(null);
  }, [searchMode, selectedTopicId, paperContextId]);

  useEffect(() => {
    setPaperContextId(null);
    setUploadedPaperName("");
    setUploadedPaperProfile(null);
  }, [selectedTopicId]);

  useEffect(() => {
    if (!queryPlanPreview) return;
    if (isLoading || previewPlanLoading) return;
    setQueryPlanStale(true);
    setQueryPlanApproved(false);
  }, [relationTypesSig]); // eslint-disable-line react-hooks/exhaustive-deps -- intentionally only relationTypesSig

  useEffect(() => {
    if (!queryPlanPreview) return;
    if (JSON.stringify(clarifyingAnswers) !== JSON.stringify(clarifyingSnapshotAtPlan)) {
      setQueryPlanStale(true);
      setQueryPlanApproved(false);
    } else {
      setQueryPlanStale(false);
    }
  }, [clarifyingAnswers, clarifyingSnapshotAtPlan, queryPlanPreview]);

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
        try {
          const profile = await api("/auth/me", "GET", idToken);
          setMe(profile);
          setError("");
        } catch (e) {
          if (e.message.includes("401") || e.message.includes("Unauthorized")) {
            setToken("");
            setMe(null);
          } else {
            throw e;
          }
        }
      } catch (e) {
        setToken("");
        setMe(null);
        setErrorWithToast(e.message);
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
    setReviewRunDetail(null);
    setPreparedReviewPlan(null);
    setEditableReviewPlan(null);
    setReviewPlanWarnings([]);
    refreshUserProfile();
    refreshAnnotationKeywords();
    loadSearchHistory();
    loadReviewRuns();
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
      setNoticeWithToast(`Deleted keyword ${keyword} permanently`);
      await refreshUserProfile();
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function refreshTopics() {
    try {
      console.log("Refreshing topics for user...");
      // First check who we are
      const me = await api("/auth/me", "GET", token);
      console.log("Current user:", me);
      const data = await api("/topics", "GET", token);
      console.log("Topics received:", data.length);
      setTopics(data);
      if (data.length > 0 && !selectedTopicId) {
        setSelectedTopicId(data[0].id);
      }
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function refreshReadingList() {
    try {
      const data = await api("/reading-list", "GET", token, null, {
        topic_id: selectedTopicId,
      });
      setReadingItems(data);
      await refreshAnnotationKeywords();
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function refreshAnnotationKeywords() {
    if (!selectedTopicId || !token) return;
    try {
      const data = await api("/annotation-keywords", "GET", token, null, {
        topic_id: selectedTopicId,
      });
      setAnnotationKeywords(data.keywords || []);
    } catch (e) {
      console.error("Failed to fetch annotation keywords:", e.message);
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
      setReviewRunDetail(null);
      setReviewMeta({
        paperCount: data.paper_count || 0,
        cached: !!data.cached,
        topicTitle: data.topic_title || selectedTopic?.title || "",
      });
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setReviewLoading(false);
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  function reviewBudgetPayload() {
    return {
      max_papers: reviewBudget.max_papers,
      max_sections: reviewBudget.max_sections,
      chunk_k_per_paper: reviewBudget.chunk_k_per_paper,
      enable_cache: reviewBudget.enable_cache,
      force_refresh_evidence: reviewBudget.force_refresh_evidence,
      include_metadata_only: reviewBudget.include_metadata_only,
      enforce_cost_limit: reviewBudget.enforce_cost_limit,
      max_estimated_cost_usd: reviewBudget.max_estimated_cost_usd,
    };
  }

  async function generateLiteratureReviewV2() {
    if (!selectedTopicId) return;
    setReviewLoading(true);
    setIsLoading(true);
    setLoadingMessage("Generating evidence-first literature review...");
    setError("");
    setReviewRunDetail(null);
    try {
      const data = await api("/literature-review-v2", "POST", token, {
        topic_id: selectedTopicId,
        mode: "evidence_first",
        max_papers: reviewBudget.max_papers,
        max_sections: reviewBudget.max_sections,
        save_to_topic: true,
        budget: reviewBudgetPayload(),
        retrieval: {
          chunk_k_per_paper: reviewBudget.chunk_k_per_paper,
          use_fulltext: true,
          use_abstract_fallback: true,
        },
      });
      setLastReviewCostInfo({
        budget: data.budget,
        cache: data.cache,
        cost: data.cost,
      });
      setReviewText(data.review || "");
      const metrics = data.metrics && typeof data.metrics === "object" ? data.metrics : {};
      setReviewMeta({
        paperCount: data.paper_count || 0,
        cached: false,
        topicTitle: data.topic_title || selectedTopic?.title || "",
        evidenceFirst: true,
        evidenceCount: data.evidence_count,
        sectionCount: data.section_count,
        reviewRunId: data.review_run_id,
        warnings: data.warnings || [],
        status: data.status,
        cachedEvidenceCount: data.cached_evidence_count,
        metrics,
      });
      await refreshTopics();
      await loadReviewRuns();
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setReviewLoading(false);
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function loadReviewRuns() {
    if (!token || !selectedTopicId) return;
    setIsLoadingReviewRuns(true);
    try {
      const data = await api("/review-runs", "GET", token, null, {
        topic_id: String(selectedTopicId),
        limit: "20",
      });
      setReviewRuns(data.items || []);
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsLoadingReviewRuns(false);
    }
  }

  function activeReviewRunId() {
    return reviewRunDetail?.id || reviewMeta?.reviewRunId || 0;
  }

  async function evaluateSelectedReviewRun(includeLlmJudge = false, force = false) {
    const runId = activeReviewRunId();
    if (!token || !runId) return;
    setIsEvaluatingReview(true);
    try {
      const data = await api(`/review-runs/${runId}/evaluate`, "POST", token, {
        include_llm_judge: includeLlmJudge,
        force,
      });
      setSelectedReviewEvaluation(data);
      setNoticeWithToast("Review evaluation complete.");
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsEvaluatingReview(false);
    }
  }

  async function loadReviewEvaluation() {
    const runId = activeReviewRunId();
    if (!token || !runId) return;
    try {
      const data = await api(`/review-runs/${runId}/evaluation`, "GET", token);
      setSelectedReviewEvaluation(data);
    } catch (e) {
      if (!String(e.message || "").includes("404")) {
        setErrorWithToast(e.message);
      }
    }
  }

  async function submitReviewFeedback() {
    const runId = activeReviewRunId();
    if (!token || !runId) return;
    try {
      await api(`/review-runs/${runId}/feedback`, "POST", token, {
        ...reviewFeedback,
        evaluation_run_id: selectedReviewEvaluation?.id || null,
      });
      setNoticeWithToast("Feedback submitted.");
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function openReviewRun(reviewRunId) {
    if (!token) return;
    setIsLoadingReviewRunDetail(true);
    setSelectedReviewEvaluation(null);
    try {
      const data = await api(`/review-runs/${reviewRunId}`, "GET", token, null, {
        include_traces: "true",
      });
      setReviewRunDetail(data);
      if (data.status === "completed") {
        try {
          const evalData = await api(`/review-runs/${reviewRunId}/evaluation`, "GET", token);
          setSelectedReviewEvaluation(evalData);
        } catch (evalErr) {
          if (!String(evalErr.message || "").includes("404") && data.latest_evaluation) {
            setSelectedReviewEvaluation({
              id: data.latest_evaluation.id,
              review_run_id: data.id,
              status: data.latest_evaluation.status,
              evaluator_version: data.latest_evaluation.evaluator_version,
              include_llm_judge: data.latest_evaluation.include_llm_judge,
              summary: data.latest_evaluation.summary || {},
              metrics: {},
              judge: {},
              warnings: data.latest_evaluation.warnings || [],
              metric_items: [],
            });
          } else if (!String(evalErr.message || "").includes("404")) {
            setErrorWithToast(evalErr.message);
          }
        }
      }
      if (
        (data.status === "planned" || data.status === "plan_approved") &&
        data.plan_status !== "completed"
      ) {
        hydratePlanEditorFromRunDetail(data);
      }
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsLoadingReviewRunDetail(false);
    }
  }

  async function deleteReviewRun(reviewRunId) {
    if (!window.confirm("Delete this review run?")) return;
    try {
      await api(`/review-runs/${reviewRunId}`, "DELETE", token);
      if (reviewRunDetail?.id === reviewRunId) setReviewRunDetail(null);
      if (preparedReviewPlan?.review_run_id === reviewRunId) {
        setPreparedReviewPlan(null);
        setEditableReviewPlan(null);
        setReviewPlanWarnings([]);
      }
      await loadReviewRuns();
      setNoticeWithToast("Review run deleted.");
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  function updatePlanSection(index, patch) {
    setEditableReviewPlan((prev) => {
      if (!prev) return prev;
      const sections = [...(prev.sections || [])];
      sections[index] = { ...sections[index], ...patch };
      return { ...prev, sections };
    });
  }

  function hydratePlanEditorFromRunDetail(data) {
    if (!data?.id) return;
    const approved =
      data.approved_plan && typeof data.approved_plan === "object" && data.approved_plan.sections?.length
        ? data.approved_plan
        : null;
    const draft =
      data.plan && typeof data.plan === "object" && data.plan.sections?.length ? data.plan : null;
    const pl = approved || draft;
    if (!pl) return;

    setPreparedReviewPlan({
      review_run_id: data.id,
      topic_id: data.topic_id,
      topic_title: data.topic_title,
      status: data.status,
      plan_status: data.plan_status,
      paper_count: data.paper_count,
      evidence_count: data.evidence_count,
      plan: pl,
      warnings: data.warnings || [],
      evidence: data.evidence || [],
    });
    setEditableReviewPlan({
      sections: Array.isArray(pl.sections) ? pl.sections.map((s) => ({ ...s })) : [],
      warnings: Array.isArray(pl.warnings) ? [...pl.warnings] : [],
      must_not_claim: Array.isArray(pl.must_not_claim) ? [...pl.must_not_claim] : [],
    });
    setReviewPlanWarnings(data.warnings || []);
  }

  const canGenerateFromApprovedPlan =
    preparedReviewPlan?.review_run_id > 0 &&
    (preparedReviewPlan.plan_status === "approved" || preparedReviewPlan.plan_status === "completed");

  async function prepareEvidenceFirstReviewPlan() {
    if (!selectedTopicId || !token) return;
    setIsPreparingReviewPlan(true);
    setError("");
    try {
      const data = await api("/review-plan", "POST", token, {
        topic_id: selectedTopicId,
        mode: "evidence_first",
        max_papers: reviewBudget.max_papers,
        max_sections: reviewBudget.max_sections,
        budget: reviewBudgetPayload(),
        retrieval: {
          chunk_k_per_paper: reviewBudget.chunk_k_per_paper,
          use_fulltext: true,
          use_abstract_fallback: true,
        },
      });
      setLastReviewCostInfo({
        budget: data.budget,
        cache: data.cache,
        cost: data.cost,
      });
      setPreparedReviewPlan(data);
      const pl = data.plan && typeof data.plan === "object" ? data.plan : {};
      setEditableReviewPlan({
        sections: Array.isArray(pl.sections) ? pl.sections.map((s) => ({ ...s })) : [],
        warnings: Array.isArray(pl.warnings) ? [...pl.warnings] : [],
        must_not_claim: Array.isArray(pl.must_not_claim) ? [...pl.must_not_claim] : [],
      });
      setReviewPlanWarnings(data.warnings || []);
      await loadReviewRuns();
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsPreparingReviewPlan(false);
    }
  }

  async function approveEvidenceFirstReviewPlan() {
    if (!token || !preparedReviewPlan?.review_run_id || !editableReviewPlan) return;
    setIsApprovingReviewPlan(true);
    try {
      const data = await api(`/review-runs/${preparedReviewPlan.review_run_id}/plan`, "PATCH", token, {
        plan: editableReviewPlan,
        approval_notes: "",
      });
      setPreparedReviewPlan((prev) =>
        prev
          ? {
              ...prev,
              status: data.status,
              plan_status: data.plan_status,
              plan: data.approved_plan,
            }
          : null
      );
      const ap = data.approved_plan && typeof data.approved_plan === "object" ? data.approved_plan : {};
      setEditableReviewPlan({
        sections: Array.isArray(ap.sections) ? ap.sections.map((s) => ({ ...s })) : [],
        warnings: Array.isArray(ap.warnings) ? [...ap.warnings] : [],
        must_not_claim: Array.isArray(ap.must_not_claim) ? [...ap.must_not_claim] : [],
      });
      setReviewPlanWarnings(data.warnings || []);
      await loadReviewRuns();
      setNoticeWithToast("Review plan approved.");
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsApprovingReviewPlan(false);
    }
  }

  function toggleExpansionCandidate(id, checked) {
    setSelectedExpansionCandidateIds((prev) => {
      if (checked) {
        return prev.includes(id) ? prev : [...prev, id];
      }
      return prev.filter((x) => x !== id);
    });
  }

  async function detectReviewGaps() {
    if (!token || !preparedReviewPlan?.review_run_id) return;
    setIsDetectingReviewGaps(true);
    try {
      const data = await api(
        `/review-runs/${preparedReviewPlan.review_run_id}/detect-gaps`,
        "POST",
        token,
        { max_gaps: 5 }
      );
      setReviewGaps(data.gaps || []);
      setNoticeWithToast(`Detected ${(data.gaps || []).length} gap(s).`);
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsDetectingReviewGaps(false);
    }
  }

  async function searchExpansionEvidence() {
    if (!token || !preparedReviewPlan?.review_run_id) return;
    setIsSearchingExpansion(true);
    try {
      const data = await api(
        `/review-runs/${preparedReviewPlan.review_run_id}/expansion-search`,
        "POST",
        token,
        { max_queries: 3, max_candidates_per_query: 5 }
      );
      setExpansionQueries(data.queries || []);
      setExpansionCandidates(data.candidates || []);
      setSelectedExpansionCandidateIds([]);
      setNoticeWithToast(
        `Expansion search: ${(data.queries || []).length} queries, ${(data.candidates || []).length} candidates.`
      );
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsSearchingExpansion(false);
    }
  }

  async function approveSelectedExpansionCandidates() {
    if (!token || !preparedReviewPlan?.review_run_id) return;
    if (!selectedExpansionCandidateIds.length) {
      setErrorWithToast("Select at least one expansion candidate.");
      return;
    }
    setIsApprovingExpansion(true);
    try {
      const data = await api(
        `/review-runs/${preparedReviewPlan.review_run_id}/expansion-approve`,
        "POST",
        token,
        {
          candidate_ids: selectedExpansionCandidateIds,
          max_approved_extra_papers: 5,
          add_to_reading_list: true,
          extract_evidence: true,
        }
      );
      setSelectedExpansionCandidateIds([]);
      if (data.candidates?.length) {
        setExpansionCandidates((prev) => {
          const byId = new Map(prev.map((c) => [c.id, c]));
          for (const c of data.candidates) {
            byId.set(c.id, c);
          }
          return [...byId.values()];
        });
      }
      setPreparedReviewPlan((prev) =>
        prev ? { ...prev, evidence_count: (prev.evidence_count || 0) + (data.evidence_created_count || 0) } : prev
      );
      await loadReviewRuns();
      setNoticeWithToast(
        `Approved ${data.approved_count || 0} paper(s); ${data.evidence_created_count || 0} evidence card(s) added.`
      );
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsApprovingExpansion(false);
    }
  }

  async function refreshPlanAfterExpansion() {
    if (!token || !preparedReviewPlan?.review_run_id) return;
    setIsRefreshingPlanAfterExpansion(true);
    try {
      const data = await api(
        `/review-runs/${preparedReviewPlan.review_run_id}/refresh-plan`,
        "POST",
        token,
        { max_sections: reviewBudget.max_sections || 5, replace_existing_plan: true }
      );
      const pl = data.plan && typeof data.plan === "object" ? data.plan : {};
      setEditableReviewPlan({
        sections: Array.isArray(pl.sections) ? pl.sections.map((s) => ({ ...s })) : [],
        warnings: Array.isArray(pl.warnings) ? [...pl.warnings] : [],
        must_not_claim: Array.isArray(pl.must_not_claim) ? [...pl.must_not_claim] : [],
      });
      setPreparedReviewPlan((prev) =>
        prev
          ? {
              ...prev,
              plan: pl,
              plan_status: "needs_user_review",
              status: "planned",
              evidence_count: data.evidence_count ?? prev.evidence_count,
            }
          : null
      );
      setReviewGaps(data.gaps || reviewGaps);
      setNoticeWithToast("Plan refreshed after expansion. Re-approve before generation.");
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsRefreshingPlanAfterExpansion(false);
    }
  }

  async function generateApprovedReview() {
    if (!token || !preparedReviewPlan?.review_run_id) return;
    setIsGeneratingApprovedReview(true);
    setReviewLoading(true);
    try {
      const data = await api(`/review-runs/${preparedReviewPlan.review_run_id}/generate`, "POST", token, {
        save_to_topic: true,
        force: false,
      });
      setReviewText(data.review || "");
      const metrics = data.metrics && typeof data.metrics === "object" ? data.metrics : {};
      setReviewMeta({
        paperCount: data.paper_count || 0,
        cached: false,
        topicTitle: data.topic_title || selectedTopic?.title || "",
        evidenceFirst: true,
        evidenceCount: data.evidence_count,
        sectionCount: data.section_count,
        reviewRunId: data.review_run_id,
        warnings: data.warnings || [],
        status: data.status,
        cachedEvidenceCount: data.cached_evidence_count,
        metrics,
      });
      setLastReviewCostInfo({
        budget: data.budget,
        cache: data.cache,
        cost: data.cost,
      });
      await refreshTopics();
      await loadReviewRuns();
      setNoticeWithToast("Review generated from approved plan.");
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsGeneratingApprovedReview(false);
      setReviewLoading(false);
    }
  }

  async function loadReviewRunEvidence() {
    if (!token || !reviewMeta?.reviewRunId) return;
    await openReviewRun(reviewMeta.reviewRunId);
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
      setErrorWithToast(e.message);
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
    setReviewRunDetail(null);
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
      setNoticeWithToast("Topic created");
      setTopicTitle("");
      setTopicDescription("");
      await refreshTopics();
      // Select the newly created topic and navigate to research tab
      setSelectedTopicId(newTopic.id);
      setCurrentPage("research");
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function deleteTopic(topicId) {
    if (!confirm("Delete this topic? This cannot be undone.")) return;
    try {
      await api(`/topics/${topicId}`, "DELETE", token);
      setNoticeWithToast("Topic deleted");
      if (selectedTopicId === topicId) setSelectedTopicId(null);
      await refreshTopics();
    } catch (e) {
      setErrorWithToast(e.message);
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
      setNoticeWithToast("Topic updated");
      setEditingTopicId(null);
      setEditingTopicTitle("");
      setEditingTopicDescription("");
      await refreshTopics();
    } catch (e) {
      setErrorWithToast(e.message);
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

  function clearQueryPlanState() {
    setQueryPlanPreview(null);
    setEnabledVariantIndices([]);
    setClarifyingAnswers({});
    setClarifyingSnapshotAtPlan({});
    setQueryPlanApproved(false);
    setQueryPlanStale(false);
  }

  async function handlePaperUpload(e) {
    const file = e.target.files?.[0];
    if (!file || !token || !selectedTopicId) return;

    setIsLoading(true);
    setLoadingMessage("Uploading PDF and building paper-aware query plan...");
    setError("");
    clearQueryPlanState();

    try {
      const form = new FormData();
      form.append("file", file);

      const resp = await fetch(`${API_BASE}/paper-context/upload?topic_id=${selectedTopicId}`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });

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
        throw new Error(data?.detail || text || `HTTP ${resp.status}`);
      }

      const newPaperContextId = data.id;

      setPaperContextId(newPaperContextId);
      setUploadedPaperName(data.filename || file.name);
      setUploadedPaperProfile(data.paper_profile || null);
      setSearchMode("paper_aware");

      clearQueryPlanState();
      setQuery("");

      setLoadingMessage("Generating query plan from uploaded paper...");

      const planData = await api("/query-plan", "POST", token, {
        topic_id: selectedTopicId,
        original_query: null,
        search_mode: "paper_aware",
        paper_context_id: newPaperContextId,
        relation_types: relationTypes,
        clarifying_answers: {},
        max_query_variants: 8,
      });

      const plan = planData.plan || null;
      setQueryPlanPreview(plan);

      if (plan) {
        setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
        setClarifyingSnapshotAtPlan({});
        setQueryPlanApproved(false);
        setQueryPlanStale(false);
      }

      setNotice(
        "PDF uploaded and query plan generated from the paper. Review and approve the plan before searching."
      );
    } catch (err) {
      setError(err.message || "Upload failed");
      clearQueryPlanState();
      setUploadedPaperProfile(null);
    } finally {
      setIsLoading(false);
      setLoadingMessage("");
      e.target.value = "";
    }
  }

  function buildQueryPlanRequestBody() {
    const mode =
      searchMode === "simple_live" ? "llm_text" : searchMode === "live" ? "simple_live" : searchMode;
    return {
      topic_id: selectedTopicId,
      original_query: searchMode === "paper_aware" ? null : query.trim(),
      search_mode: mode,
      paper_context_id:
        searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
          ? paperContextId
          : null,
      relation_types:
        searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
          ? relationTypes
          : [],
      clarifying_answers: clarifyingAnswers,
      max_query_variants: 8,
    };
  }

  function buildQueryPlanOverrideForSearch() {
    if (!queryPlanPreview) return null;
    const variants = (queryPlanPreview.query_variants || []).filter((_, i) =>
      enabledVariantIndices.includes(i)
    );
    return { ...queryPlanPreview, query_variants: variants };
  }

  function toggleVariantIndex(idx) {
    setEnabledVariantIndices((prev) => {
      const has = prev.includes(idx);
      const next = has ? prev.filter((x) => x !== idx) : [...prev, idx].sort((a, b) => a - b);
      return next;
    });
    setQueryPlanApproved(false);
  }

  async function runSearch() {
    if (!token) return;
    const isPaperAware = searchMode === "paper_aware";

    if (!selectedTopicId) {
      setError("Select a topic first.");
      return;
    }

    if (isPaperAware && !paperContextId) {
      setError("Upload a PDF first for paper-aware search.");
      return;
    }

    if (!isPaperAware && !query.trim()) {
      setError("Enter a search query.");
      return;
    }

    const planningMode = ["llm_text", "paper_aware", "hybrid"].includes(searchMode);

    if (planningMode && !queryPlanPreview) {
      setError("");
      setIsLoading(true);
      setLoadingMessage("Building query plan...");
      try {
        const data = await api("/query-plan", "POST", token, buildQueryPlanRequestBody());
        const plan = data.plan || null;
        setQueryPlanPreview(plan);
        if (plan) {
          setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
          setClarifyingSnapshotAtPlan({ ...clarifyingAnswers });
          setQueryPlanStale(false);
          setQueryPlanApproved(false);
        }
        setNotice(
          "Query plan ready. Answer clarifying questions if any, use Refresh plan after edits, approve the plan, then search."
        );
      } catch (e) {
        setError(e.message);
        setQueryPlanPreview(null);
        setEnabledVariantIndices([]);
        setClarifyingSnapshotAtPlan({});
        setQueryPlanStale(false);
        setQueryPlanApproved(false);
      } finally {
        setIsLoading(false);
        setLoadingMessage("");
      }
      return;
    }

    if (planningMode && queryPlanStale) {
      setError("");
      setIsLoading(true);
      setLoadingMessage("Refreshing query plan...");
      try {
        const data = await api("/query-plan", "POST", token, buildQueryPlanRequestBody());
        const plan = data.plan || null;
        setQueryPlanPreview(plan);
        if (plan) {
          setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
          setClarifyingSnapshotAtPlan({ ...clarifyingAnswers });
          setQueryPlanStale(false);
          setQueryPlanApproved(false);
        }
        setNotice("Query plan refreshed. Review, approve, then search.");
      } catch (e) {
        setError(e.message);
      } finally {
        setIsLoading(false);
        setLoadingMessage("");
      }
      return;
    }

    if (planningMode && hasUnansweredClarifyingQuestions(queryPlanPreview, clarifyingAnswers)) {
      setError("Answer every clarifying question before searching.");
      return;
    }

    if (planningMode && !queryPlanApproved) {
      setError("Approve the query plan before searching.");
      return;
    }

    if (planningMode && enabledVariantIndices.length === 0) {
      setError("Enable at least one query variant.");
      return;
    }

    setIsSearching(true);
    setIsLoading(true);
    setError("");

    try {
      let keywordsForSearch = [...selectedKeywords];

      if (searchMode !== "paper_aware" && keywordsForSearch.length === 0) {
        setLoadingMessage("Extracting keywords with AI...");
        const extractData = await api("/extract-keywords", "POST", token, { query: query.trim() });
        keywordsForSearch = extractData.keywords || [];
        setAiExtractedKeywords(keywordsForSearch);
        setSelectedKeywords(keywordsForSearch);
      }

      if (searchMode === "paper_aware" && !query.trim()) {
        keywordsForSearch = [];
      }
      setLoadingMessage("Searching papers...");

      const usePlanning =
        searchMode === "llm_text" ||
        searchMode === "paper_aware" ||
        searchMode === "hybrid";

      const data = await api("/search", "POST", token, {
        topic_id: selectedTopicId,
        query: searchMode === "paper_aware" ? null : query.trim(),
        top_k: Number(topK),
        search_mode: searchMode === "live" ? "simple_live" : searchMode,
        use_query_planning: usePlanning,
        use_personalization: usePersonalization,
        excluded_keywords: excludedKeywords,
        ai_extracted_keywords: keywordsForSearch,
        paper_context_id:
          searchMode === "paper_aware" || searchMode === "hybrid" ? paperContextId : null,
        relation_types:
          searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
            ? relationTypes
            : [],
        clarifying_answers: clarifyingAnswers,
        max_query_variants: 8,
        max_candidates_per_query: 20,
        query_plan_override: planningMode ? buildQueryPlanOverrideForSearch() : null,
      });
      setResults(data.results || []);
      setLastSearchMeta({
        search_run_id: data.search_run_id ?? null,
        search_mode: data.search_mode,
        warnings: data.warnings || [],
        query_plan: data.query_plan || null,
      });
      await loadSearchHistory();
      setAiExtractedKeywords([]);
      setSelectedKeywords([]);
    } catch (e) {
      setErrorWithToast(e.message);
    } finally {
      setIsSearching(false);
      setIsLoading(false);
      setLoadingMessage("");
    }
  }

  async function previewQueryPlan() {
    if (!token || !selectedTopicId) return;

    if (searchMode === "paper_aware" && !paperContextId) {
      setError("Upload a PDF first to preview a paper-aware query plan.");
      return;
    }

    if (searchMode !== "paper_aware" && !query.trim()) {
      setError("Enter a search query to preview a query plan.");
      return;
    }

    setPreviewPlanLoading(true);
    setError("");
    try {
      const data = await api("/query-plan", "POST", token, buildQueryPlanRequestBody());
      const plan = data.plan || null;
      setQueryPlanPreview(plan);
      if (plan) {
        setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
        setClarifyingSnapshotAtPlan({ ...clarifyingAnswers });
        setQueryPlanStale(false);
        setQueryPlanApproved(false);
      }
      setNotice("Query plan preview updated.");
    } catch (e) {
      setError(e.message);
      setQueryPlanPreview(null);
      setEnabledVariantIndices([]);
      setClarifyingSnapshotAtPlan({});
      setQueryPlanStale(false);
      setQueryPlanApproved(false);
    } finally {
      setPreviewPlanLoading(false);
    }
  }

  async function extractKeywordsFromQuery() {
    if (!query.trim() || !token) return;
    setIsExtractingKeywords(true);
    try {
      const data = await api("/extract-keywords", "POST", token, { query });
      const kws = data.keywords || [];
      setAiExtractedKeywords(kws);
      setSelectedKeywords(kws);
      setNotice(`Extracted ${kws.length} keyword(s). Adjust checkboxes before searching.`);
    } catch (e) {
      console.error("Failed to extract keywords:", e.message);
      setError(e.message);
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

  function togglePaperExpand(paperId) {
    setExpandedPapers((prev) => ({ ...prev, [paperId]: !prev[paperId] }));
  }

  async function savePaper(item) {
    setIsLoading(true);
    setLoadingMessage("Saving paper...");
    try {
      await api("/reading-list/save", "POST", token, {
        topic_id: selectedTopicId,
        search_run_id: lastSearchMeta?.search_run_id ?? null,
        ...item,
      });
      setNoticeWithToast("Paper saved to reading list");
      await refreshReadingList();
    } catch (e) {
      setErrorWithToast(e.message);
    }
    setIsLoading(false);
    setLoadingMessage("");
  }

  async function saveAnnotation(itemId) {
    const note = annotationsDraft[itemId] || "";
    if (!note.trim()) return;
    try {
      await api(`/reading-list/${itemId}/annotations`, "POST", token, { note });
      setAnnotationsDraft((prev) => ({ ...prev, [itemId]: "" }));
      await refreshReadingList();
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function deleteReadingItem(itemId) {
    if (!confirm("Delete this saved paper?")) return;
    try {
      await api(`/reading-list/${itemId}`, "DELETE", token);
      setNoticeWithToast("Paper removed from reading list");
      await refreshReadingList();
    } catch (e) {
      setErrorWithToast(e.message);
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
      setErrorWithToast(e.message);
    }
  }

  async function updateUser(userId) {
    try {
      const payload = userDraft[userId];
      await api(`/admin/users/${userId}`, "PATCH", token, payload);
      setNoticeWithToast("User updated");
      await refreshUsers();
      const profile = await api("/auth/me", "GET", token);
      setMe(profile);
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function toggleUserActive(userId, isActive) {
    try {
      await api(`/admin/users/${userId}`, "PATCH", token, { is_active: isActive });
      setNoticeWithToast(`User ${isActive ? "activated" : "deactivated"}`);
      await refreshUsers();
    } catch (e) {
      setErrorWithToast(e.message);
    }
  }

  async function deleteUser(userId) {
    if (!confirmDelete[userId]) {
      setErrorWithToast("Tick confirm delete first");
      return;
    }
    try {
      await api(`/admin/users/${userId}`, "DELETE", token);
      setNoticeWithToast("User deleted");
      await refreshUsers();
    } catch (e) {
      setErrorWithToast(e.message);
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
    ...(me?.is_admin ? [{ id: "admin", label: "Admin" }] : []),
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

        {toast && (
          <div className={`toast toast-${toast.type}`}>
            {toast.message}
          </div>
        )}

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
                  
{annotationKeywords.length > 0 && (
                    <div className="filter-section" style={{ marginBottom: "1.5rem", padding: "0.75rem", backgroundColor: "rgba(24, 63, 62, 0.08)", borderRadius: "6px", border: "1px solid rgba(24, 63, 62, 0.12)" }}>
                      <h4 style={{ marginTop: 0, marginBottom: "0.5rem", fontSize: "14px", color: "#183f3e" }}>Annotation Keywords (from saved papers)</h4>
                      <span style={{ color: "#607473", fontSize: "0.8rem", marginBottom: "0.5rem", display: "block" }}>
                        Keywords from your annotations - click to exclude from search
                      </span>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                        {annotationKeywords.map((keyword) => (
                          <div key={keyword} style={{ display: "inline-flex", alignItems: "stretch" }}>
                            <button
                              type="button"
                              className="keyword-tag"
                              onClick={() => toggleExcludedKeyword(keyword)}
                              title="Click to exclude this keyword from search"
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "0.5rem",
                                padding: "0.2rem 0.6rem",
                                backgroundColor: excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase())
                                  ? "#d6e4ff"
                                  : "#183f3e",
                                border: "1px solid #183f3e",
                                borderRight: "none",
                                borderRadius: "4px 0 0 4px",
                                fontSize: "0.8rem",
                                cursor: "pointer",
                                color: excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase()) ? "#333" : "#fff",
                              }}
                            >
                              {keyword}
                            </button>
                            <button
                              type="button"
                              onClick={() => toggleExcludedKeyword(keyword)}
                              title={excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase()) ? "Include in search" : "Exclude from search"}
                              style={{
                                padding: "0.2rem 0.4rem",
                                backgroundColor: excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase()) ? "#fff3cd" : "#183f3e",
                                border: "1px solid #183f3e",
                                borderRadius: "0 4px 4px 0",
                                fontSize: "0.75rem",
                                cursor: "pointer",
                                color: excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase()) ? "#666" : "#fff",
                              }}
                            >
                              {excludedKeywords.some((item) => item.trim().toLowerCase() === keyword.trim().toLowerCase()) ? "+" : "×"}
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  <div style={{ marginBottom: "1rem", display: "flex", alignItems: "center", gap: "0.75rem" }}>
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

                  <div style={{ marginBottom: "1rem", display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "center" }}>
                    <label style={{ color: "#607473", fontSize: "13px", fontWeight: "500" }}>Search mode:</label>
                    <select
                      className="field"
                      style={{ 
                        maxWidth: "200px", 
                        padding: "8px 12px", 
                        fontSize: "14px",
                        border: "1px solid #d1d5db",
                        borderRadius: "6px",
                        background: "#fff",
                        color: "#183f3e",
                        fontWeight: "500"
                      }}
                      value={searchMode}
                      onChange={(e) => setSearchMode(e.target.value)}
                    >
                      <option value="simple_live">Simple live</option>
                      <option value="llm_text">LLM text (multi-query)</option>
                      <option value="paper_aware">Paper-aware (needs PDF)</option>
                      <option value="hybrid">Hybrid (live + index)</option>
                    </select>
                    {(searchMode === "paper_aware" || searchMode === "hybrid") && (
                      <label style={{ fontSize: "13px", color: "#183f3e", background: "#f0f4f4", padding: "4px 10px", borderRadius: "6px" }}>
                        {searchMode === "hybrid" ? "Optional" : "PDF"}{" "}
                        <input type="file" accept=".pdf" onChange={handlePaperUpload} style={{ fontSize: "12px" }} />
                        {uploadedPaperName ? ` — ${uploadedPaperName}` : ""}
                      </label>
                    )}
                    {paperContextId ? (
                      <button
                        type="button"
                        className="button button-small"
                        style={{ background: "#e8e8e8", color: "#333", fontSize: "12px" }}
                        onClick={() => {
                          setPaperContextId(null);
                          setUploadedPaperName("");
                          setUploadedPaperProfile(null);
                          clearQueryPlanState();
                        }}
                      >
                        Clear PDF
                      </button>
                    ) : null}
                  </div>

                  {(searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)) && (
                    <div style={{ marginBottom: "1rem", fontSize: "13px", color: "#183f3e" }}>
                      <span style={{ display: "block", marginBottom: "8px", fontWeight: "500" }}>Relation focus:</span>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                        {[
                          ["same_problem", "Same problem"],
                          ["same_method", "Same method"],
                          ["same_dataset", "Same dataset"],
                          ["improve_limitation", "Limitations"],
                          ["compare_baseline", "Baselines"],
                          ["survey_background", "Survey"],
                          ["recent_extensions", "Recent work"],
                          ["opposite_or_contrastive", "Contrastive"],
                        ].map(([id, label]) => (
                          <label key={id} style={{ 
                            display: "inline-flex", 
                            alignItems: "center", 
                            gap: "4px",
                            padding: "4px 10px",
                            background: relationTypes.includes(id) ? "#183f3e" : "#f5f5f5",
                            color: relationTypes.includes(id) ? "#fff" : "#333",
                            borderRadius: "12px",
                            cursor: "pointer",
                            fontSize: "12px"
                          }}>
                            <input
                              type="checkbox"
                              checked={relationTypes.includes(id)}
                              onChange={() => {
                                setRelationTypes((prev) =>
                                  prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                                );
                              }}
                              style={{ display: "none" }}
                            />
                            {label}
                          </label>
                        ))}
                      </div>
                    </div>
                  )}

                  {searchMode === "paper_aware" && uploadedPaperProfile && (
                    <div
                      className="card"
                      style={{
                        marginTop: "0.75rem",
                        padding: "0.75rem 1rem",
                        background: "#fafcfc",
                        border: "1px solid #dce3e3",
                        borderRadius: "8px",
                        fontSize: "13px",
                      }}
                    >
                      <strong style={{ color: "#183f3e" }}>Extracted paper profile</strong>
                      <div className="muted">Title: {uploadedPaperProfile.title || "Unknown"}</div>
                      <div className="muted">Problem: {uploadedPaperProfile.problem || "N/A"}</div>
                      <div className="muted">Task: {uploadedPaperProfile.task || "N/A"}</div>
                      <div className="muted">Methods: {(uploadedPaperProfile.methods || []).join(", ") || "N/A"}</div>
                      <div className="muted">Datasets: {(uploadedPaperProfile.datasets || []).join(", ") || "N/A"}</div>
                    </div>
                  )}

                  {lastSearchMeta?.warnings?.length > 0 && (
                    <div className="alert alert-error" style={{ marginBottom: "1rem" }}>
                      {lastSearchMeta.warnings.join(" ")}
                    </div>
                  )}

                  <div className="search-bar">
                    {searchMode !== "paper_aware" ? (
                      <input
                        className="field"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            runSearch();
                          }
                        }}
                        placeholder="Describe the research question"
                        style={{ flex: 1, minWidth: "200px" }}
                      />
                    ) : (
                      <div className="muted" style={{ flex: 1, minWidth: "260px", fontSize: "13px", color: "#607473" }}>
                        Search queries will be generated from the uploaded PDF. Upload a paper, review the generated plan,
                        then approve it before searching.
                      </div>
                    )}
                    <input className="field field-small" type="number" min="5" max="30" value={topK} onChange={(e) => setTopK(e.target.value)} style={{ width: "60px" }} />
                    {searchMode !== "paper_aware" && (
                      <button
                        type="button"
                        className="button"
                        onClick={extractKeywordsFromQuery}
                        disabled={isExtractingKeywords || !query.trim()}
                        style={{ background: "#f5f5f5", color: "#333", border: "1px solid #ddd" }}
                      >
                        {isExtractingKeywords ? "⏳ Extracting…" : "🔑 Extract"}
                      </button>
                    )}
                    {["llm_text", "paper_aware", "hybrid"].includes(searchMode) && (
                      <button
                        type="button"
                        className="button"
                        onClick={previewQueryPlan}
                        disabled={previewPlanLoading || (searchMode === "paper_aware" && !paperContextId)}
                        style={{ background: "#e8f4f4", color: "#183f3e", border: "1px solid #183f3e" }}
                      >
                        {previewPlanLoading ? "⏳ Planning…" : "📋 Preview Plan"}
                      </button>
                    )}
                    <button className="button button-primary" onClick={runSearch} disabled={isSearching} style={{ padding: "10px 20px", fontWeight: "600" }}>
                      {isSearching ? "⏳ Searching..." : "🔍 Search"}
                    </button>
                  </div>
                  {queryPlanPreview && ["llm_text", "paper_aware", "hybrid"].includes(searchMode) && (
                    <div
                      style={{
                        marginTop: "1rem",
                        padding: "1rem",
                        backgroundColor: "#fafcfc",
                        borderRadius: "10px",
                        border: "1px solid #dce3e3",
                        fontSize: "13px",
                        color: "#183f3e",
                        boxShadow: "0 2px 8px rgba(24,63,62,0.08)"
                      }}
                    >
                      <div style={{ 
                        fontWeight: 700, 
                        marginBottom: "12px", 
                        fontSize: "15px",
                        paddingBottom: "8px",
                        borderBottom: "2px solid #183f3e",
                        display: "flex",
                        alignItems: "center",
                        gap: "8px"
                      }}>
                        📋 Query Plan
                      </div>
                      <div style={{ marginBottom: "6px" }}>
                        <strong>Goal:</strong> {queryPlanPreview.research_intent?.primary_goal}
                      </div>
                      {(queryPlanPreview.clarifying_questions || []).length > 0 && (
                        <div style={{ marginTop: "0.5rem" }}>
                          <div style={{ fontWeight: 600, marginBottom: "6px" }}>Clarifying questions</div>
                          {(queryPlanPreview.clarifying_questions || []).map((q) => (
                            <div key={q.id} style={{ marginBottom: "0.5rem" }}>
                              <div>{q.question}</div>
                              {q.reason ? (
                                <div style={{ fontSize: "12px", color: "#607473", marginTop: "2px" }}>
                                  {q.reason}
                                </div>
                              ) : null}
                              <ClarifyingAnswerField
                                q={q}
                                clarifyingAnswers={clarifyingAnswers}
                                setClarifyingAnswers={setClarifyingAnswers}
                              />
                            </div>
                          ))}
                        </div>
                      )}
                      {(queryPlanPreview.query_variants || []).length > 0 && (
                        <div style={{ marginTop: "0.5rem" }}>
                          <div style={{ fontWeight: 600, marginBottom: "6px" }}>Generated queries</div>
                          <ul style={{ margin: 0, paddingLeft: "0", listStyle: "none" }}>
                            {(queryPlanPreview.query_variants || []).map((v, i) => (
                              <li
                                key={i}
                                style={{
                                  marginBottom: "0.35rem",
                                  display: "flex",
                                  gap: "8px",
                                  alignItems: "flex-start",
                                }}
                              >
                                <label style={{ display: "flex", alignItems: "flex-start", gap: "6px", cursor: "pointer" }}>
                                  <input
                                    type="checkbox"
                                    checked={enabledVariantIndices.includes(i)}
                                    onChange={() => toggleVariantIndex(i)}
                                    style={{ marginTop: "3px" }}
                                  />
                                  <span>
                                    <b>{v.type}</b> [{Number(v.priority).toFixed(2)}]: {v.query}
                                    {v.rationale ? (
                                      <div style={{ fontSize: "12px", color: "#607473" }}>{v.rationale}</div>
                                    ) : null}
                                  </span>
                                </label>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      <div style={{ marginTop: "0.5rem", display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center" }}>
                        {queryPlanStale ? (
                          <span style={{ color: "#b45309", fontWeight: 600 }}>Plan out of date — press Search to refresh</span>
                        ) : queryPlanApproved ? (
                          <span style={{ color: "#166534", fontWeight: 600 }}>Plan approved</span>
                        ) : (
                          <span style={{ color: "#607473" }}>Not approved</span>
                        )}
                        <button
                          type="button"
                          className="button"
                          onClick={() => setQueryPlanApproved(true)}
                          disabled={
                            queryPlanStale ||
                            hasUnansweredClarifyingQuestions(queryPlanPreview, clarifyingAnswers) ||
                            enabledVariantIndices.length === 0
                          }
                        >
                          Approve query plan
                        </button>
                      </div>
                      <div style={{ marginTop: "0.5rem", color: "#607473" }}>
                        {(queryPlanPreview.query_variants || []).length} query variants · confidence{" "}
                        {typeof queryPlanPreview.confidence === "number"
                          ? queryPlanPreview.confidence.toFixed(2)
                          : "—"}
                      </div>
                    </div>
                  )}
                  {aiExtractedKeywords.length > 0 && (
                    <div style={{ marginTop: "0.75rem", padding: "0.75rem", backgroundColor: "rgba(24, 63, 62, 0.08)", borderRadius: "6px", border: "1px solid rgba(24, 63, 62, 0.12)" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.5rem" }}>
                        <strong style={{ fontSize: "14px", color: "#183f3e" }}>AI keywords for ranking</strong>
                        <span style={{ color: "#607473", fontSize: "0.8rem" }}>
                          (checked terms are sent with the next search; extract again to refresh)
                        </span>
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
                        {aiExtractedKeywords.map((keyword) => (
                          <div key={keyword} style={{ display: "inline-flex", alignItems: "center", gap: "0" }}>
                            <label style={{ display: "flex", alignItems: "center", gap: "0.25rem", padding: "0.2rem 0.6rem", backgroundColor: selectedKeywords.includes(keyword) ? "#183f3e" : "#fff", border: "1px solid #183f3e", borderRight: "none", borderRadius: "4px 0 0 4px", cursor: "pointer", fontSize: "0.8rem", color: selectedKeywords.includes(keyword) ? "#fff" : "#183f3e" }}>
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
                              style={{ padding: "0.2rem 0.4rem", backgroundColor: selectedKeywords.includes(keyword) ? "#183f3e" : "#fff", border: "1px solid #183f3e", borderLeft: "none", borderRadius: "0 4px 4px 0", fontSize: "0.75rem", cursor: "pointer", color: selectedKeywords.includes(keyword) ? "#fff" : "#183f3e" }}
                            >
                              ×
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  <section className="panel" style={{ marginTop: 16 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <h3 style={{ margin: 0 }}>Search History</h3>
                      <button
                        type="button"
                        className="button button-secondary"
                        onClick={loadSearchHistory}
                        disabled={isLoadingHistory || !selectedTopicId}
                      >
                        {isLoadingHistory ? "Loading..." : "Refresh"}
                      </button>
                    </div>
                    {searchHistory.length === 0 ? (
                      <p style={{ color: "#607473" }}>No search history yet.</p>
                    ) : (
                      <div style={{ display: "grid", gap: 8, marginTop: 12 }}>
                        {searchHistory.map((run) => (
                          <button
                            type="button"
                            key={run.id}
                            className="button button-secondary"
                            onClick={() => openSearchRun(run.id)}
                            style={{ textAlign: "left", justifyContent: "flex-start" }}
                          >
                            <div>
                              <div><strong>{run.query}</strong></div>
                              <div style={{ fontSize: 12, color: "#607473" }}>
                                {run.search_mode} · {run.status} · {run.result_count} results · {run.latency_ms} ms
                              </div>
                            </div>
                          </button>
                        ))}
                      </div>
                    )}
                  </section>
                  {selectedSearchRun && (
                    <section className="panel" style={{ marginTop: 16 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <h3 style={{ margin: 0 }}>Search Trace</h3>
                        <button type="button" className="button button-secondary" onClick={() => setSelectedSearchRun(null)}>Close</button>
                      </div>
                      <p style={{ color: "#607473" }}>
                        <strong>Query:</strong> {selectedSearchRun.query}<br />
                        <strong>Mode:</strong> {selectedSearchRun.search_mode}<br />
                        <strong>Status:</strong> {selectedSearchRun.status}<br />
                        <strong>Latency:</strong> {selectedSearchRun.latency_ms} ms
                        {selectedSearchRun.error ? (
                          <>
                            <br />
                            <span style={{ color: "#b91c1c" }}><strong>Error:</strong> {selectedSearchRun.error}</span>
                          </>
                        ) : null}
                      </p>
                      {selectedSearchRun.query_plan && (
                        <details open>
                          <summary><strong>Query plan</strong></summary>
                          <pre style={{ whiteSpace: "pre-wrap" }}>
                            {JSON.stringify(selectedSearchRun.query_plan, null, 2)}
                          </pre>
                        </details>
                      )}
                      <details open>
                        <summary><strong>Variant traces</strong></summary>
                        <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
                          {(selectedSearchRun.variant_traces || []).map((t) => (
                            <div key={t.id} style={{ border: "1px solid #d8e2df", borderRadius: 8, padding: 8 }}>
                              <div><strong>{t.query_variant}</strong></div>
                              <div style={{ fontSize: 12, color: "#607473" }}>
                                {t.provider} · {t.variant_type} · raw {t.raw_candidate_count} · filtered {t.filtered_candidate_count} · deduped {t.deduped_candidate_count} · {t.latency_ms} ms
                              </div>
                              {t.error && <div style={{ color: "#b91c1c" }}>{t.error}</div>}
                            </div>
                          ))}
                        </div>
                      </details>
                      <details>
                        <summary><strong>Returned results</strong></summary>
                        <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
                          {(selectedSearchRun.results || []).map((r) => (
                            <div key={r.id} style={{ border: "1px solid #d8e2df", borderRadius: 8, padding: 8 }}>
                              <div><strong>#{r.rank} — {r.title}</strong></div>
                              <div style={{ fontSize: 12, color: "#607473" }}>
                                {r.provider} · {r.year} · score {r.relevance_score}
                              </div>
                              <details>
                                <summary>Score breakdown</summary>
                                <pre style={{ whiteSpace: "pre-wrap" }}>
                                  {JSON.stringify(r.score_breakdown, null, 2)}
                                </pre>
                              </details>
                              <details>
                                <summary>Matched query variants</summary>
                                <pre style={{ whiteSpace: "pre-wrap" }}>
                                  {JSON.stringify(r.matched_query_variants, null, 2)}
                                </pre>
                              </details>
                            </div>
                          ))}
                        </div>
                      </details>
                      {(selectedSearchRun.llm_traces || []).length > 0 && (
                        <details>
                          <summary><strong>LLM traces</strong></summary>
                          <pre style={{ whiteSpace: "pre-wrap" }}>
                            {JSON.stringify(selectedSearchRun.llm_traces, null, 2)}
                          </pre>
                        </details>
                      )}
                    </section>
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
              {lastSearchMeta?.query_plan && (
                <div
                  className="card"
                  style={{
                    marginBottom: "1rem",
                    padding: "1rem",
                    backgroundColor: "rgba(24, 63, 62, 0.06)",
                    borderRadius: "8px",
                    border: "1px solid rgba(24, 63, 62, 0.12)",
                  }}
                >
                  <h3 style={{ marginTop: 0, fontSize: "1rem" }}>Search query plan used</h3>
                  <p style={{ margin: "0.35rem 0", fontSize: "13px" }}>
                    <b>Mode:</b> {lastSearchMeta.search_mode}
                  </p>
                  <p style={{ margin: "0.35rem 0", fontSize: "13px" }}>
                    <b>Goal:</b> {lastSearchMeta.query_plan.research_intent?.primary_goal}
                  </p>
                  <h4 style={{ fontSize: "0.9rem", marginBottom: "0.35rem" }}>Query variants</h4>
                  <ul style={{ margin: 0, paddingLeft: "1.2rem", fontSize: "13px" }}>
                    {(lastSearchMeta.query_plan.query_variants || []).map((v, i) => (
                      <li key={i} style={{ marginBottom: "0.25rem" }}>
                        <b>{v.type}</b>: {v.query}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="results-grid">
                {results.length === 0 ? (
                  <div className="empty-state">No results yet.</div>
                ) : (
                  results.map((item) => (
                    <article key={`${item.provider}-${item.provider_id}`} className="paper-card">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <p className="paper-meta">{item.provider} · Score {Number(item.relevance_score).toFixed(1)}/100</p>
                        <button 
                          className="button button-secondary button-small" 
                          onClick={() => { setSelectedScoreItem(item); setShowScoreModal(true); }}
                          style={{ fontSize: "0.75rem", padding: "0.25rem 0.5rem" }}
                        >
                          Score Details
                        </button>
                      </div>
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
onClick={() => setSelectedTopicId(topic.id)}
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
                      {reviewLoading ? "Generating..." : "Generate Fast Draft"}
                    </button>
                    <button className="button button-primary" onClick={generateLiteratureReviewV2} disabled={reviewLoading}>
                      {reviewLoading ? "Generating..." : "Generate Evidence-first Review"}
                    </button>
                    <button className="button button-secondary" onClick={() => { setEditedReview(selectedTopic?.review || reviewText || ""); setIsEditingReview(true); }}>
                      {selectedTopic?.review || reviewText ? "Edit Review" : "Write Manual"}
                    </button>
                    <button className="button button-secondary" onClick={() => exportCitations("bibtex")}>Export BibTeX</button>
                    <button className="button button-secondary" onClick={() => exportCitations("apa")}>Export APA</button>
                  </div>
                  <div
                    className="muted-line"
                    style={{
                      marginTop: "0.75rem",
                      padding: "0.75rem",
                      border: "1px solid #e0e8e8",
                      borderRadius: "8px",
                      background: "#fafcfc",
                      fontSize: "0.86rem",
                    }}
                  >
                    <p className="panel-kicker" style={{ marginBottom: "0.4rem" }}>
                      Review budget
                    </p>
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fill, minmax(140px, 1fr))",
                        gap: "0.5rem",
                        marginBottom: "0.65rem",
                        fontSize: "0.82rem",
                      }}
                    >
                      <label>
                        Max papers
                        <input
                          type="number"
                          min="1"
                          max="50"
                          className="field"
                          style={{ width: "100%", marginTop: "0.2rem" }}
                          value={reviewBudget.max_papers}
                          onChange={(e) =>
                            setReviewBudget({ ...reviewBudget, max_papers: Number(e.target.value) })
                          }
                        />
                      </label>
                      <label>
                        Max sections
                        <input
                          type="number"
                          min="1"
                          max="6"
                          className="field"
                          style={{ width: "100%", marginTop: "0.2rem" }}
                          value={reviewBudget.max_sections}
                          onChange={(e) =>
                            setReviewBudget({ ...reviewBudget, max_sections: Number(e.target.value) })
                          }
                        />
                      </label>
                      <label>
                        Chunks / paper
                        <input
                          type="number"
                          min="1"
                          max="5"
                          className="field"
                          style={{ width: "100%", marginTop: "0.2rem" }}
                          value={reviewBudget.chunk_k_per_paper}
                          onChange={(e) =>
                            setReviewBudget({
                              ...reviewBudget,
                              chunk_k_per_paper: Number(e.target.value),
                            })
                          }
                        />
                      </label>
                      <label>
                        Cost limit (USD)
                        <input
                          type="number"
                          min="0.001"
                          step="0.01"
                          className="field"
                          style={{ width: "100%", marginTop: "0.2rem" }}
                          value={reviewBudget.max_estimated_cost_usd}
                          onChange={(e) =>
                            setReviewBudget({
                              ...reviewBudget,
                              max_estimated_cost_usd: Number(e.target.value),
                            })
                          }
                        />
                      </label>
                      <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                        <input
                          type="checkbox"
                          checked={reviewBudget.enable_cache}
                          onChange={(e) =>
                            setReviewBudget({ ...reviewBudget, enable_cache: e.target.checked })
                          }
                        />
                        Use evidence cache
                      </label>
                      <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                        <input
                          type="checkbox"
                          checked={reviewBudget.force_refresh_evidence}
                          onChange={(e) =>
                            setReviewBudget({
                              ...reviewBudget,
                              force_refresh_evidence: e.target.checked,
                            })
                          }
                        />
                        Force refresh evidence
                      </label>
                      <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                        <input
                          type="checkbox"
                          checked={reviewBudget.include_metadata_only}
                          onChange={(e) =>
                            setReviewBudget({
                              ...reviewBudget,
                              include_metadata_only: e.target.checked,
                            })
                          }
                        />
                        Include metadata-only papers
                      </label>
                      <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                        <input
                          type="checkbox"
                          checked={reviewBudget.enforce_cost_limit}
                          onChange={(e) =>
                            setReviewBudget({
                              ...reviewBudget,
                              enforce_cost_limit: e.target.checked,
                            })
                          }
                        />
                        Enforce cost limit
                      </label>
                    </div>
                    {lastReviewCostInfo && (
                      <details style={{ fontSize: "0.78rem", marginBottom: "0.65rem" }}>
                        <summary>Budget / cache / cost (last run)</summary>
                        <pre style={{ maxHeight: "160px", overflow: "auto", fontSize: "0.72rem" }}>
                          {JSON.stringify(lastReviewCostInfo, null, 2)}
                        </pre>
                      </details>
                    )}
                    <p className="panel-kicker" style={{ marginBottom: "0.4rem" }}>
                      Plan approval
                    </p>
                    <div className="button-row" style={{ flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="button button-secondary"
                        onClick={prepareEvidenceFirstReviewPlan}
                        disabled={isPreparingReviewPlan || reviewLoading}
                      >
                        {isPreparingReviewPlan ? "Preparing…" : "Prepare evidence-first plan"}
                      </button>
                      <button
                        type="button"
                        className="button button-secondary"
                        onClick={approveEvidenceFirstReviewPlan}
                        disabled={!editableReviewPlan?.sections?.length || isApprovingReviewPlan}
                      >
                        {isApprovingReviewPlan ? "Saving…" : "Approve plan"}
                      </button>
                      <button
                        type="button"
                        className="button button-primary"
                        onClick={generateApprovedReview}
                        disabled={!canGenerateFromApprovedPlan || isGeneratingApprovedReview}
                      >
                        {isGeneratingApprovedReview ? "Generating…" : "Generate from approved plan"}
                      </button>
                    </div>
                    {preparedReviewPlan?.review_run_id > 0 && (
                      <p style={{ fontSize: "0.82rem", marginTop: "0.35rem" }}>
                        Run #{preparedReviewPlan.review_run_id} · {preparedReviewPlan.status} · plan{" "}
                        {preparedReviewPlan.plan_status || "—"}
                      </p>
                    )}
                    {reviewPlanWarnings.length > 0 && (
                      <ul style={{ fontSize: "0.82rem", margin: "0.35rem 0 0 1rem" }}>
                        {reviewPlanWarnings.map((w, i) => (
                          <li key={i}>{w}</li>
                        ))}
                      </ul>
                    )}
                    {preparedReviewPlan?.review_run_id > 0 && (
                      <div
                        style={{
                          marginTop: "0.75rem",
                          paddingTop: "0.65rem",
                          borderTop: "1px solid #e8eeee",
                        }}
                      >
                        <p className="panel-kicker" style={{ marginBottom: "0.4rem" }}>
                          STORM-lite expansion (one round)
                        </p>
                        <div className="button-row" style={{ flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="button button-secondary"
                            onClick={detectReviewGaps}
                            disabled={isDetectingReviewGaps}
                          >
                            {isDetectingReviewGaps ? "Detecting…" : "Detect gaps"}
                          </button>
                          <button
                            type="button"
                            className="button button-secondary"
                            onClick={searchExpansionEvidence}
                            disabled={isSearchingExpansion}
                          >
                            {isSearchingExpansion ? "Searching…" : "Search missing evidence"}
                          </button>
                          <button
                            type="button"
                            className="button button-secondary"
                            onClick={approveSelectedExpansionCandidates}
                            disabled={
                              isApprovingExpansion || selectedExpansionCandidateIds.length === 0
                            }
                          >
                            {isApprovingExpansion ? "Approving…" : "Approve selected papers"}
                          </button>
                          <button
                            type="button"
                            className="button button-secondary"
                            onClick={refreshPlanAfterExpansion}
                            disabled={isRefreshingPlanAfterExpansion}
                          >
                            {isRefreshingPlanAfterExpansion ? "Refreshing…" : "Refresh plan"}
                          </button>
                        </div>
                        {reviewGaps.length > 0 && (
                          <ul style={{ fontSize: "0.8rem", margin: "0.45rem 0 0 1rem" }}>
                            {reviewGaps.map((g) => (
                              <li key={g.id}>
                                <strong>{g.gap_type}</strong>
                                {g.section_title ? ` · ${g.section_title}` : ""} — severity{" "}
                                {typeof g.severity === "number" ? g.severity.toFixed(2) : g.severity}
                                {g.description ? `: ${g.description}` : ""}
                              </li>
                            ))}
                          </ul>
                        )}
                        {expansionQueries.length > 0 && (
                          <details style={{ fontSize: "0.78rem", marginTop: "0.35rem" }}>
                            <summary>Expansion queries ({expansionQueries.length})</summary>
                            <ul style={{ margin: "0.25rem 0 0 1rem" }}>
                              {expansionQueries.map((q) => (
                                <li key={q.id}>
                                  #{q.id}: {q.query_text} ({q.status})
                                </li>
                              ))}
                            </ul>
                          </details>
                        )}
                        {expansionCandidates.length > 0 && (
                          <div style={{ marginTop: "0.45rem" }}>
                            <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>
                              Candidates (select to approve)
                            </div>
                            <ul
                              style={{
                                listStyle: "none",
                                padding: 0,
                                margin: "0.35rem 0 0",
                                maxHeight: "200px",
                                overflow: "auto",
                              }}
                            >
                              {expansionCandidates.map((c) => (
                                <li
                                  key={c.id}
                                  style={{
                                    display: "flex",
                                    gap: "0.4rem",
                                    alignItems: "flex-start",
                                    padding: "0.3rem 0",
                                    borderBottom: "1px solid #eef2f2",
                                    fontSize: "0.78rem",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    disabled={c.status !== "suggested"}
                                    checked={selectedExpansionCandidateIds.includes(c.id)}
                                    onChange={(e) => toggleExpansionCandidate(c.id, e.target.checked)}
                                  />
                                  <span>
                                    <strong>{c.title}</strong> ({c.year || "—"}) · score{" "}
                                    {typeof c.relevance_score === "number"
                                      ? c.relevance_score.toFixed(2)
                                      : c.relevance_score}{" "}
                                    · {c.status}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                    {editableReviewPlan?.sections?.map((section, index) => (
                      <div key={index} style={{ marginTop: "0.65rem", paddingTop: "0.5rem", borderTop: "1px solid #e8eeee" }}>
                        <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>Section {index + 1}</div>
                        <input
                          className="field"
                          style={{ width: "100%", marginTop: "0.25rem" }}
                          value={section.title || ""}
                          onChange={(e) => updatePlanSection(index, { title: e.target.value })}
                          placeholder="Title"
                        />
                        <textarea
                          className="field"
                          style={{ width: "100%", marginTop: "0.25rem", minHeight: "48px" }}
                          value={section.purpose || ""}
                          onChange={(e) => updatePlanSection(index, { purpose: e.target.value })}
                          placeholder="Purpose"
                        />
                        <textarea
                          className="field"
                          style={{ width: "100%", marginTop: "0.25rem", minHeight: "56px" }}
                          value={(section.questions || []).join("\n")}
                          onChange={(e) =>
                            updatePlanSection(index, {
                              questions: e.target.value.split("\n").map((x) => x.trim()).filter(Boolean),
                            })
                          }
                          placeholder="One question per line"
                        />
                        <input
                          className="field"
                          style={{ width: "100%", marginTop: "0.25rem" }}
                          value={(section.evidence_ids || []).join(", ")}
                          onChange={(e) =>
                            updatePlanSection(index, {
                              evidence_ids: e.target.value
                                .split(",")
                                .map((x) => parseInt(x.trim(), 10))
                                .filter((x) => !Number.isNaN(x)),
                            })
                          }
                          placeholder="Evidence IDs, e.g. 1, 2, 3"
                        />
                      </div>
                    ))}
                    {editableReviewPlan && (
                      <div style={{ marginTop: "0.5rem" }}>
                        <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>Must not claim (one per line)</div>
                        <textarea
                          className="field"
                          style={{ width: "100%", marginTop: "0.25rem", minHeight: "44px" }}
                          value={(editableReviewPlan.must_not_claim || []).join("\n")}
                          onChange={(e) =>
                            setEditableReviewPlan((prev) =>
                              prev
                                ? {
                                    ...prev,
                                    must_not_claim: e.target.value.split("\n").map((x) => x.trim()).filter(Boolean),
                                  }
                                : prev
                            )
                          }
                        />
                      </div>
                    )}
                    {preparedReviewPlan?.evidence?.length > 0 && (
                      <div style={{ marginTop: "0.65rem" }}>
                        <div style={{ fontSize: "0.82rem", fontWeight: 600 }}>Evidence cards</div>
                        {(preparedReviewPlan.evidence || []).map((ev) => (
                          <details key={ev.id} style={{ fontSize: "0.78rem", marginTop: "0.25rem" }}>
                            <summary>
                              #{ev.id}: {ev.title} ({ev.year || "—"})
                            </summary>
                            <pre style={{ maxHeight: "140px", overflow: "auto", fontSize: "0.72rem" }}>
                              {JSON.stringify(ev.evidence, null, 2)}
                            </pre>
                          </details>
                        ))}
                      </div>
                    )}
                  </div>
                  {selectedTopic && (
                    <div className="muted-line" style={{ marginTop: "0.75rem", fontSize: "0.86rem" }}>
                      <p className="panel-kicker" style={{ marginBottom: "0.35rem" }}>Review history</p>
                      {isLoadingReviewRuns ? (
                        <span>Loading runs…</span>
                      ) : reviewRuns.length === 0 ? (
                        <span>No review runs for this topic yet.</span>
                      ) : (
                        <ul style={{ listStyle: "none", padding: 0, margin: 0, maxHeight: "220px", overflow: "auto" }}>
                          {reviewRuns.map((r) => (
                            <li
                              key={r.id}
                              style={{
                                display: "flex",
                                flexWrap: "wrap",
                                alignItems: "center",
                                gap: "0.35rem",
                                padding: "0.35rem 0",
                                borderBottom: "1px solid #e8eeee",
                              }}
                            >
                              <span>
                                <strong>#{r.id}</strong> · {r.status}
                                {r.plan_status ? ` · plan ${r.plan_status}` : ""} ·{" "}
                                {r.created_at ? new Date(r.created_at).toLocaleString() : "—"}
                              </span>
                              <span>
                                papers {r.paper_count} · evidence {r.evidence_count} · sections {r.section_count ?? 0}
                              </span>
                              <span>
                                est.{" "}
                                {typeof r.cost?.estimated_cost_usd === "number"
                                  ? `$${Number(r.cost.estimated_cost_usd).toFixed(4)}`
                                  : "—"}
                              </span>
                              <button type="button" className="button button-secondary button-small" onClick={() => openReviewRun(r.id)} disabled={isLoadingReviewRunDetail}>
                                Open
                              </button>
                              <button type="button" className="button button-secondary button-small" onClick={() => deleteReviewRun(r.id)}>
                                Delete
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                  {reviewMeta?.evidenceFirst && reviewMeta.reviewRunId > 0 && (
                    <div className="muted-line" style={{ marginTop: "0.65rem", fontSize: "0.88rem", lineHeight: 1.5 }}>
                      <div><strong>Review run</strong> #{reviewMeta.reviewRunId}</div>
                      <div><strong>Papers</strong>: {reviewMeta.paperCount} · <strong>Evidence cards</strong>: {reviewMeta.evidenceCount}</div>
                      <div><strong>Sections</strong>: {reviewMeta.sectionCount ?? "—"}</div>
                      <div><strong>Avg paragraph support ratio</strong>:{" "}
                        {typeof reviewMeta.metrics?.average_supported_paragraph_ratio === "number"
                          ? reviewMeta.metrics.average_supported_paragraph_ratio.toFixed(3)
                          : "—"}
                      </div>
                      <div><strong>Unsupported issues (count)</strong>:{" "}
                        {typeof reviewMeta.metrics?.unsupported_issue_count === "number"
                          ? reviewMeta.metrics.unsupported_issue_count
                          : "—"}
                      </div>
                      <div><strong>Avg evidence confidence</strong>:{" "}
                        {typeof reviewMeta.metrics?.average_evidence_confidence === "number"
                          ? reviewMeta.metrics.average_evidence_confidence.toFixed(3)
                          : "—"}
                      </div>
                      <div><strong>Papers cited (est.)</strong>:{" "}
                        {typeof reviewMeta.metrics?.papers_cited_in_review_estimate === "number"
                          ? reviewMeta.metrics.papers_cited_in_review_estimate
                          : "—"}
                      </div>
                      <div><strong>Cached evidence reuse</strong>: {reviewMeta.cachedEvidenceCount ?? 0}</div>
                      {reviewRunDetail ? (
                        <>
                          <button type="button" className="button button-secondary" style={{ marginTop: "0.4rem" }} onClick={() => setReviewRunDetail(null)}>
                            Hide detail
                          </button>
                          {Array.isArray(reviewRunDetail.sections) && reviewRunDetail.sections.length > 0 && (
                            <div style={{ marginTop: "0.5rem", fontSize: "0.82rem" }}>
                              {reviewRunDetail.sections.map((s) => (
                                <div key={s.id} style={{ marginBottom: "0.45rem", paddingBottom: "0.35rem", borderBottom: "1px solid #e8eeee" }}>
                                  <strong>{s.title}</strong> · {s.status}
                                  {s.verification && typeof s.verification.supported_paragraph_ratio === "number" && (
                                    <span> · support ratio {Number(s.verification.supported_paragraph_ratio).toFixed(2)}</span>
                                  )}
                                  {Array.isArray(s.warnings) && s.warnings.length > 0 && (
                                    <div className="muted-line" style={{ marginTop: "0.2rem" }}>{s.warnings.join("; ")}</div>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}
                          {Array.isArray(reviewRunDetail.traces) && reviewRunDetail.traces.length > 0 && (
                            <div style={{ marginTop: "0.5rem", fontSize: "0.82rem" }}>
                              <strong>LLM traces</strong> ({reviewRunDetail.traces.length})
                              <ul style={{ margin: "0.25rem 0 0 0", paddingLeft: "1.1rem" }}>
                                {reviewRunDetail.traces.map((t) => (
                                  <li key={t.id}>
                                    {t.stage} · {t.model} · tokens {t.total_tokens ?? 0} · {t.latency_ms ?? 0} ms
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {typeof reviewRunDetail.cost?.estimated_cost_usd === "number" && (
                            <div style={{ marginTop: "0.35rem", fontSize: "0.82rem" }}>
                              <strong>Estimated cost (USD)</strong>: {Number(reviewRunDetail.cost.estimated_cost_usd).toFixed(6)}
                            </div>
                          )}
                          {reviewRunDetail.status === "completed" && (
                            <div
                              style={{
                                marginTop: "0.65rem",
                                paddingTop: "0.55rem",
                                borderTop: "1px solid #e8eeee",
                              }}
                            >
                              <p className="panel-kicker" style={{ marginBottom: "0.35rem" }}>
                                Review quality
                              </p>
                              <div className="button-row" style={{ flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  className="button button-secondary button-small"
                                  onClick={() => evaluateSelectedReviewRun(false)}
                                  disabled={isEvaluatingReview}
                                >
                                  {isEvaluatingReview ? "Evaluating…" : "Run free evaluation"}
                                </button>
                                <button
                                  type="button"
                                  className="button button-secondary button-small"
                                  onClick={() => evaluateSelectedReviewRun(true)}
                                  disabled={isEvaluatingReview}
                                >
                                  Run optional LLM judge
                                </button>
                                <button
                                  type="button"
                                  className="button button-secondary button-small"
                                  onClick={loadReviewEvaluation}
                                >
                                  Reload evaluation
                                </button>
                                <button
                                  type="button"
                                  className="button button-secondary button-small"
                                  onClick={() => evaluateSelectedReviewRun(false, true)}
                                  disabled={isEvaluatingReview}
                                >
                                  Re-run (force)
                                </button>
                              </div>
                              {selectedReviewEvaluation && (
                                <>
                                  <div style={{ fontSize: "0.82rem", marginTop: "0.4rem" }}>
                                    <strong>Overall score</strong>:{" "}
                                    {typeof selectedReviewEvaluation.summary?.overall_quality_score ===
                                    "number"
                                      ? selectedReviewEvaluation.summary.overall_quality_score.toFixed(3)
                                      : "—"}{" "}
                                    · <strong>Recommendation</strong>:{" "}
                                    {selectedReviewEvaluation.summary?.recommendation || "—"}
                                  </div>
                                  {(selectedReviewEvaluation.warnings || []).length > 0 && (
                                    <ul style={{ fontSize: "0.78rem", margin: "0.35rem 0 0 1rem" }}>
                                      {selectedReviewEvaluation.warnings.map((w, i) => (
                                        <li key={i}>{w}</li>
                                      ))}
                                    </ul>
                                  )}
                                  <details style={{ fontSize: "0.76rem", marginTop: "0.35rem" }}>
                                    <summary>Metrics detail</summary>
                                    <pre style={{ maxHeight: "160px", overflow: "auto", fontSize: "0.72rem" }}>
                                      {JSON.stringify(selectedReviewEvaluation.metrics, null, 2)}
                                    </pre>
                                  </details>
                                </>
                              )}
                              <div style={{ marginTop: "0.5rem", fontSize: "0.8rem" }}>
                                <strong>Human feedback</strong>
                              </div>
                              <label style={{ display: "block", fontSize: "0.78rem", marginTop: "0.3rem" }}>
                                Overall rating (1–5)
                                <input
                                  type="number"
                                  min="1"
                                  max="5"
                                  className="field"
                                  style={{ width: "4rem", marginLeft: "0.35rem" }}
                                  value={reviewFeedback.rating_overall}
                                  onChange={(e) =>
                                    setReviewFeedback({
                                      ...reviewFeedback,
                                      rating_overall: Number(e.target.value),
                                    })
                                  }
                                />
                              </label>
                              <label
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  gap: "0.35rem",
                                  fontSize: "0.78rem",
                                  marginTop: "0.25rem",
                                }}
                              >
                                <input
                                  type="checkbox"
                                  checked={reviewFeedback.accepted === true}
                                  onChange={(e) =>
                                    setReviewFeedback({
                                      ...reviewFeedback,
                                      accepted: e.target.checked ? true : null,
                                    })
                                  }
                                />
                                Accept review
                              </label>
                              <textarea
                                className="field"
                                style={{
                                  width: "100%",
                                  marginTop: "0.3rem",
                                  minHeight: "52px",
                                  fontSize: "0.78rem",
                                }}
                                value={reviewFeedback.feedback_text}
                                onChange={(e) =>
                                  setReviewFeedback({ ...reviewFeedback, feedback_text: e.target.value })
                                }
                                placeholder="What should be improved?"
                              />
                              <button
                                type="button"
                                className="button button-secondary button-small"
                                style={{ marginTop: "0.35rem" }}
                                onClick={submitReviewFeedback}
                              >
                                Submit feedback
                              </button>
                            </div>
                          )}
                          <pre
                            className="muted-line"
                            style={{
                              marginTop: "0.5rem",
                              maxHeight: "280px",
                              overflow: "auto",
                              fontSize: "0.78rem",
                              padding: "0.5rem",
                              background: "#f4f8f8",
                              borderRadius: "6px",
                              border: "1px solid #e0e8e8",
                            }}
                          >
                            {JSON.stringify(reviewRunDetail, null, 2)}
                          </pre>
                        </>
                      ) : (
                        <button type="button" className="button button-secondary" style={{ marginTop: "0.4rem" }} onClick={loadReviewRunEvidence} disabled={isLoadingReviewRunDetail}>
                          {isLoadingReviewRunDetail ? "Loading…" : "View run detail"}
                        </button>
                      )}
                    </div>
                  )}
                  {reviewMeta?.warnings?.length > 0 && (
                    <ul className="muted-line" style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}>
                      {reviewMeta.warnings.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  )}
                  {isEditingReview ? (
                    <div>
                      <textarea
                        className="field"
                        rows={20}
                        style={{ width: "100%", fontSize: "0.9rem", fontFamily: "inherit" }}
                        value={editedReview}
                        onChange={(e) => setEditedReview(e.target.value)}
                        placeholder="Write your literature review here..."
                      />
                      <div className="button-row" style={{ marginTop: "0.5rem" }}>
                        <button 
                          className="button button-primary" 
                          onClick={async () => {
                            setIsSavingReview(true);
                            try {
                              const result = await api(`/topics/${selectedTopicId}/review`, "PUT", token, { review: editedReview });
                              setReviewText(result.review);
                              setIsEditingReview(false);
                              setNoticeWithToast("Review saved and enhanced!");
                              refreshTopics();
                            } catch (e) {
                              setErrorWithToast(e.message);
                            } finally {
                              setIsSavingReview(false);
                            }
                          }}
                          disabled={isSavingReview}
                        >
                          {isSavingReview ? "Saving & Enhancing..." : "Save & Enhance"}
                        </button>
                        <button 
                          className="button button-secondary" 
                          onClick={() => setIsEditingReview(false)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="review-box">
                      {selectedTopic?.review || reviewText ? (
                        <div className="review-content" style={{ 
                          whiteSpace: "pre-wrap", 
                          fontSize: "14px", 
                          lineHeight: "1.8", 
                          color: "#183f3e", 
                          fontFamily: "IBM Plex Sans, sans-serif",
                          padding: "16px",
                          background: "#fafcfc",
                          borderRadius: "8px",
                          border: "1px solid #e0e8e8"
                        }}>
                        {(selectedTopic?.review || reviewText).split('\n').map((line, i) => {
                          if (line.startsWith('# ')) {
                            return <h1 key={i} style={{ fontSize: "22px", fontWeight: "700", color: "#183f3e", borderBottom: "2px solid #183f3e", paddingBottom: "8px", margin: "16px 0 12px 0" }}>{line.slice(2)}</h1>;
                          }
                          if (line.startsWith('## ')) {
                            return <h2 key={i} style={{ fontSize: "18px", fontWeight: "600", color: "#24494b", background: "rgba(24,63,62,0.08)", padding: "10px 12px", borderRadius: "6px", borderLeft: "4px solid #183f3e", margin: "14px 0 10px 0" }}>{line.slice(3)}</h2>;
                          }
                          if (line.startsWith('### ')) {
                            return <h3 key={i} style={{ fontSize: "16px", fontWeight: "600", color: "#2d5250", margin: "12px 0 8px 0" }}>{line.slice(4)}</h3>;
                          }
                          if (line.startsWith('- ') || line.startsWith('* ')) {
                            return <li key={i} style={{ marginLeft: "20px", marginBottom: "4px" }}>{line.slice(2)}</li>;
                          }
                          if (line.trim() === '') {
                            return <br key={i} />;
                          }
                          return <p key={i} style={{ margin: "8px 0" }}>{line}</p>;
                        })}
                      </div>
                      ) : (
                        <p>Generate a review from the current topic's saved papers, or click "Write Manual" to write your own.</p>
                      )}
                    </div>
                  )}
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
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                        <h3 style={{ margin: 0 }}>{item.title}</h3>
                        {item.url && (
                          <a 
                            href={item.url} 
                            target="_blank" 
                            rel="noopener noreferrer"
                            className="button button-secondary button-small"
                            style={{ textDecoration: "none", whiteSpace: "nowrap" }}
                          >
                            Open
                          </a>
                        )}
                      </div>
                      <div style={{ fontSize: "0.85rem", color: "#555", lineHeight: "1.5" }}>
                        {(item.abstract || item.relevance_summary || "No abstract available").length > 200 ? (
                          expandedPapers[item.id] ? (
                            <>
                              <span>{item.abstract || item.relevance_summary}</span>
                              <button 
                                onClick={() => togglePaperExpand(item.id)}
                                style={{ 
                                  background: "none", 
                                  border: "none", 
                                  color: "#183f3e", 
                                  cursor: "pointer", 
                                  padding: "0",
                                  marginLeft: "4px",
                                  fontSize: "0.85rem",
                                  fontWeight: 500
                                }}
                              >
                                read less
                              </button>
                            </>
                          ) : (
                            <>
                              <span>{(item.abstract || item.relevance_summary).slice(0, 200)}...</span>
                              <button 
                                onClick={() => togglePaperExpand(item.id)}
                                style={{ 
                                  background: "none", 
                                  border: "none", 
                                  color: "#183f3e", 
                                  cursor: "pointer", 
                                  padding: "0",
                                  marginLeft: "4px",
                                  fontSize: "0.85rem",
                                  fontWeight: 500
                                }}
                              >
                                read more
                              </button>
                            </>
                          )
                        ) : (
                          <span>{item.abstract || item.relevance_summary || "No abstract available"}</span>
                        )}
                      </div>
                      <textarea
                        className="field field-textarea"
                        rows={3}
                        placeholder="Add annotation"
                        value={annotationsDraft[item.id] || ""}
                        onChange={(e) => setAnnotationsDraft((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      />
                      <button className="button button-secondary button-small" onClick={() => saveAnnotation(item.id)}>Save annotation</button>
                      <button className="button button-danger button-small" onClick={() => deleteReadingItem(item.id)}>Delete</button>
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
                <p><strong>Đỗ Minh Hiếu</strong> - dohieunt1102@gmail.com</p>
                <p><strong>GitHub:</strong> <a href="https://github.com/HIEU-ntp" target="_blank" rel="noopener noreferrer">github.com/HIEU-ntp</a></p>
                <br />
                <p><strong>Đoàn Sĩ Linh</strong></p>
                <p><strong>GitHub:</strong> <a href="https://github.com/doansilinh" target="_blank" rel="noopener noreferrer">github.com/doansilinh</a></p>
                <br />
                <p><strong>Đức Anh</strong></p>
                <p><strong>GitHub:</strong> <a href="https://github.com/NDAismeee" target="_blank" rel="noopener noreferrer">github.com/NDAismeee</a></p>
              </div>
            </div>
          </section>
        )}

        {currentPage === "admin" && me?.is_admin && (
          <section className="page-grid">
            <div className="panel">
              <div className="panel-heading">
                <div>
                  <p className="panel-kicker">Administration</p>
                  <h2>User Management</h2>
                </div>
              </div>
              
              <div style={{ marginBottom: "1.5rem" }}>
                <h3 style={{ fontSize: "16px", marginBottom: "0.75rem", color: "#183f3e" }}>Service Status</h3>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: "1rem" }}>
                  <div style={{ padding: "1rem", background: "#f0fdf4", borderRadius: "8px", border: "1px solid #86efac" }}>
                    <div style={{ fontSize: "12px", color: "#166534", marginBottom: "4px" }}>API Status</div>
                    <div style={{ fontWeight: "600", color: "#166534" }}>Operational</div>
                  </div>
                  <div style={{ padding: "1rem", background: "#f0fdf4", borderRadius: "8px", border: "1px solid #86efac" }}>
                    <div style={{ fontSize: "12px", color: "#166534", marginBottom: "4px" }}>Database</div>
                    <div style={{ fontWeight: "600", color: "#166534" }}>Connected</div>
                  </div>
                  <div style={{ padding: "1rem", background: "#f0fdf4", borderRadius: "8px", border: "1px solid #86efac" }}>
                    <div style={{ fontSize: "12px", color: "#166534", marginBottom: "4px" }}>Total Users</div>
                    <div style={{ fontWeight: "600", color: "#166534" }}>{users.length}</div>
                  </div>
                  <div style={{ padding: "1rem", background: "#f0fdf4", borderRadius: "8px", border: "1px solid #86efac" }}>
                    <div style={{ fontSize: "12px", color: "#166534", marginBottom: "4px" }}>Total Searches</div>
                    <div style={{ fontWeight: "600", color: "#166534" }}>{users.reduce((sum, u) => sum + (u.search_count || 0), 0)}</div>
                  </div>
                </div>
              </div>

              <h3 style={{ fontSize: "16px", marginBottom: "0.75rem", color: "#183f3e" }}>Users ({users.length})</h3>
              <div style={{ overflowX: "auto" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "14px" }}>
                  <thead>
                    <tr style={{ borderBottom: "2px solid #e0e8e8", background: "#fafcfc" }}>
                      <th style={{ textAlign: "left", padding: "0.75rem" }}>Email</th>
                      <th style={{ textAlign: "left", padding: "0.75rem" }}>Name</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Role</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Topics</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Papers</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Searches</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Annotations</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Status</th>
                      <th style={{ textAlign: "center", padding: "0.75rem" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                        <td style={{ padding: "0.75rem" }}>{u.email}</td>
                        <td style={{ padding: "0.75rem" }}>{u.full_name}</td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>
                          {u.is_admin ? (
                            <span style={{ background: "#183f3e", color: "#fff", padding: "2px 8px", borderRadius: "10px", fontSize: "12px" }}>Admin</span>
                          ) : (
                            <span style={{ background: "#e0e0e0", color: "#666", padding: "2px 8px", borderRadius: "10px", fontSize: "12px" }}>User</span>
                          )}
                        </td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>{u.topic_count || 0}</td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>{u.reading_item_count || 0}</td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>{u.search_count || 0}</td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>{u.annotation_count || 0}</td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>
                          <span style={{ 
                            background: u.is_active ? "#dcfce7" : "#fee2e2", 
                            color: u.is_active ? "#166534" : "#991b1b", 
                            padding: "2px 8px", 
                            borderRadius: "10px", 
                            fontSize: "12px" 
                          }}>
                            {u.is_active ? "Active" : "Inactive"}
                          </span>
                        </td>
                        <td style={{ textAlign: "center", padding: "0.75rem" }}>
                          <div style={{ display: "flex", gap: "0.5rem", justifyContent: "center" }}>
                            {!u.is_admin && (
                              <button 
                                className="button button-small"
                                style={{ background: u.is_active ? "#fef3c7" : "#dcfce7", color: u.is_active ? "#92400e" : "#166534", padding: "4px 8px", fontSize: "11px" }}
                                onClick={() => toggleUserActive(u.id, !u.is_active)}
                              >
                                {u.is_active ? "Deactivate" : "Activate"}
                              </button>
                            )}
                            {u.id !== me.id && (
                              <button 
                                className="button button-small button-danger"
                                style={{ padding: "4px 8px", fontSize: "11px" }}
                                onClick={() => deleteUser(u.id)}
                              >
                                Delete
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {showScoreModal && selectedScoreItem && (
          <div 
            style={{
              position: "fixed",
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              backgroundColor: "rgba(0,0,0,0.5)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              zIndex: 1000
            }}
            onClick={() => setShowScoreModal(false)}
          >
            <div 
              style={{
                backgroundColor: "white",
                padding: "2rem",
                borderRadius: "8px",
                maxWidth: "500px",
                width: "90%",
                maxHeight: "80vh",
                overflowY: "auto"
              }}
              onClick={(e) => e.stopPropagation()}
            >
              <h2 style={{ marginTop: 0 }}>Score Breakdown</h2>
              <p><strong>Paper:</strong> {selectedScoreItem.title}</p>
              <p><strong>Final Score:</strong> {selectedScoreItem.relevance_score}/100</p>
              <p style={{ fontSize: "0.85rem", color: "#666" }}>
                Mode: <strong>{selectedScoreItem.score_breakdown?.mode || "simple_live"}</strong>
              </p>

              {["llm_text", "paper_aware", "hybrid"].includes(selectedScoreItem.score_breakdown?.mode) ? (
                <div style={{ marginTop: "1rem" }}>
                  {formatScoreFormula(selectedScoreItem.score_breakdown?.weights) && (
                    <div style={{ marginBottom: "1rem", padding: "0.75rem", backgroundColor: "#f5f5f5", borderRadius: "4px" }}>
                      <h4 style={{ marginTop: 0, marginBottom: "0.35rem" }}>Formula</h4>
                      <code style={{ fontSize: "0.85rem", wordBreak: "break-word" }}>
                        {formatScoreFormula(selectedScoreItem.score_breakdown?.weights)}
                      </code>
                    </div>
                  )}
                  <h4>Components (0–100 scale)</h4>
                  <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
                    <thead>
                      <tr style={{ borderBottom: "2px solid #ddd" }}>
                        <th style={{ textAlign: "left", padding: "0.5rem" }}>Field</th>
                        <th style={{ textAlign: "right", padding: "0.5rem" }}>Value</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(selectedScoreItem.score_breakdown || {})
                        .filter(
                          ([k, v]) =>
                            k !== "weights" &&
                            k !== "mode" &&
                            typeof v === "number" &&
                            Number(v) !== 0
                        )
                        .map(([k, v]) => (
                          <tr key={k} style={{ borderBottom: "1px solid #eee" }}>
                            <td style={{ padding: "0.5rem" }}>{k}</td>
                            <td style={{ textAlign: "right", padding: "0.5rem" }}>{Number(v).toFixed(2)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                  {selectedScoreItem.matched_query_variants?.length > 0 && (
                    <div style={{ marginTop: "1rem" }}>
                      <h4>Matched query variants</h4>
                      <ul style={{ fontSize: "0.8rem", paddingLeft: "1.2rem" }}>
                        {selectedScoreItem.matched_query_variants.slice(0, 8).map((m, i) => (
                          <li key={i}>
                            {(m.query || "").slice(0, 80)}… ({m.type}) score {Number(m.score || 0).toFixed(2)}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : (
                <>
                  <div style={{ marginTop: "1.5rem", padding: "1rem", backgroundColor: "#f5f5f5", borderRadius: "4px" }}>
                    <h4 style={{ marginTop: 0 }}>Calculation formula</h4>
                    <code style={{ display: "block", marginTop: "0.5rem", fontSize: "0.9rem", wordBreak: "break-word" }}>
                      {formatScoreFormula(selectedScoreItem.score_breakdown?.weights) ||
                        "40% × base + 15% × embedding + 10% × keyword + 35% × ai_keyword"}
                    </code>
                  </div>
                  <div style={{ marginTop: "1rem" }}>
                    <h4>Score components</h4>
                    <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
                      <thead>
                        <tr style={{ borderBottom: "2px solid #ddd" }}>
                          <th style={{ textAlign: "left", padding: "0.5rem" }}>Component</th>
                          <th style={{ textAlign: "right", padding: "0.5rem" }}>Score</th>
                          <th style={{ textAlign: "right", padding: "0.5rem" }}>Weight</th>
                          <th style={{ textAlign: "right", padding: "0.5rem" }}>Contribution</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(() => {
                          const bd = selectedScoreItem.score_breakdown || {};
                          const w =
                            bd.weights && Object.keys(bd.weights).length > 0
                              ? bd.weights
                              : { base: 0.4, embedding: 0.15, keyword: 0.1, ai_keyword: 0.35 };
                          return Object.entries(w)
                            .filter(([key]) => {
                              const field = WEIGHT_TO_SCORE_FIELD[key];
                              const val = field ? Number(bd[field] ?? 0) : 0;
                              return val !== 0;
                            })
                            .map(([key, weight]) => {
                              const field = WEIGHT_TO_SCORE_FIELD[key];
                              const val = field ? Number(bd[field] ?? 0) : 0;
                              const pct = Number(weight) * 100;
                              const contrib = val * Number(weight);
                              return (
                                <tr key={key} style={{ borderBottom: "1px solid #eee" }}>
                                  <td style={{ padding: "0.5rem" }}>{key}</td>
                                  <td style={{ textAlign: "right", padding: "0.5rem" }}>{val.toFixed(2)}</td>
                                  <td style={{ textAlign: "right", padding: "0.5rem" }}>{pct.toFixed(0)}%</td>
                                  <td style={{ textAlign: "right", padding: "0.5rem" }}>{contrib.toFixed(2)}</td>
                                </tr>
                              );
                            });
                        })()}
                        <tr style={{ fontWeight: "bold", borderTop: "2px solid #ddd" }}>
                          <td style={{ padding: "0.5rem" }}>Total</td>
                          <td style={{ textAlign: "right", padding: "0.5rem" }}>-</td>
                          <td style={{ textAlign: "right", padding: "0.5rem" }}>100%</td>
                          <td style={{ textAlign: "right", padding: "0.5rem" }}>{selectedScoreItem.relevance_score}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              
              <button 
                className="button button-primary" 
                style={{ marginTop: "1.5rem", width: "100%" }}
                onClick={() => setShowScoreModal(false)}
              >
                Close
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
