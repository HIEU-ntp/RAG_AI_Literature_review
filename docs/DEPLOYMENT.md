# Production Deployment Guide

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Cloud Run (Stateless API)                     │
│  - Handles search requests (read-only)                           │
│  - Serves /health, /search, /reading-list endpoints             │
│  - Auto-scales based on traffic                                  │
│  - Port: 8080                                                     │
└─────────────────────────────────────────────────────────────────┘
           ↓ (via QDRANT_URL env var)
┌─────────────────────────────────────────────────────────────────┐
│              Qdrant Vector DB (External Service)                  │
│  - Managed Qdrant or self-hosted                                 │
│  - Stores paper embeddings and metadata                          │
│  - Read-only during search requests                              │
│  - URL from QDRANT_URL env var                                   │
└─────────────────────────────────────────────────────────────────┘
           ↓ (write once during ingestion)

┌─────────────────────────────────────────────────────────────────┐
│            Ingestion Job (Offline/Scheduled)                      │
│  - Runs on Cloud Tasks, Cloud Scheduler, or local cron           │
│  - Fetches papers from APIs                                      │
│  - Embeds and upserts to Qdrant                                  │
│  - Precomputes summaries if needed                               │
│  - Command: python -m src.research_rag.jobs.ingestion            │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│            Database (Cloud SQL or PostgreSQL)                     │
│  - Stores users, topics, search logs, reading lists              │
│  - URL from DATABASE_URL env var                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Deployment Steps

### 1. Prerequisites

- Google Cloud Project with Cloud Run enabled
- Qdrant service (Qdrant Cloud or self-hosted)
- PostgreSQL or Cloud SQL instance
- Service account with appropriate permissions
- Docker installed locally

### 2. Build & Push Docker Image

```bash
# Configure gcloud
gcloud auth configure-docker
gcloud config set project YOUR_PROJECT_ID

# Build image
docker build -t gcr.io/YOUR_PROJECT_ID/research-rag-api:latest .

# Push to Container Registry
docker push gcr.io/YOUR_PROJECT_ID/research-rag-api:latest
```

### 3. Deploy to Cloud Run

```bash
gcloud run deploy research-rag-api \
  --image gcr.io/YOUR_PROJECT_ID/research-rag-api:latest \
  --platform managed \
  --region us-central1 \
  --memory 2Gi \
  --cpu 2 \
  --timeout 300 \
  --allow-unauthenticated \
  --set-env-vars=\
DATABASE_URL=postgresql://user:pass@cloudsql-instance/db,\
QDRANT_URL=https://qdrant-instance.com,\
QDRANT_API_KEY=your-api-key,\
OPENAI_API_KEY=your-openai-key,\
SEMANTIC_SCHOLAR_API_KEY=your-ss-key,\
APP_SECRET=your-long-random-secret
```

### 4. Setup Database Migrations (if using Alembic)

```bash
# Locally or in Cloud Run's init container
python -m alembic upgrade head
```

### 5. Schedule Ingestion Job

#### Option A: Cloud Scheduler

```bash
gcloud scheduler jobs create http research-rag-ingestion \
  --schedule="0 */6 * * *" \
  --http-method POST \
  --uri https://research-rag-api.run.app/admin/ingest \
  --oidc-service-account-email YOUR_SERVICE_ACCOUNT@PROJECT_ID.iam.gserviceaccount.com
```

#### Option B: Cloud Tasks

Create a task that invokes the ingestion job at regular intervals.

#### Option C: Local Cron or GitOps

Run ingestion on your local machine or via CI/CD:

```bash
# Locally
python -m src.research_rag.jobs.ingestion \
  --queries "machine learning" "deep learning" "transformers" \
  --limit 50 \
  --precompute-summaries \
  --summaries-for 5 \
  --topic-description "AI research papers"
```

### 6. Connect Cloud SQL (Optional)

If using Cloud SQL instead of self-managed PostgreSQL:

```bash
gcloud run deploy research-rag-api \
  --add-cloudsql-instances=PROJECT_ID:REGION:INSTANCE_NAME \
  ...
```

Update DATABASE_URL to use Cloud SQL proxy:
```
postgresql://user:pass@/dbname?unix_socket_dir=/cloudsql/PROJECT:REGION:INSTANCE
```

### 7. Monitor & Logs

```bash
# View logs
gcloud run logs read research-rag-api --limit 100

# View metrics
gcloud monitoring dashboards create --config-from-file=dashboard.yaml

# Set up alerts
gcloud alpha monitoring policies create --notification-channels=CHANNEL_ID ...
```

## Environment Variables

| Variable | Example | Required | Description |
|----------|---------|----------|-------------|
| DATABASE_URL | `postgresql://user:pass@host/db` | Yes | PostgreSQL connection string |
| QDRANT_URL | `https://qdrant.example.com` | Yes | Qdrant service URL |
| QDRANT_API_KEY | `your-api-key` | Maybe | Qdrant API key if protected |
| OPENAI_API_KEY | `sk-...` | Yes | OpenAI API key for embeddings |
| SEMANTIC_SCHOLAR_API_KEY | `api-key` | No | Semantic Scholar API key |
| APP_SECRET | `long-random-string` | Yes | JWT signing secret (min 32 chars) |
| APP_NAME | `Research RAG` | No | Application name |
| JWT_EXP_MINUTES | `1440` | No | JWT expiration in minutes |

## Performance Tuning

### Caching
- Query embeddings cached for 1 hour
- Search results cached for 15 minutes per user
- Personalized results separated by user_id

### Qdrant Optimization
```python
# In settings.py or Cloud Run env vars
QDRANT_BATCH_SIZE = 100  # Batch upserts during ingestion
QDRANT_TIMEOUT = 30  # Request timeout
```

### Database Optimization
- Add indexes on `(provider, provider_id)` for Papers
- Add indexes on `(user_id, created_at)` for SearchLog
- Connection pooling via SQLAlchemy

## Scaling

### Horizontal Scaling
- Cloud Run automatically scales to handle traffic
- Adjust `--memory` and `--cpu` flags as needed

### Vertical Scaling
- Increase `--memory` to 4Gi or 8Gi for memory-intensive operations
- Increase `--cpu` to 4 for CPU-intensive work

### Rate Limiting
Add rate limiting middleware in `api.py`:
```python
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter

@app.post("/search")
@limiter.limit("10/minute")
def search_topic(...):
    ...
```

## Rollback

```bash
# Get previous revision
gcloud run revisions list --service=research-rag-api

# Deploy specific revision
gcloud run deploy research-rag-api \
  --image gcr.io/YOUR_PROJECT_ID/research-rag-api:v1-old
```

## Cost Optimization

1. **Qdrant**: Use Qdrant Cloud's free tier for development, managed service for production
2. **Cloud SQL**: Enable automatic backups, use reserved instances for production
3. **Cloud Run**: Pay per request; minimize cold starts with appropriate resource allocation
4. **OpenAI**: Cache query embeddings to reduce API calls; use cheaper embedding model

## Security

- Store secrets in Secret Manager
- Use least-privilege IAM roles
- Enable VPC Service Controls for sensitive data
- Run Cloud Run in a private VPC if needed
- Rotate API keys regularly
- Enable audit logging on all resources

## Troubleshooting

### Deployment fails
```bash
gcloud run deploy --help  # Check all options
gcloud builds log  # Check build logs
```

### API returns 500 errors
```bash
gcloud run logs read research-rag-api --limit 50
# Check DATABASE_URL, QDRANT_URL connectivity
```

### Slow search queries
- Check Qdrant query times: `GET /health` endpoint
- Monitor Cloud SQL CPU/memory
- Review cached vs uncached queries

### Out of memory errors
```bash
gcloud run deploy research-rag-api --memory 4Gi
```
