# Firebase Setup Guide

## Step 1: Get Firebase Credentials

1. Go to [Firebase Console](https://console.firebase.google.com)
2. Select or create a project - you should see **project-121-495009**
3. In the left sidebar, click on **Build** > **Authentication**
4. Click the **Get Started** button (if you haven't already)
5. Enable **Email/Password** authentication provider
6. Click on **Settings** (gear icon) at the top
7. Go to **Project Settings**
8. Scroll down to "Your apps" section
9. You should see a web app listed. If not, click the **</>** icon to add a web app
10. Copy the Firebase config object:

```javascript
{
  apiKey: "...",
  authDomain: "...",
  projectId: "...",
  storageBucket: "...",
  messagingSenderId: "...",
  appId: "..."
}
```

## Step 2: Add Credentials to `.env.local`

Create or edit `web/.env.local`:

```env
VITE_FIREBASE_API_KEY=your_api_key_here
VITE_FIREBASE_AUTH_DOMAIN=your_auth_domain_here
VITE_FIREBASE_PROJECT_ID=your_project_id_here
VITE_FIREBASE_STORAGE_BUCKET=your_storage_bucket_here
VITE_FIREBASE_MESSAGING_SENDER_ID=your_messaging_sender_id_here
VITE_FIREBASE_APP_ID=your_app_id_here

VITE_API_BASE=https://research-rag-760679907616.asia-southeast1.run.app
```

## Step 3: Update Next.js App Structure

The Firebase setup includes:

- **`src/lib/firebase.js`** - Firebase initialization
- **`src/contexts/AuthContext.jsx`** - Auth provider and hooks
- **`src/pages/Login.jsx`** - Login page
- **`src/pages/Register.jsx`** - Register page
- **`src/pages/VerifyEmail.jsx`** - Email verification page
- **`src/components/ProtectedRoute.jsx`** - Protected route wrapper

## Step 4: Install React Router (if not already installed)

```bash
cd web
npm install react-router-dom
```

## Step 5: Update Your App

You'll need to restructure App.jsx or create a new router setup. Here's the recommended approach:

**Create `src/Router.jsx`:**

```jsx
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './contexts/AuthContext';
import ProtectedRoute from './components/ProtectedRoute';
import Login from './pages/Login';
import Register from './pages/Register';
import VerifyEmail from './pages/VerifyEmail';
import App from './App';

export default function Router() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          
          <Route 
            path="/dashboard" 
            element={
              <ProtectedRoute requireVerified={true}>
                <App />
              </ProtectedRoute>
            } 
          />
          
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
```

**Update `src/main.jsx`:**

```jsx
import React from "react";
import { createRoot } from "react-dom/client";
import Router from "./Router";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Router />
  </React.StrictMode>
);
```

## Step 6: Update Backend to Accept Firebase Tokens

Your FastAPI backend needs to verify Firebase ID tokens. You can either:

**Option A: Add Firebase Admin SDK** (recommended for production)
```python
from firebase_admin import auth
# Verify token and get user info
decoded_token = auth.verify_id_token(id_token)
```

**Option B: Keep using JWT but get token from Firebase**
Get the Firebase ID token in frontend and send it as Bearer token.

## Step 7: Test the Flow

1. Start your frontend: `npm run dev`
2. Go to http://localhost:5173/register
3. Create an account
4. Check your email and click the verification link
5. You should be redirected to the dashboard

## Troubleshooting

- **"Invalid API Key"**: Make sure all Firebase config values are correct
- **"Email already in use"**: Use a different email address
- **"Verification email not sent"**: Check email address format, may need to configure SMTP in Firebase
- **"Token not verified"**: Backend needs to have Firebase Admin SDK initialized

## Next Steps

1. Update backend to accept Firebase tokens (see Step 6, Option A)
2. Create route protection that checks `user.emailVerified`
3. Add logout button to dashboard
4. Add password reset functionality
