"""Session-bound CSRF tokens for HTML forms and cookie-authenticated API writes."""

import secrets
from typing import Annotated

from fastapi import Header, HTTPException, Request, status

_SESSION_KEY = "csrf_token"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def rotate_csrf_token(request: Request) -> str:
    token = secrets.token_urlsafe(32)
    request.session[_SESSION_KEY] = token
    return token


def get_csrf_token(request: Request) -> str:
    return request.session.get(_SESSION_KEY) or rotate_csrf_token(request)


async def verify_csrf(
    request: Request,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> None:
    if request.method in _SAFE_METHODS:
        return

    expected = request.session.get(_SESSION_KEY)
    provided = x_csrf_token
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if provided is None and content_type in {
        "application/x-www-form-urlencoded",
        "multipart/form-data",
    }:
        value = (await request.form()).get("csrf_token")
        provided = value if isinstance(value, str) else None

    if (
        not expected
        or not provided
        or not secrets.compare_digest(expected.encode(), provided.encode())
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token. Refresh the page and try again.",
        )
