# Firebase Backend Integration Guide

## Step 1: Get Firebase Service Account Credentials

1. Go to [Firebase Console](https://console.firebase.google.com)
2. Select project **project-121-495009**
3. Click Settings (gear icon) > **Project Settings**
4. Go to **Service Accounts** tab
5. Click **Generate New Private Key**
6. A JSON file will download - save this securely

## Step 2: Add Service Account to Cloud Run

For Cloud Run, use one of these approaches:

### Option A: Using Secret Manager (Recommended for Production)

```bash
# Create a secret with your service account JSON
gcloud secrets create firebase-service-account \
  --project=project-121-495009 \
  --data-file=/path/to/your/service-account-key.json

# Grant Cloud Run service access
gcloud projects add-iam-policy-binding project-121-495009 \
  --member=serviceAccount:760679907616-compute@developer.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor

# Update Cloud Run to mount the secret
gcloud run deploy research-rag \
  --update-secrets=FIREBASE_CREDENTIALS=firebase-service-account:latest \
  --region=asia-southeast1 \
  --project=project-121-495009
```

### Option B: Using GOOGLE_APPLICATION_CREDENTIALS (Simpler for Development)

Upload the JSON file as an environment variable or mount it to the container.

## Step 3: Install Firebase Admin SDK

```bash
# Add to requirements.txt
echo "firebase-admin>=6.0.0" >> requirements.txt

# Install
pip install firebase-admin
```

## Step 4: Update FastAPI Endpoints

Replace the current JWT-based auth endpoints with Firebase token verification.

### Before (Current JWT-based):

```python
@app.post("/auth/register")
async def register(body: RegisterRequest):
    # Current implementation creates JWT
    return {"access_token": jwt_token}
```

### After (Firebase-based):

```python
from src.research_rag.clients.firebase_client import verify_firebase_token, get_user_info

@app.post("/auth/me")
async def get_current_user(request: Request):
    """Get current user info"""
    try:
        token = request.headers.get("Authorization", "").replace("Bearer ", "")
        uid = await verify_firebase_token(token)
        user_info = await get_user_info(uid)
        return user_info
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/auth/check-email")
async def check_email(body: CheckEmailRequest):
    """Check if email is already registered"""
    try:
        firebase_admin.auth.get_user_by_email(body.email)
        return {"exists": True}
    except firebase_admin.auth.UserNotFoundError:
        return {"exists": False}
```

## Step 5: Update Protected Routes

Modify endpoints that require authentication:

```python
from fastapi import Header, HTTPException
from src.research_rag.clients.firebase_client import verify_firebase_token

async def get_current_user(authorization: str = Header(None)):
    """Extract and verify Firebase token from request"""
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing authorization")
    
    token = authorization.replace("Bearer ", "")
    return await verify_firebase_token(token)


@app.get("/topics")
async def get_topics(
    current_user: str = Depends(get_current_user)
):
    """Get topics for current user (now using Firebase UID)"""
    # Use current_user (which is now the Firebase UID)
    # Update database queries to use this UID
    ...
```

## Step 6: Database User Mapping

You'll need to handle the mapping between Firebase UID and your local user database:

### Option A: Store Firebase UID in existing User table

```sql
ALTER TABLE "user" ADD COLUMN firebase_uid VARCHAR(255) UNIQUE;
```

Then link records:

```python
# When user registers or first logs in
user = db.query(User).filter(User.firebase_uid == uid).first()
if not user:
    user = User(
        firebase_uid=uid,
        email=user_info["email"],
        full_name=user_info.get("display_name", "")
    )
    db.add(user)
    db.commit()
```

### Option B: Skip local database initially

Just use Firebase UID for all operations. Later migrate to local DB if needed.

## Step 7: Update Frontend to Send Firebase Tokens

The AuthContext already does this - it sends the Firebase ID token as `Bearer <token>` in the Authorization header.

## Testing the Integration

1. **Register**: POST `/auth/register`
   - Frontend creates Firebase account
   - Sends verification email
   
2. **Verify Email**: User clicks link in email

3. **Login**: Frontend calls Firebase `signIn()`
   - Gets ID token automatically
   - Sends in `Authorization: Bearer <token>`
   
4. **Access Protected Routes**: Backend verifies token
   - Extracts Firebase UID
   - Uses it to fetch user data

## Troubleshooting

- **"GOOGLE_APPLICATION_CREDENTIALS not found"**: Make sure service account JSON is mounted
- **"Invalid token"**: Check that frontend is sending correct token format
- **"Token expired"**: Frontend should refresh token automatically
- **"User not found"**: Check Firebase UID matches your database

## Full Example: Update requirements.txt

```
fastapi==0.104.1
uvicorn==0.24.0
pydantic==2.4.2
pydantic-settings==2.0.3
sqlalchemy==2.0.23
psycopg2-binary==2.9.9
python-jose[cryptography]==3.3.0
passlib[bcrypt]==1.7.4
qdrant-client==2.4.0
openai==1.3.1
requests==2.31.0
firebase-admin>=6.0.0  # NEW
```

## Migration Timeline

1. **Phase 1**: Add Firebase backend code (done)
2. **Phase 2**: Deploy Firebase service account to Cloud Run
3. **Phase 3**: Test with manual requests (using cURL)
4. **Phase 4**: Update a few endpoints and test with frontend
5. **Phase 5**: Migrate all endpoints
6. **Phase 6**: Deprecate old JWT auth
