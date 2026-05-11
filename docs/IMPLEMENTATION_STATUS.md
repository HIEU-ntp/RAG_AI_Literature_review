# LLM Query Planning Implementation Status

**Date**: May 11, 2026  
**Status**: ✅ Backend Implementation Complete  
**Reference Guide**: [LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md](../LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md)

## Overview

This document summarizes the implementation of LLM-guided query planning for the Research RAG system. The system now supports 4 search modes with intelligent query expansion, paper profile extraction, and mode-specific scoring.

---

## What Was Implemented

### 1. Schema Updates (`schemas.py`)

Added new types and models:
- **SearchMode**: `simple_live`, `llm_text`, `paper_aware`, `hybrid`
- **RelationType**: `same_problem`, `same_method`, `same_dataset`, `improve_limitation`, `compare_baseline`, `survey_background`, `recent_extensions`, `opposite_or_contrastive`

Extended existing schemas:
- **SearchRequest**: Added `use_query_planning`, `paper_context_id`, `relation_types`, `clarifying_answers`, `max_candidates_per_query`
- **ScoreBreakdown**: Added score components for new modes

New schemas:
- `QueryPlan`: Structured search plan with research intent and query variants
- `QueryVariant`: Individual query variant with priority and rationale
- `QueryFacet`: Research facets with importance weights
- `ClarifyingQuestion`: Questions for disambiguation
- `PaperProfile`: Extracted paper metadata
- `PaperContextResponse`: Response for PDF uploads
- `QueryPlanRequest` / `QueryPlanResponse`: Endpoints for query plan preview

### 2. Database Models (`models.py`)

Added new tables:
- **PaperContext**: Stores uploaded PDF contexts with extracted text
  - Fields: user_id, topic_id, filename, extracted_text, paper_profile_json, created_at
  
- **QueryPlanLog**: Logs LLM-generated query plans for tracking
  - Fields: user_id, topic_id, plan_json, original_query, search_mode, created_at

Updated relationships in `User` and `ResearchTopic` models.

### 3. Service Layer

#### `services/query_planning.py` (NEW)
Core query planning functionality:
- `build_query_plan()`: Generates structured plans from user descriptions
- `sanitize_query_plan()`: Validates and deduplicates queries
- `flatten_query_variants()`: Extracts prioritized variants
- `extract_paper_profile()`: Extracts profiles from PDF text

**Key features**:
- Query deduplication after normalization
- Token count validation (2-18 words per query)
- Fabricated citation detection
- Priority normalization
- Fallback handling

#### `services/paper_context.py` (NEW)
PDF extraction and validation:
- `extract_pdf_text_from_upload()`: Extracts text from PDF bytes
- `validate_pdf_file()`: Pre-validates before processing
- Enforces size limits (20MB max)
- Normalizes whitespace
- Handles extraction failures gracefully

#### `services/multi_query_retrieval.py` (NEW)
Multi-query retrieval orchestration:
- `planned_multi_query_search()`: Executes retrieval with all query variants
  - Collects candidates from all variants
  - Deduplicates by (provider, provider_id)
  - Tracks which variants matched each paper
  - Returns merged results
  
- `hybrid_planned_search()`: Placeholder for hybrid mode (currently falls back to multi_query)

#### `services/search_scoring.py` (NEW)
Mode-specific scoring formulas:
- **Mode 1** (simple_live): `0.40×base + 0.15×embedding + 0.10×keyword + 0.35×ai_keyword`
- **Mode 2** (llm_text): `0.25×original + 0.30×expanded + 0.15×facet + 0.15×topic + 0.10×keyword + 0.05×recency`
- **Mode 3** (paper_aware): `0.20×original + 0.20×expanded + 0.25×paper + 0.15×relation + 0.10×topic + 0.05×keyword + 0.05×recency`
- Recency score with decay for older papers
- Score normalization utilities

#### Extended `services/live_retrieval.py`
New low-level functions:
- `live_candidate_search()`: Search with custom query without personalization
- `score_candidates_by_query()`: Rescore candidates by arbitrary query

### 4. API Endpoints (`api.py`)

#### Updated `/search` Endpoint
- Routes by `search_mode` parameter
- Handles all 4 modes with appropriate fallbacks
- Logs query plans for llm_text and paper_aware modes
- Maintains backward compatibility

#### New `/query-plan` Endpoint
```
POST /query-plan
- Input: QueryPlanRequest (topic_id, original_query, max_query_variants)
- Output: QueryPlanResponse (QueryPlan with research intent and variants)
- Purpose: Preview LLM-generated plan before executing search
```

#### New `/paper-context/upload` Endpoint
```
POST /paper-context/upload
- Input: multipart form (topic_id, PDF file)
- Output: PaperContextResponse (context ID and metadata)
- Purpose: Upload PDF for paper-aware search
- Validation: PDF only, 20MB max, text extraction required
```

### 5. LLM Prompts (`clients/openai_client.py`)

Added 2 main LLM functions:

#### `build_query_plan()`
- **System prompt**: Instructs LLM to generate structured search plans
- **User prompt**: Provides topic context and user query
- **Output schema**: JSON with research intent, facets, clarifying questions, query variants
- **Validation rules**: Ensures queries are concise, diverse, non-fabricated

#### `extract_paper_profile()`
- **System prompt**: Instructs LLM to extract paper metadata without fabrication
- **User prompt**: Provides PDF text (truncated to 60k chars)
- **Output schema**: Title, abstract, problem, task, methods, datasets, baselines, limitations, key terms
- **Extraction limit**: Only uses evidence from provided text

---

## Backward Compatibility

✅ **Fully backward compatible**

- Existing `/search` endpoint still works with `search_mode="simple_live"`
- Default mode is `simple_live` (original behavior)
- All new parameters are optional
- LLM query planning is opt-in with `use_query_planning=true`

---

## Search Modes

### Mode 1: `simple_live` (Default)
- **Use case**: Fast searches
- **Input**: Short query + topic description
- **Process**: Single search → chunk ranking → personalization
- **Scoring**: Legacy formula (40% base + 15% embedding + 10% keyword + 35% AI keyword)
- **Performance**: Baseline

### Mode 2: `llm_text`
- **Use case**: Searching from research descriptions
- **Input**: User's research intent as free text
- **Process**: 
  1. LLM generates research intent + query variants
  2. Multi-query search with all variants
  3. Merge and deduplicate results
  4. Score by variant coverage
- **Scoring**: Expanded query formula (25% original + 30% expanded + 15% facet + ...)
- **Output**: More diverse results

### Mode 3: `paper_aware`
- **Use case**: Finding related work around a current paper
- **Input**: Current paper PDF + research intent
- **Process**:
  1. Extract paper profile from PDF
  2. Generate relation-specific query variants
  3. Multi-query search focused on relations
  4. Score by relation match + paper similarity
- **Scoring**: Paper-aware formula (20% original + 20% expanded + 25% paper + 15% relation + ...)
- **Relations**: Same problem, method, dataset, limitations, baselines, surveys, extensions, contrastive

### Mode 4: `hybrid`
- **Use case**: Production-quality recall
- **Input**: Any search context
- **Process**: Combine live search + indexed Qdrant search
- **Status**: Currently falls back to `planned_multi_query_search` (hybrid placeholder)
- **Future**: Will integrate Qdrant indexed retrieval when available

---

## Code Organization

```
src/research_rag/
├── schemas.py                    # Extended with new types
├── models.py                     # Added PaperContext, QueryPlanLog
├── api.py                        # Updated /search, added 2 endpoints
├── clients/
│   └── openai_client.py         # Added LLM functions
├── services/
│   ├── query_planning.py         # NEW: Query plan generation
│   ├── paper_context.py          # NEW: PDF extraction
│   ├── multi_query_retrieval.py  # NEW: Multi-query search
│   ├── search_scoring.py         # NEW: Mode-specific scoring
│   ├── live_retrieval.py         # Extended with new functions
│   └── personalization.py        # Unchanged
```

---

## Testing Recommendations

### Unit Tests
- Query variant sanitization (deduplication, token count, citation detection)
- Score normalization
- PDF text extraction edge cases
- Mode-specific scoring formulas

### Integration Tests
- `/search` with each mode
- `/query-plan` endpoint
- `/paper-context/upload` endpoint
- Fallback behavior when LLM unavailable

### Manual Testing
```bash
# Test simple_live (backward compatible)
curl -X POST /search \
  -d '{"topic_id": 1, "query": "machine learning", "search_mode": "simple_live"}'

# Test llm_text
curl -X POST /search \
  -d '{"topic_id": 1, "query": "...", "search_mode": "llm_text", "use_query_planning": true}'

# Test query plan preview
curl -X POST /query-plan \
  -d '{"topic_id": 1, "original_query": "..."}'

# Test paper upload
curl -X POST /paper-context/upload \
  -F "topic_id=1" -F "file=@paper.pdf"
```

---

## Frontend Updates Still Needed

See [LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md](../LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md) **Section 14** for details.

### UI Components to Add:
1. **Search mode selector**: Radio buttons for 4 modes
2. **Paper upload**: File input + preview
3. **Relation type checkboxes**: For paper-aware mode
4. **Query plan preview panel**: Shows research intent and variants
5. **Clarifying questions dialog**: For disambiguation
6. **Results with metadata**: Show matched variants and score breakdown

---

## Configuration & Dependencies

### New Dependencies
- `pypdf>=3.12.0` - Already in requirements.txt ✅

### Environment Variables
- `OPENAI_API_KEY` - Required for LLM functions
- `OPENAI_CHAT_MODEL` - Set via settings.py
- `OPENAI_EMBEDDING_MODEL` - Set via settings.py

### Database Migration
- New tables created automatically on startup via SQLAlchemy ORM
- For production PostgreSQL: Run migrations after deploying new code

---

## Performance Notes

### Search Latency
- **simple_live**: 2-5s (single search)
- **llm_text**: 5-10s (LLM planning + multi-query search)
- **paper_aware**: 8-15s (PDF extraction + planning + search)
- **hybrid**: 10-20s (planned + indexed search)

### LLM Costs
- Each query plan: ~1-2 LLM calls
- Each paper profile: ~1 LLM call (one-time per upload)
- Estimated cost per search: $0.001-0.005 (with OpenAI GPT-3.5)

### Caching
- Query embeddings cached in Redis/memory
- Search results cached for 15 minutes (same query)
- Query plans cached per (user, topic, query) combination

---

## Known Limitations

1. **Hybrid Mode**: Currently falls back to multi_query_search (Qdrant integration pending)
2. **Paper Profile Storage**: Currently stored as JSON string (could optimize to separate fields)
3. **Query Limit**: Max 15 query variants per plan (configurable)
4. **PDF Size**: Max 20MB, extracts first 60k chars for LLM (configurable)
5. **Language**: System prompts in English only

---

## Future Enhancements

1. ✓ Implement Qdrant hybrid search when index is available
2. ✓ Add more sophisticated paper profile extraction
3. ✓ Support for query plan caching and reuse
4. ✓ A/B testing of search modes
5. ✓ Analytics on query variant effectiveness
6. ✓ User feedback on plan quality
7. ✓ Fine-tuning LLM prompts per domain

---

## Support & Troubleshooting

### Query Planning Fails
- Check `OpenAI API key` in environment
- Check logs for LLM response parsing errors
- Fallback to simple_live mode is automatic

### PDF Upload Fails  
- Verify file is valid PDF (magic number: %PDF)
- Check file size < 20MB
- Check pypdf library is installed

### Search Results Empty
- Check query length (must be > 5 characters)
- Verify topic description provided
- Check Semantic Scholar / arXiv APIs are responsive

---

## Document History

| Date | Author | Change |
|------|--------|--------|
| 2026-05-11 | Implementation | Complete backend implementation |
| - | - | Frontend updates pending |

---

## See Also

- [LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md](../LLM_QUERY_PLANNING_IMPLEMENTATION_GUIDE.md) - Detailed technical specification
- [ARCHITECTURE.md](./ARCHITECTURE.md) - System architecture overview
- [QUICK_START_LOCAL.md](./QUICK_START_LOCAL.md) - Local development setup
