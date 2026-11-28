from fastapi import APIRouter
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader

from app.config import get_settings
from app.utilities.csrf import get_csrf_token
from app.utilities.flash import get_flashed_messages

template_env = Environment(
    loader=FileSystemLoader(
        "app/templates",
    ),
)
template_env.globals["get_flashed_messages"] = get_flashed_messages
template_env.globals["csrf_token"] = get_csrf_token
templates = Jinja2Templates(env=template_env)
static_files = StaticFiles(directory="app/static")

router = APIRouter(
    tags=["Jinja Based Endpoints"],
    include_in_schema=get_settings().env.lower() in ["dev", "development"],
)
api_router = APIRouter(tags=["API Endpoints"], prefix="/api")

from . import (  # noqa: F401 -- importing these modules registers their routes
    admin_home,
    board,
    index,
    login,
    logout,
    register,
    server_config,
    user_home,
    users,
)

api_router.include_router(board.router)
