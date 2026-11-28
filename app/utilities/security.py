import os
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from app.config import get_settings

password_hash = PasswordHash.recommended()


def encrypt_password(password: str):
    return password_hash.hash(password)


def verify_password(plaintext_password: str, encrypted_password):
    return password_hash.verify(password=plaintext_password, hash=encrypted_password)


def create_access_token(
    data: dict,
    expires_delta: timedelta | None = None,
):
    to_encode = data.copy()
    if expires_delta is None:
        expires_delta = timedelta(minutes=get_settings().jwt_access_token_expires)
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(
        to_encode,
        get_settings().secret_key,
        algorithm=get_settings().jwt_algorithm,
    )
    return encoded_jwt


def secure_cookies_required() -> bool:
    """Render terminates TLS at its proxy; cookie policy follows deployment config."""
    return (
        get_settings().env.lower() in {"prod", "production"}
        or os.environ.get("RENDER", "").lower() == "true"
    )


def access_token_cookie_kwargs() -> dict:
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": secure_cookies_required(),
        "path": "/",
    }
