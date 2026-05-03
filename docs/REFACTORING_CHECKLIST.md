# Refactoring Verification Checklist

Use this checklist to verify all changes are in place and working correctly.

## File Structure

- [ ] `src/research_rag/jobs/__init__.py` exists
- [ ] `src/research_rag/jobs/ingestion.py` exists (240+ lines)
- [ ] `src/research_rag/services/cache.py` exists (165+ lines)
- [ ] `src/research_rag/services/retrieval.py` refactored (read-only, 78 lines)
- [ ] `src/research_rag/api.py` updated (search endpoint, save endpoint)
- [ ] `src/research_rag/schemas.py` updated (optional summaries)
- [ ] `Dockerfile` created
- [ ] `docker-compose.yml` created
- [ ] `.dockerignore` created
- [ ] `DEPLOYMENT.md` created
- [ ] `INGESTION_GUIDE.md` created
- [ ] `ARCHITECTURE.md` created
- [ ] `REFACTORING_SUMMARY.md` created

## Code Quality

### Imports
- [ ] `retrieval.py` imports cache functions
- [ ] `retrieval.py` imports logging
- [ ] `api.py` imports `summarize_relevance`
- [ ] `api.py` imports cache functions (if needed)

### Ingestion Job
- [ ] `ingestion.py` has `fetch_papers()` function
- [ ] `ingestion.py` has `embed_and_upsert()` function
- [ ] `ingestion.py` has `run_ingestion()` function
- [ ] `ingestion.py` has `main()` function
- [ ] `ingestion.py` has logging throughout
- [ ] `ingestion.py` is runnable: `python -m src.research_rag.jobs.ingestion`

### Cache Service
- [ ] `cache.py` has `InMemoryCache` class
- [ ] `cache.py` has `cache_query_embedding()` function
- [ ] `cache.py` has `get_cached_query_embedding()` function
- [ ] `cache.py` has `cache_search_results()` function
- [ ] `cache.py` has `get_cached_search_results()` function
- [ ] `cache.py` has TTL support (1 hour embeddings, 15 min results)

### Retrieval Service
- [ ] `retrieval.py` does NOT fetch papers (no `retrieve_candidates`)
- [ ] `retrieval.py` does NOT upsert to Qdrant
- [ ] `retrieval.py` does NOT call `summarize_relevance`
- [ ] `retrieval.py` calls `get_cached_query_embedding()`
- [ ] `retrieval.py` calls `search_similar()`
- [ ] `retrieval.py` calls `personalize_ranked_results()`
- [ ] `retrieval.py` calls `cache_search_results()`
- [ ] `rag_search()` accepts `user_id` parameter

### API Updates
- [ ] `/search` endpoint passes `user_id` to `rag_search()`
- [ ] `/search` endpoint does NOT compute summaries
- [ ] `/reading-list/save` endpoint computes summary if empty
- [ ] `/reading-list/save` endpoint calls `summarize_relevance()`
- [ ] `PaperResult` schema has optional `relevance_summary` (default: "")
- [ ] `PaperResult` schema has optional `citation_bibtex` (default: "")

### Docker
- [ ] `Dockerfile` is multi-stage
- [ ] `Dockerfile` uses non-root user
- [ ] `Dockerfile` has health check
- [ ] `Dockerfile` exposes port 8080
- [ ] `docker-compose.yml` defines `api`, `qdrant`, `postgres` services
- [ ] `docker-compose.yml` has health checks

## Local Testing

### Setup
```bash
# [ ] Copy environment
cp .env.example .env
# [ ] Edit .env with test keys

# [ ] Start services
docker-compose up -d

# [ ] Verify services are running
curl http://localhost:8080/health          # Should return 200
curl http://localhost:6333/health          # Should return 200
```

### Ingestion Job
```bash
# [ ] Run ingestion
python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" \
  --limit 5

# [ ] Verify in Qdrant
curl http://localhost:6333/collections/papers | jq '.result.points_count'

# [ ] Verify in database
sqlite3 research_rag.db "SELECT COUNT(*) FROM papers;"
```

### Search API
```bash
# [ ] Create user
curl -X POST http://localhost:8080/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "full_name": "Test User",
    "password": "password123"
  }'
# [ ] Copy access_token

# [ ] Create topic
curl -X POST http://localhost:8080/topics \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "AI Research",
    "description": "Exploring AI and ML papers"
  }'
# [ ] Copy topic_id

# [ ] Search (should be fast!)
time curl -X POST http://localhost:8080/search \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "topic_id": 1,
    "query": "machine learning",
    "top_k": 10
  }'
# [ ] Verify: latency < 1 second
# [ ] Verify: results have relevance_score
# [ ] Verify: results have empty relevance_summary ("")
```

### Cache Verification
```bash
# [ ] Run same search twice
curl ... (first search - should take ~500-700ms)
curl ... (second search - should take ~50-100ms due to cache)

# [ ] Verify in code:
# - cache_search_results() called after first search
# - get_cached_search_results() returns results on second search
```

### LLM Summarization
```bash
# [ ] Save to reading list
curl -X POST http://localhost:8080/reading-list/save \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "topic_id": 1,
    "provider": "semantic_scholar",
    "provider_id": "123456",
    "title": "Sample Paper",
    "abstract": "This is about AI",
    "year": "2024",
    "authors": "Author Name",
    "url": "http://example.com",
    "venue": "NeurIPS",
    "relevance_score": 0.95
  }'
# [ ] Verify: relevance_summary is computed
# [ ] Verify: takes ~2-3 seconds (LLM call)
# [ ] Get reading list
curl http://localhost:8080/reading-list \
  -H "Authorization: Bearer TOKEN"
# [ ] Verify: relevance_summary is populated
```

## Performance Verification

- [ ] First search: ~600-800ms
- [ ] Cached search: ~50-100ms
- [ ] Search cost: ~$0.001 (no LLM calls)
- [ ] Ingestion cost: ~$0.005 per 100 papers (embedding only)

## Documentation Verification

- [ ] ARCHITECTURE.md explains system design
- [ ] DEPLOYMENT.md has Cloud Run instructions
- [ ] INGESTION_GUIDE.md has local and cloud examples
- [ ] REFACTORING_SUMMARY.md lists all changes
- [ ] All docs have code examples
- [ ] All docs are clear and actionable

## Integration Tests

```bash
# [ ] Run full user flow
# 1. Register user
# 2. Create topic
# 3. Run ingestion
# 4. Search
# 5. Save to reading list
# 6. Verify summaries
# 7. Export to BibTeX
```

## Production Readiness

- [ ] No blocking API calls in search path
- [ ] Caching enabled and working
- [ ] Error handling for missing Qdrant
- [ ] Error handling for missing OpenAI key
- [ ] Logging at appropriate levels (INFO, WARNING, ERROR)
- [ ] Database migrations ready (if using alembic)
- [ ] Docker image builds successfully
- [ ] Docker image runs on port 8080
- [ ] Health check endpoint working
- [ ] All environment variables documented

## Deployment Verification

Once deployed to Cloud Run:

- [ ] API is accessible at `https://research-rag-api.run.app`
- [ ] Health check passes
- [ ] Search endpoint works with production database
- [ ] Ingestion job can be triggered manually
- [ ] Cloud Scheduler job created for weekly ingestion
- [ ] Logs visible in Cloud Logging
- [ ] Metrics visible in Cloud Monitoring
- [ ] Error alerts configured

## Rollback Plan Verification

- [ ] Previous Docker image still available in registry
- [ ] Can rollback via `gcloud run deploy` to previous image
- [ ] Database backups exist
- [ ] Qdrant collection backup strategy in place

## Sign-Off

- [ ] All items checked
- [ ] Local testing passed
- [ ] Staging deployment tested
- [ ] Production deployment ready
- [ ] Team briefed on changes
- [ ] Runbook updated
- [ ] Monitoring alerts set up

---

**Last Updated:** 2024
**Refactoring Version:** 2.0 (Production-Ready)
**Status:** Ready for deployment
