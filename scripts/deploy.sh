#!/bin/bash
set -e

PROJECT_ID=${1:-$(gcloud config get-value project)}
REGION=${2:-asia-southeast1}

echo "=== Deploying Research RAG to GCP ==="
echo "Project: $PROJECT_ID"
echo "Region: $REGION"

# Enable required APIs
echo "Enabling required APIs..."
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudsql.googleapis.com \
  firebaserules.googleapis.com \
  firebase.googleapis.com \
  --project=$PROJECT_ID

# Create Artifact Registry repository
echo "Creating Artifact Registry repository..."
gcloud artifacts repositories create cloud-run-repo \
  --repository-format=docker \
  --location=$REGION \
  --project=$PROJECT_ID \
  2>/dev/null || true

# Create service account
echo "Creating service account..."
gcloud iam service-accounts create research-rag \
  --display-name="Research RAG Service Account" \
  --project=$PROJECT_ID 2>/dev/null || true

# Grant Cloud Run Invoker to the service account
gcloud run services add-iam-policy-member research-rag-api \
  --member=serviceAccount:research-rag@$PROJECT_ID.iam.gserviceaccount.com \
  --role=roles/run.invoker \
  --region=$REGION \
  --project=$PROJECT_ID 2>/dev/null || true

# Build and push container
echo "Building container..."
gcloud builds submit \
  --config=cloudbuild.yaml \
  --substitutions=_OPENAI_API_KEY="$OPENAI_API_KEY",_SEMANTIC_SCHOLAR_API_KEY="$SEMANTIC_SCHOLAR_API_KEY",_APP_SECRET="$APP_SECRET" \
  --project=$PROJECT_ID

# Deploy frontend
echo "Deploying frontend to Firebase Hosting..."
cd web
npm run build
npx firebase deploy --only hosting --project=$PROJECT_ID
cd ..

echo "=== Deployment Complete ==="
echo "API URL: $(gcloud run services describe research-rag-api --region=$REGION --project=$PROJECT_ID --format='value(status.url)')"