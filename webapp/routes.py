from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

WEBAPP_STATIC_ROOT = Path(__file__).resolve().parent / "static"
WEBAPP_INDEX_PATH = WEBAPP_STATIC_ROOT / "index.html"

router = APIRouter(include_in_schema=False)
logger = logging.getLogger(__name__)


def _webapp_index_response() -> FileResponse:
    response = FileResponse(path=WEBAPP_INDEX_PATH)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@router.get("/webapp")
@router.get("/webapp/")
@router.get("/webapp/profile")
@router.get("/webapp/profile/")
@router.get("/webapp/history")
@router.get("/webapp/history/")
async def webapp_index(request: Request) -> FileResponse:
    logger.info("WebApp shell served: path=%s", request.url.path)
    return _webapp_index_response()
