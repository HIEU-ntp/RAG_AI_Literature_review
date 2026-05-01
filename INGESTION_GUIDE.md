# Ingestion Job Guide

## Overview

The ingestion job is an **offline** process that:
1. Fetches papers from multiple sources (Semantic Scholar, arXiv, Library Catalog)
2. Deduplicates papers
3. Generates embeddings using OpenAI
4. Upserts vectors to Qdrant
5. Optionally precomputes relevance summaries

**The ingestion job runs SEPARATELY from the API** to avoid blocking search requests.

## Running Locally

### Prerequisites

```bash
# 1. Start Qdrant (Docker required)
docker run -p 6333:6333 -d qdrant/qdrant:latest

# 2. Configure environment
cp .env.example .env
# Edit .env with your API keys

# 3. Install dependencies
pip install -r requirements.txt
```

### Basic Usage

```bash
# Ingest papers for a single query
python -m src.research_rag.jobs.ingestion --queries "machine learning"

# Ingest multiple queries
python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" "deep learning" "transformers"

# Customize batch size and limit
python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" \
  --limit 50 \
  --precompute-summaries \
  --summaries-for 5 \
  --topic-description "AI research papers"
```

### Command-line Options

```bash
python -m src.research_rag.jobs.ingestion --help

Options:
  --queries TEXT+              List of search queries [default: machine learning deep learning]
  --limit INTEGER              Papers per query [default: 20]
  --precompute-summaries       Compute summaries for top papers [flag]
  --summaries-for INTEGER      Number of papers to summarize [default: 3]
  --topic-description TEXT     Topic context for summary generation [default: ""]
```

## Example Workflows

### 1. Weekly Scheduled Ingestion (Local Cron)

```bash
# Add to crontab
0 2 * * 0 cd /path/to/app && python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" "deep learning" "nlp" \
  --limit 30 \
  --precompute-summaries \
  --summaries-for 5 \
  --topic-description "AI and Machine Learning Research"
```

### 2. Docker-based Ingestion

```bash
# Build image
docker build -t research-rag-ingestion .

# Run ingestion in container
docker run --rm \
  -e OPENAI_API_KEY=sk-... \
  -e QDRANT_URL=http://host.docker.internal:6333 \
  research-rag-ingestion \
  python -m src.research_rag.jobs.ingestion \
    --queries "transformers" \
    --limit 50 \
    --precompute-summaries
```

### 3. Cloud Deployment (Google Cloud Run)

#### Via Cloud Tasks

Create a Python script that invokes the ingestion:

```python
# tasks/schedule_ingestion.py
from google.cloud import tasks_v2
import json

def schedule_ingestion():
    client = tasks_v2.CloudTasksClient()
    project = 'your-project-id'
    queue = 'ingestion-queue'
    location = 'us-central1'
    
    parent = client.queue_path(project, location, queue)
    
    task = {
        'http_request': {
            'http_method': tasks_v2.HttpMethod.POST,
            'url': 'https://your-cloud-run-url/admin/ingest',
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps({
                'queries': ['machine learning', 'deep learning'],
                'limit': 50,
                'precompute_summaries': True,
            }).encode(),
        }
    }
    
    response = client.create_task(request={'parent': parent, 'task': task})
    print(f'Task created: {response.name}')

if __name__ == '__main__':
    schedule_ingestion()
```

#### Via Cloud Scheduler

```bash
# Create a scheduler job that triggers your ingestion endpoint
gcloud scheduler jobs create http research-rag-ingest \
  --schedule="0 2 * * 0" \
  --http-method=POST \
  --uri=https://your-research-rag-api.run.app/admin/ingest \
  --oidc-service-account-email=YOUR_SERVICE_ACCOUNT@PROJECT.iam.gserviceaccount.com \
  --location=us-central1
```

### 4. Database Initialization

Before first ingestion, initialize the database:

```bash
# SQLite (auto-initialized)
# Schema created automatically on first API startup

# PostgreSQL (requires migration)
python -m alembic upgrade head
```

## Monitoring

### Check Ingestion Status

```bash
# View logs while running
tail -f ingestion.log

# Check database for ingested papers
psql research_rag_db
SELECT COUNT(*) FROM papers;
SELECT * FROM papers LIMIT 10;
```

### Qdrant Health Check

```bash
# Verify Qdrant is accessible
curl http://localhost:6333/health

# Check collection status
curl http://localhost:6333/collections/papers

# Get collection stats
curl http://localhost:6333/collections/papers?with_payload=True | jq '.result.points_count'
```

## Performance Tips

### Reduce API Calls
- Batch multiple queries together
- Use `--limit 20` for initial runs, increase later
- Cache embeddings locally for re-runs

### Optimize Qdrant Writes
- Batch upserts in groups of 100 (code handles this)
- Use appropriate `vector_size` (1536 for text-embedding-3-small)

### Skip Summarization
- Don't use `--precompute-summaries` for large batches
- Summaries computed on-demand when papers saved to reading list

### Example: Large-scale Ingestion

```bash
# Ingest 100+ papers efficiently
python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" "deep learning" "nlp" "computer vision" \
  --limit 100 \
  --precompute-summaries  # Only for discovery, summaries computed on-save
```

## Troubleshooting

### "OPENAI_API_KEY is not configured"
```bash
# Check .env file
grep OPENAI_API_KEY .env

# Set manually
export OPENAI_API_KEY=sk-...
python -m src.research_rag.jobs.ingestion ...
```

### "Failed to connect to Qdrant"
```bash
# Verify Qdrant is running
docker ps | grep qdrant

# Check connection
curl http://localhost:6333/health

# Start Qdrant if missing
docker run -p 6333:6333 -d qdrant/qdrant:latest
```

### "Semantic Scholar API rate limited"
```bash
# Add API key to .env
SEMANTIC_SCHOLAR_API_KEY=your-key

# Or use --limit to reduce requests
python -m src.research_rag.jobs.ingestion --queries "test" --limit 5
```

### Slow ingestion
- Check OpenAI API rate limits
- Review Qdrant performance (logs)
- Reduce batch size or number of queries
- Run on more powerful machine

## Advanced

### Custom Query Lists

Create `queries.txt`:
```
machine learning
deep learning
transformer models
reinforcement learning
computer vision
natural language processing
```

Then ingest:
```bash
queries=$(cat queries.txt | tr '\n' ' ')
python -m src.research_rag.jobs.ingestion --queries $queries --limit 50
```

### Incremental Updates

Check for duplicates before upserting:
```python
# In ingestion.py (modify as needed)
existing = db.query(Paper).filter(
    Paper.provider == p["provider"],
    Paper.provider_id == p["provider_id"],
).first()
if not existing:
    # Only upsert if not already in database
    upsert_paper_vector(...)
```

### Custom Summarization

Edit the summarization prompt in [clients/openai_client.py](clients/openai_client.py):
```python
def summarize_relevance(topic_description, paper_title, paper_abstract):
    # Modify this function to customize summaries
    prompt = "Your custom prompt here..."
```

## Production Checklist

- [ ] Set up Qdrant (Qdrant Cloud or self-hosted)
- [ ] Configure PostgreSQL database
- [ ] Set all API keys in environment variables
- [ ] Test ingestion locally first
- [ ] Deploy API to Cloud Run
- [ ] Set up Cloud Scheduler for regular ingestion
- [ ] Monitor logs and errors
- [ ] Set up alerts for failed ingestion jobs
- [ ] Document custom query lists for your use case
- [ ] Regular backup of PostgreSQL database
