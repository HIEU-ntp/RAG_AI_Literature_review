# CI/CD Setup Guide - Full Automation

Hướng dẫn cấu hình CI/CD đầy đủ để tự động deploy khi push code.

## 📋 Prerequisites

Bạn cần:
- Google Cloud Account với project `project-121-495009`
- Cloud Build API enabled
- Firebase Hosting setup
- Repo trên GitHub/GitLab/Bitbucket

## 🚀 Step 1: Cấu hình Cloud Build Trigger

### 1.1 Vào Google Cloud Console
```
https://console.cloud.google.com/cloud-build/triggers
```

### 1.2 Tạo Trigger mới
- Click **CREATE TRIGGER**
- Cấu hình:
  - **Name**: `research-rag-deploy` (tên tuỳ ý)
  - **Repository**: Chọn repo của bạn
  - **Branch**: `main` (hoặc branch bạn deploy)
  - **Build config file location**: `cloudbuild.yaml`

### 1.3 Nhấn CREATE

## 🔧 Step 2: Cấu hình Firebase Auth cho Cloud Build

Cloud Build cần quyền để deploy Firebase Hosting:

```bash
# Lấy project ID
gcloud config get-value project

# Cấp quyền Firebase Hosting Deploy cho Cloud Build
gcloud projects add-iam-policy-binding project-121-495009 \
  --member=serviceAccount:$(gcloud projects describe project-121-495009 --format='value(projectNumber)')@cloudbuild.gserviceaccount.com \
  --role=roles/firebase.admin
```

## 📝 Step 3: Verify Configuration

**cloudbuild.yaml** đã được cấu hình với:
- ✅ Build backend Docker image
- ✅ Push to Artifact Registry
- ✅ Deploy backend to Cloud Run
- ✅ Build frontend (npm build)
- ✅ Deploy frontend to Firebase Hosting

## 🎯 Step 4: Cách sử dụng

### Sau khi thiết lập xong:

```bash
# Chỉ cần push code
git add .
git commit -m "Feature: add keyword deletion"
git push origin main
```

### Cloud Build sẽ tự động:
1. Build backend Docker image
2. Push to Artifact Registry
3. Deploy backend to Cloud Run
4. Build frontend (npm build)
5. Deploy frontend to Firebase Hosting

### Xem logs:
```
https://console.cloud.google.com/cloud-build/builds
```

## ⚙️ CI/CD Flow

```
┌─────────────┐
│  git push   │
└──────┬──────┘
       │
       ▼
┌─────────────────────────────┐
│  Cloud Build Trigger        │
│  (theo branch/main)         │
└──────┬──────────────────────┘
       │
       ▼
┌─────────────────────────────┐
│  1. Build Backend (Docker)  │
└──────┬──────────────────────┘
       │
       ▼
┌─────────────────────────────┐
│  2. Push to Registry        │
└──────┬──────────────────────┘
       │
       ▼
┌──────────────────────┬──────────────────┐
│ 3. Deploy Backend    │  4. Build Frond   │
│    Cloud Run         │     npm build     │
└──────────┬───────────┴──────┬───────────┘
           │                  │
           └──────┬───────────┘
                  │
                  ▼
         ┌────────────────────┐
         │ 5. Deploy Frontend │
         │   Firebase         │
         └────────────────────┘
```

## 🧪 Testing

### Test locally first:
```bash
# Terminal 1: Backend
python run_server.py

# Terminal 2: Frontend
cd web && npm run dev
```

### Xác minh mọi thứ hoạt động trước khi push

## 📊 Monitoring

### Xem deployment status:
```bash
# Backend logs
gcloud run logs read research-rag --region asia-southeast1

# Cloud Build logs
gcloud builds log <BUILD_ID>
```

### Dashboard:
- Cloud Build: https://console.cloud.google.com/cloud-build
- Cloud Run: https://console.cloud.google.com/run
- Firebase Hosting: https://console.firebase.google.com

## 🛑 Rollback

### Rollback backend:
```bash
gcloud run deploy research-rag \
  --region=asia-southeast1 \
  --image=asia-southeast1-docker.pkg.dev/project-121-495009/cloud-run-repo/research-rag:<OLD_SHA>
```

### Rollback frontend:
```bash
firebase hosting:channels:list
firebase hosting:channels:rollback <CHANNEL_ID>
```

## ❌ Troubleshooting

### Build fails - check logs:
```bash
gcloud builds log <BUILD_ID> --stream
```

### Firebase deploy fails - check auth:
```bash
firebase login
firebase projects:list
```

### Database migration needed:
- Thêm cột vào `.sql` migration file
- Cloud Build sẽ chạy tự động
- Hoặc deploy thủ công trước:
  ```bash
  python scripts/migrate_db.py
  ```

## 🔒 Security Best Practices

✅ **Environment Variables** - Dùng Cloud Secrets Manager
```bash
gcloud secrets create openai-api-key --data-file=-
```

✅ **Service Accounts** - Đã cấu hình với quyền tối thiểu

✅ **Branch Protection** - Thiết lập quy tắc trên repo:
- Yêu cầu code review trước merge
- Yêu cầu build passes trước merge

## 📌 Cheatsheet Commands

```bash
# Trigger manual build
gcloud builds submit --config=cloudbuild.yaml

# View active builds
gcloud builds list --ongoing

# Cancel a build
gcloud builds cancel <BUILD_ID>

# View history
gcloud builds list --limit=10

# Set default project
gcloud config set project project-121-495009
```

---

**Sau khi setup xong**: Chỉ cần `git push` → tất cả deploy tự động! 🎉
