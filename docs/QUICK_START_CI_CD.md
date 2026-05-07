# Quick Start - CI/CD Setup

## 🎯 Chọn một cách deploy:

### **Option 1: Cloud Build (Google Cloud Native)** ✅ Recommended
- Tích hợp trực tiếp với Google Cloud
- Không cần Secret setup phức tạp
- Tự động trigger khi code push

### **Option 2: GitHub Actions** 
- Nếu bạn dùng GitHub
- Cần setup Workload Identity Federation
- Flexible hơn nhưng phức tạp hơn

---

## ⚡ Setup Cloud Build (5 phút)

### Bước 1: Chạy setup script
```bash
cd /Users/dominhhieu/VinUni/Group121/A20-App-121
bash scripts/setup_ci_cd.sh
```

### Bước 2: Tạo Cloud Build Trigger
1. Vào: https://console.cloud.google.com/cloud-build/triggers?project=project-121-495009
2. Click **CREATE TRIGGER**
3. Cấu hình:
   - Name: `research-rag-deploy`
   - Repository: Chọn repo của bạn
   - Branch: `main`
   - Build config file: `cloudbuild.yaml`
4. Click **CREATE**

### Bước 3: Hoàn tất!
Giờ chỉ cần `git push origin main` → tự động deploy 🎉

---

## 📊 CI/CD Automation Flow

```
push code → trigger build → deploy backend → deploy frontend
```

**Mất thời gian:** 5-10 phút (tùy Docker build)

---

## 🔍 Xem deployment logs

```bash
# Cloud Build logs
gcloud builds list

# Backend logs
gcloud run logs read research-rag --region asia-southeast1

# Firebase Hosting
https://console.firebase.google.com/project/project-121-495009/hosting
```

---

## 📁 Files tạo ra:

- ✅ `cloudbuild.yaml` - Updated (backend + frontend)
- ✅ `.github/workflows/deploy.yml` - GitHub Actions alternative
- ✅ `scripts/setup_ci_cd.sh` - Automation script
- ✅ `docs/CI_CD_SETUP.md` - Full documentation

---

## ⚠️ Troubleshooting

### Build fails?
```bash
gcloud builds log <BUILD_ID> --stream
```

### Permission denied?
```bash
bash scripts/setup_ci_cd.sh  # Run again
```

### Firebase deploy fails?
```bash
gcloud projects add-iam-policy-binding project-121-495009 \
  --member=serviceAccount:$(gcloud projects describe project-121-495009 --format='value(projectNumber)')@cloudbuild.gserviceaccount.com \
  --role=roles/firebase.admin
```

---

## ✨ Tiếp theo

1. ✅ Push code → automatic deploy
2. 🔄 Monitor: https://console.cloud.google.com/cloud-build
3. 📊 Production: Check https://console.firebase.google.com

**Đó là tất cả! Enjoy automatic deployment! 🚀**
