"""
Firebase Admin Integration for FastAPI

This module provides functions to verify Firebase ID tokens and manage
Firebase authentication in the backend.

Installation:
    pip install firebase-admin

Usage:
    from src.research_rag.clients.firebase_client import verify_token
    
    @app.post("/protected-endpoint")
    async def protected_endpoint(request: Request):
        token = request.headers.get("Authorization", "").replace("Bearer ", "")
        user_id = await verify_token(token)
        # user_id is now the Firebase UID
"""

import json
import os
import base64
import firebase_admin
from firebase_admin import auth, credentials
from fastapi import HTTPException, status


def init_firebase():
    """
    Initialize Firebase Admin SDK.
    
    Requires either:
    - FIREBASE_SA_KEY_JSON environment variable containing service account JSON
    - FIREBASE_SA_KEY_JSON_B64 environment variable containing base64-encoded service account JSON
    - GOOGLE_APPLICATION_CREDENTIALS environment variable pointing to file
    - Or Application Default Credentials (for local development)
    """
    if not firebase_admin._apps:
        cred = None
        print("Initializing Firebase Admin SDK", flush=True)
        
        # Try FIREBASE_SA_KEY_JSON first (from Cloud Run secret)
        firebase_sa_json = os.getenv('FIREBASE_SA_KEY_JSON')
        if firebase_sa_json:
            try:
                print("Using FIREBASE_SA_KEY_JSON for Firebase init", flush=True)
                sa_dict = json.loads(firebase_sa_json)
                cred = credentials.Certificate(sa_dict)
                firebase_admin.initialize_app(cred)
                print("Firebase initialized from FIREBASE_SA_KEY_JSON", flush=True)
                return
            except Exception as e:
                print(f"Failed to load Firebase from FIREBASE_SA_KEY_JSON: {e}", flush=True)
        
        # Try FIREBASE_SA_KEY_JSON_B64 (base64-encoded)
        firebase_sa_b64 = os.getenv('FIREBASE_SA_KEY_JSON_B64')
        if firebase_sa_b64:
            try:
                print("Using FIREBASE_SA_KEY_JSON_B64 for Firebase init", flush=True)
                firebase_sa_json = base64.b64decode(firebase_sa_b64).decode('utf-8')
                sa_dict = json.loads(firebase_sa_json)
                cred = credentials.Certificate(sa_dict)
                firebase_admin.initialize_app(cred)
                print("Firebase initialized from FIREBASE_SA_KEY_JSON_B64", flush=True)
                return
            except Exception as e:
                print(f"Failed to load Firebase from FIREBASE_SA_KEY_JSON_B64: {e}", flush=True)
        
        # Try GOOGLE_APPLICATION_CREDENTIALS (standard path)
        if os.getenv('GOOGLE_APPLICATION_CREDENTIALS'):
            try:
                cred = credentials.ApplicationDefault()
                firebase_admin.initialize_app(cred)
                return
            except Exception as e:
                print(f"Failed to load Firebase from GOOGLE_APPLICATION_CREDENTIALS: {e}", flush=True)
        
        # Try default credentials (for local development)
        try:
            cred = credentials.ApplicationDefault()
            firebase_admin.initialize_app(cred)
            print("Firebase initialized from Application Default Credentials", flush=True)
            return
        except Exception as e:
            raise RuntimeError(f"Failed to initialize Firebase: {str(e)}")


def verify_firebase_token(token: str) -> dict:
    """
    Verify a Firebase ID token and return the user UID.
    
    Args:
        token: Firebase ID token from client
        
    Returns:
        User UID if valid
        
    Raises:
        HTTPException: If token is invalid or expired
    """
    try:
        init_firebase()
        decoded_token = auth.verify_id_token(token)
        return decoded_token
    except auth.ExpiredIdTokenError as e:
        print("Firebase token expired", flush=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token has expired: {str(e)}"
        )
    except auth.InvalidIdTokenError as e:
        print("Firebase token invalid", flush=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}"
        )
    except Exception as e:
        print(f"Firebase token verification failed: {type(e).__name__}: {e}", flush=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token verification failed: {str(e)}"
        )


def get_user_info(uid: str) -> dict:
    """
    Get user information from Firebase.
    
    Args:
        uid: Firebase user UID
        
    Returns:
        Dictionary with user info (email, email_verified, display_name, etc.)
    """
    try:
        init_firebase()
        user = auth.get_user(uid)
        return {
            "uid": user.uid,
            "email": user.email,
            "email_verified": user.email_verified,
            "display_name": user.display_name or "",
            "photo_url": user.photo_url or "",
            "disabled": user.disabled,
        }
    except auth.UserNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to get user info: {str(e)}"
        )


def extract_token_from_header(authorization_header: str) -> str:
    """
    Extract Bearer token from Authorization header.
    
    Args:
        authorization_header: Authorization header value
        
    Returns:
        Token string
        
    Raises:
        HTTPException: If header format is invalid
    """
    if not authorization_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authorization header"
        )
    
    parts = authorization_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header format"
        )
    
    return parts[1]
