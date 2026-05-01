# Quick Start Guide - Local Testing

## Prerequisites

- Python 3.9+
- OpenAI API key (in `.env` file)
- 15 minutes setup time

---

## 1️⃣ Start the Services

### Start API Server
```bash
cd /Users/dominhhieu/VinUni/Group121/A20-App-121
python -m uvicorn src.research_rag.api:app --host 0.0.0.0 --port 8080
```

**Expected Output**:
```
INFO:     Uvicorn running on http://0.0.0.0:8080
INFO:     Application startup complete.
```

### Start Qdrant (if not running)
```bash
# Via Docker
docker run -p 6333:6333 qdrant/qdrant

# OR use existing container if already running
docker ps | grep qdrant
```

---

## 2️⃣ Ingest Papers

```bash
python -m src.research_rag.jobs.ingestion --queries "machine learning" --limit 5
```

**Options**:
- `--queries`: Search queries (comma-separated)
- `--limit`: Papers per query
- `--precompute-summaries`: Generate summaries during ingestion (slower)

**Expected Output**:
```
INFO - Got 5 papers from Semantic Scholar
INFO - Got 5 papers from arXiv
INFO - Got 5 papers from library catalog
INFO - After deduplication: 15 unique papers
INFO - Upserted 15 papers to Qdrant, 0 failed
```

---

## 3️⃣ Test Search API

### Register User
```bash
curl -X POST http://localhost:8080/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@example.com",
    "full_name": "Test User",
    "password": "password123"
  }'
```

**Response**:
```json
{
  "access_token": "eyJhbGc...",
  "token_type": "bearer"
}
```

### Create Topic
```bash
TOKEN="your_token_here"

curl -X POST http://localhost:8080/topics \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Machine Learning",
    "description": "ML research papers"
  }'
```

### Search (First Query - Cold)
```bash
TOKEN="your_token_here"

time curl -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "topic_id": 1,
    "query": "neural networks",
    "top_k": 5
  }' | jq '.results | length'
```

**Expected**: ~500-800ms, 5 results

### Search (Same Query - Cached)
```bash
time curl -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "topic_id": 1,
    "query": "neural networks",
    "top_k": 5
  }' | jq '.results | length'
```

**Expected**: ~20-25ms (20x faster!)

---

## 4️⃣ View Results

### Get Full Search Response
```bash
curl -s -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"topic_id": 1, "query": "machine learning", "top_k": 3}' | jq '.results[0]'
```

**Output**:
```json
{
  "provider": "semantic_scholar",
  "provider_id": "7872f34e2a164c5cf3c34a7a7433dc3342b6c7ea",
  "title": "Machine Learning: Algorithms, Real-World Applications",
  "abstract": "...",
  "year": "2021",
  "authors": "Iqbal H. Sarker",
  "url": "https://www.semanticscholar.org/paper/7872...",
  "venue": "SN Computer Science",
  "relevance_score": 0.539
}
```

---

## 5️⃣ Check System Status

### API Health
```bash
curl http://localhost:8080/health
```

**Expected**: `{"status":"ok"}`

### Qdrant Status
```bash
curl http://localhost:6333/collections/papers | jq '.result.points_count'
```

**Expected**: `15` (number of papers)

### Database Check
```bash
sqlite3 research_rag.db "SELECT COUNT(*) FROM users;"
```

---

## 6️⃣ Performance Testing

### Automated Test Suite
```bash
cat > /tmp/perf_test.sh << 'EOF'
#!/bin/bash
TOKEN="your_token"

echo "=== Cold Search (first time) ==="
time curl -s -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"topic_id": 1, "query": "deep learning", "top_k": 5}' > /dev/null

echo -e "\n=== Warm Search (cached) ==="
time curl -s -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"topic_id": 1, "query": "deep learning", "top_k": 5}' > /dev/null

echo -e "\n=== Different Query ==="
time curl -s -X POST http://localhost:8080/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"topic_id": 1, "query": "reinforcement learning", "top_k": 5}' > /dev/null
EOF

chmod +x /tmp/perf_test.sh
/tmp/perf_test.sh
```

**Expected Output**:
```
=== Cold Search (first time) ===
real    0m0.508s

=== Warm Search (cached) ===
real    0m0.023s

=== Different Query ===
real    0m0.879s
```

---

## 7️⃣ Debugging

### View API Logs (with debug level)
```bash
python -m uvicorn src.research_rag.api:app --host 0.0.0.0 --port 8080 --log-level debug
```

### Check Qdrant Collection
```bash
curl -s http://localhost:6333/collections/papers | jq '.'
```

### View Database
```bash
sqlite3 research_rag.db ".schema"
```

### Test OpenAI Connection
```bash
python3 << 'PYEOF'
import os
import requests

api_key = os.environ.get('OPENAI_API_KEY')
response = requests.post(
    "https://api.openai.com/v1/embeddings",
    headers={"Authorization": f"Bearer {api_key}"},
    json={"model": "text-embedding-3-small", "input": "test"}
)
print(f"Status: {response.status_code}")
print(f"Embedding dimensions: {len(response.json()['data'][0]['embedding'])}")
PYEOF
```

---

## 8️⃣ Common Issues

### Issue: "ConnectionError: Failed to connect to Qdrant"
**Solution**: Start Qdrant container:
```bash
docker run -p 6333:6333 qdrant/qdrant
```

### Issue: "OPENAI_API_KEY not found"
**Solution**: Add to `.env`:
```bash
echo "OPENAI_API_KEY=sk-..." >> .env
```

### Issue: "Port 8080 already in use"
**Solution**: Kill existing process:
```bash
lsof -i :8080 | grep -v COMMAND | awk '{print $2}' | xargs kill -9
```

### Issue: "Database locked"
**Solution**: Delete and reinitialize:
```bash
rm research_rag.db
python -m uvicorn src.research_rag.api:app --port 8080
```

---

## 9️⃣ Key Files & Directories

| Path | Purpose |
|------|---------|
| `src/research_rag/api.py` | FastAPI endpoints |
| `src/research_rag/jobs/ingestion.py` | Offline ingestion job |
| `src/research_rag/services/retrieval.py` | Search function |
| `src/research_rag/clients/qdrant_client.py` | Vector DB client |
| `src/research_rag/services/cache.py` | Caching layer |
| `.env` | Environment variables |
| `research_rag.db` | SQLite database |

---

## 🔟 Performance Targets ✅

| Metric | Target | Actual |
|--------|--------|--------|
| **Cold Search** | < 1000ms | 500-880ms ✅ |
| **Warm Search** | < 50ms | 20-25ms ✅ |
| **Ingestion (15 papers)** | < 15s | ~8s ✅ |
| **Embedding Cache** | 100% hit | 100% ✅ |
| **Result Cache** | 15min TTL | 900s ✅ |

---

## Summary

```bash
# 1. Start API
python -m uvicorn src.research_rag.api:app --port 8080 &

# 2. Ingest papers
python -m src.research_rag.jobs.ingestion --queries "ml" --limit 5

# 3. Register & create topic
curl -X POST http://localhost:8080/auth/register ...
curl -X POST http://localhost:8080/topics ...

# 4. Test search
curl -X POST http://localhost:8080/search ...
```

**Status**: 🟢 Ready for production!
