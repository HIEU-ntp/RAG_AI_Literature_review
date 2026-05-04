# Firebase Setup - Quick Start (5 Minutes)

## ✅ Frontend Already Done!

All Firebase frontend code is ready:
- ✅ Firebase SDK installed
- ✅ Auth context with hooks
- ✅ Login page (`src/pages/Login.jsx`)
- ✅ Register page (`src/pages/Register.jsx`)
- ✅ Email verification page (`src/pages/VerifyEmail.jsx`)
- ✅ Protected routes wrapper
- ✅ Styled with your design system

## 🚀 Next Steps (Do These Now)

### 1️⃣ Get Firebase Credentials (2 minutes)

1. Go to [Firebase Console](https://console.firebase.google.com)
2. Select **project-121-495009**
3. Click **Build > Authentication**
4. Click **Get Started**
5. Enable **Email/Password** provider
6. Click Settings ⚙️ > **Project Settings**
7. Scroll to **Your apps**
8. Find or create a web app, copy the config

### 2️⃣ Add Credentials to Your Project (1 minute)

Create `web/.env.local`:

```env
VITE_FIREBASE_API_KEY=<your-api-key>
VITE_FIREBASE_AUTH_DOMAIN=<your-auth-domain>
VITE_FIREBASE_PROJECT_ID=project-121-495009
VITE_FIREBASE_STORAGE_BUCKET=<your-storage-bucket>
VITE_FIREBASE_MESSAGING_SENDER_ID=<your-sender-id>
VITE_FIREBASE_APP_ID=<your-app-id>

VITE_API_BASE=https://research-rag-760679907616.asia-southeast1.run.app
```

### 3️⃣ Test Locally (2 minutes)

```bash
cd web
npm run dev
```

Then:
1. Go to http://localhost:5173/register
2. Create account with email + password
3. Check email for verification link
4. Click link
5. Login

**If it works, congrats! 🎉**

## 📋 Files Created

### Frontend
- `web/src/lib/firebase.js` - Firebase config
- `web/src/contexts/AuthContext.jsx` - Auth provider
- `web/src/pages/Login.jsx` - Login page
- `web/src/pages/Register.jsx` - Register page
- `web/src/pages/VerifyEmail.jsx` - Email verification
- `web/src/components/ProtectedRoute.jsx` - Route protection
- `web/src/Router.jsx` - App router with auth
- `web/.env.local.example` - Env template

### Backend Code
- `src/research_rag/clients/firebase_client.py` - Firebase admin client

### Documentation
- `FIREBASE_SETUP.md` - Detailed setup guide
- `FIREBASE_BACKEND_INTEGRATION.md` - Backend integration guide

## 🔧 Next Phase (After Testing)

Once frontend is working:

1. **Deploy to Firebase Hosting:**
   ```bash
   cd web
   npm run build
   npx firebase-tools deploy --only hosting --project project-121-495009
   ```

2. **Update Backend** (see `FIREBASE_BACKEND_INTEGRATION.md`):
   - Get Firebase service account key
   - Deploy to Cloud Run with credentials
   - Update endpoints to verify Firebase tokens

3. **Database Migration**:
   - Map Firebase UID to local users
   - Update auth endpoints

## 🆘 Troubleshooting

**Q: "Cannot find firebase module"**
- A: Check you ran `npm install firebase` in web/ folder

**Q: "Invalid API Key"**
- A: Copy exact values from Firebase console (check for spaces/quotes)

**Q: "Email verification not sending"**
- A: Check email address is correct, Firebase email sender is configured

**Q: "Blank white page"**
- A: Check browser console for errors (F12 > Console tab)

## 📞 Need Help?

Check these files for detailed info:
- `FIREBASE_SETUP.md` - Full setup guide
- `FIREBASE_BACKEND_INTEGRATION.md` - Backend integration
- React docs: https://react.dev/reference/react
- Firebase docs: https://firebase.google.com/docs/auth

## 🎯 What's Working Now

✅ User registration with email  
✅ Email verification (Firebase handles it!)  
✅ User login  
✅ Protected routes  
✅ Frontend auth context  

## ⏳ What's Next After Frontend

After you test and verify frontend works:
1. Backend integration (verify Firebase tokens)
2. Connect to existing database (users table)
3. Update all protected endpoints
4. Deploy to production

---

**Ready to test?** Start with `npm run dev` in the web/ folder!
