#!/bin/bash
# CI/CD Setup Script - Automate Cloud Build & Firebase Configuration

set -e

PROJECT_ID="project-121-495009"
REGION="asia-southeast1"
SERVICE_ACCOUNT_EMAIL="760679907616-compute@developer.gserviceaccount.com"
REPO_NAME="A20-App-121"

echo "🚀 Starting CI/CD Setup..."
echo "Project ID: $PROJECT_ID"
echo "Region: $REGION"
echo ""

# Check if gcloud is installed
if ! command -v gcloud &> /dev/null; then
    echo "❌ gcloud CLI not installed. Please install it first."
    echo "Visit: https://cloud.google.com/sdk/docs/install"
    exit 1
fi

# Set project
echo "📌 Setting default project..."
gcloud config set project $PROJECT_ID

# Enable required APIs
echo "🔌 Enabling required APIs..."
gcloud services enable \
    cloudbuild.googleapis.com \
    firebasehosting.googleapis.com \
    cloudrun.googleapis.com \
    artifactregistry.googleapis.com \
    compute.googleapis.com \
    firebase.googleapis.com

# Get project number
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
echo "✅ Project Number: $PROJECT_NUMBER"

# Grant Cloud Build service account Firebase Admin role
echo "🔐 Granting Cloud Build Service Account Firebase Admin role..."
gcloud projects add-iam-policy-binding $PROJECT_ID \
    --member=serviceAccount:$PROJECT_NUMBER@cloudbuild.gserviceaccount.com \
    --role=roles/firebase.admin \
    --condition=None \
    2>/dev/null || echo "⚠️  Role may already be assigned"

# Grant Cloud Build service account Artifact Registry Writer role
echo "🔐 Granting Cloud Build Service Account Artifact Registry Writer role..."
gcloud projects add-iam-policy-binding $PROJECT_ID \
    --member=serviceAccount:$PROJECT_NUMBER@cloudbuild.gserviceaccount.com \
    --role=roles/artifactregistry.writer \
    --condition=None \
    2>/dev/null || echo "⚠️  Role may already be assigned"

# Grant Cloud Build service account Cloud Run Admin role
echo "🔐 Granting Cloud Build Service Account Cloud Run Admin role..."
gcloud projects add-iam-policy-binding $PROJECT_ID \
    --member=serviceAccount:$PROJECT_NUMBER@cloudbuild.gserviceaccount.com \
    --role=roles/run.admin \
    --condition=None \
    2>/dev/null || echo "⚠️  Role may already be assigned"

echo ""
echo "✅ Permissions configured!"
echo ""

# Next steps
echo "📋 NEXT STEPS:"
echo ""
echo "1. Set up Cloud Build Trigger manually:"
echo "   https://console.cloud.google.com/cloud-build/triggers?project=$PROJECT_ID"
echo ""
echo "   - Click CREATE TRIGGER"
echo "   - Connect your repository (GitHub/GitLab/Bitbucket)"
echo "   - Configure:"
echo "      Name: research-rag-deploy"
echo "      Repository: Your repo"
echo "      Branch: main (or your default branch)"
echo "      Build config file: cloudbuild.yaml"
echo ""
echo "2. Configure Cloud Build Secrets:"
echo ""
gcloud secrets list --filter="name:openai-api-key" --format="value(name)" > /dev/null 2>&1 && echo "   ✅ OPENAI_API_KEY secret already exists" || echo "   📝 Create OPENAI_API_KEY secret in Cloud Console:"
echo "      https://console.cloud.google.com/security/secret-manager?project=$PROJECT_ID"
echo ""
echo "3. Enable GitHub/GitLab webhook (automatic after creating trigger)"
echo ""
echo "4. Test the setup:"
echo "   git push origin main"
echo ""
echo "✨ Setup complete! Check Cloud Build console:"
echo "   https://console.cloud.google.com/cloud-build/builds?project=$PROJECT_ID"
