from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .auth import decode_access_token
from .clients.firebase_client import verify_firebase_token
from .db import get_db
from .models import User

security = HTTPBearer(auto_error=False)


def _sync_firebase_user(db: Session, firebase_user: dict) -> User:
    email = firebase_user.get("email")
    print(f"_sync_firebase_user: email={email}")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase account missing email",
        )

    user = db.query(User).filter(User.email == email).first()
    if not user:
        print(f"Creating new user for email: {email}")
        is_first_user = db.query(User).count() == 0
        user = User(
            email=email,
            full_name=firebase_user.get("name") or firebase_user.get("display_name") or email.split("@")[0],
            password_hash="firebase-auth",
            is_admin=is_first_user,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    else:
        print(f"Found existing user: id={user.id}, email={user.email}")

    updated = False
    display_name = firebase_user.get("name") or firebase_user.get("display_name") or ""
    if display_name and display_name != user.full_name:
        user.full_name = display_name
        updated = True

    if updated:
        db.commit()
        db.refresh(user)

    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing auth token",
        )

    token = credentials.credentials

    try:
        user_id = decode_access_token(token)
        user = db.query(User).filter(User.id == user_id).first()
        if user:
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User is deactivated",
                )
            return user
    except Exception:
        pass

    try:
        firebase_user = verify_firebase_token(token)
        user = _sync_firebase_user(db, firebase_user)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        ) from exc

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is deactivated",
        )
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user
