import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI, Request, status
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import JSONResponse, RedirectResponse

from app.config import get_settings
from app.routers import api_router, router, static_files, templates
from app.utilities.csrf import verify_csrf
from app.utilities.security import secure_cookies_required

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.seed import seed

    # First boot on Render often races the free Postgres instance.
    seed(reset=False)
    yield


async def recover_uninitialized_db(request: Request, call_next):
    """If a request hits a missing schema, create tables once and retry."""
    from app.database import recover_if_uninitialized

    try:
        return await call_next(request)
    except Exception as exc:
        if not recover_if_uninitialized(exc):
            raise
        logger.info("Retrying %s after database init", request.url.path)
        try:
            return await call_next(request)
        except Exception:
            # Schema exists now but the prior response may still need a refresh.
            if request.method.upper() == "GET":
                return RedirectResponse(url=str(request.url), status_code=303)
            raise


async def health():
    return {"ok": True, "status": "ok", "scenario": "job-board", "version": "0.2.0"}


async def authorization_error_handler(request: Request, exc: HTTPException):
    if request.url.path == "/api" or request.url.path.startswith("/api/"):
        return JSONResponse(
            content={"detail": exc.detail},
            status_code=exc.status_code,
            headers=exc.headers,
        )
    return templates.TemplateResponse(
        request=request,
        name="401.html" if exc.status_code == 401 else "403.html",
        context={"detail": exc.detail},
        status_code=exc.status_code,
        headers=exc.headers,
    )


def create_app() -> FastAPI:
    application = FastAPI(
        middleware=[
            Middleware(
                SessionMiddleware,
                secret_key=get_settings().secret_key,
                same_site="lax",
                https_only=secure_cookies_required(),
            )
        ],
        dependencies=[Depends(verify_csrf)],
        lifespan=lifespan,
    )
    application.include_router(router)
    application.include_router(api_router)
    application.mount("/static", static_files, name="static")
    application.middleware("http")(recover_uninitialized_db)
    application.get("/health")(health)
    for code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
        application.add_exception_handler(code, authorization_error_handler)
    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=get_settings().app_host,
        port=get_settings().app_port,
        reload=get_settings().env.lower() != "production",
    )
