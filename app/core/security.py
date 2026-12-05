from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.models import Profile

bearer = HTTPBearer(auto_error=False)


@lru_cache
def jwks_client() -> PyJWKClient:
    return PyJWKClient(f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def current_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict[str, Any]:
    if not credentials:
        raise HTTPException(status_code=401, detail="Bearer token required")
    if not settings.supabase_url:
        raise HTTPException(status_code=503, detail="Authentication provider is not configured")
    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        issuer = f"{settings.supabase_url.rstrip('/')}/auth/v1"
        if algorithm == "HS256" and settings.supabase_jwt_secret:
            key = settings.supabase_jwt_secret
        elif algorithm in {"ES256", "RS256"}:
            key = jwks_client().get_signing_key_from_jwt(token).key
        else:
            raise HTTPException(status_code=401, detail="Unsupported token signing algorithm")
        claims = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience="authenticated",
            issuer=issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
        return claims
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc


def current_user_id(claims: dict[str, Any] = Depends(current_claims)) -> str:
    return claims["sub"]


def ensure_profile(
    claims: dict[str, Any] = Depends(current_claims), db: Session = Depends(get_db)
) -> Profile:
    user_id = claims["sub"]
    profile = db.get(Profile, user_id)
    if profile:
        return profile
    profile = Profile(id=user_id, email=claims.get("email"))
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile
