"""Isolated ASGI entry point for DoubleCheck link research."""

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials

from app import BODY_LIMIT, authorize, bearer
from link_check import (
    LineExtractor,
    LinkRequest,
    LinkResult,
    LinkService,
    ResearchCache,
)
from link_sources import LookupUnavailable, PublicResearchProvider, read_manifest

router = APIRouter()


async def require_app_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if not os.getenv("DOUBLECHECK_APP_TOKEN"):
        raise HTTPException(503, "Configure a dedicated DoubleCheck app token.")
    await authorize(request, credentials)


@lru_cache(maxsize=1)
def configured_service(manifest_path: str, cache_path: str) -> LinkService:
    return LinkService(
        PublicResearchProvider(read_manifest(Path(manifest_path))),
        LineExtractor(),
        ResearchCache(Path(cache_path)),
    )


def link_service(request: Request) -> LinkService:
    provided = getattr(request.app.state, "research_service", None)
    if isinstance(provided, LinkService):
        return provided
    manifest = os.getenv("DOUBLECHECK_SOURCE_MANIFEST")
    cache = os.getenv("DOUBLECHECK_RESEARCH_CACHE")
    if not manifest or not cache:
        raise HTTPException(503, "Link research provider is not configured.")
    try:
        return configured_service(manifest, cache)
    except (OSError, ValueError):
        raise HTTPException(503, "Link research configuration unavailable.") from None


@router.post(
    "/v2/check",
    response_model=LinkResult,
    dependencies=[Depends(require_app_token)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": LinkRequest.model_json_schema()},
            },
        }
    },
)
async def check_link(
    request: Request,
    response: Response,
    service: Annotated[LinkService, Depends(link_service)],
) -> LinkResult:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > BODY_LIMIT:
            raise HTTPException(413, "Request body too large.")
        body.extend(chunk)
    try:
        fields = LinkRequest.model_validate_json(body)
        result = await run_in_threadpool(service.check, fields)
    except ValueError:
        raise HTTPException(
            422,
            "Expected a public HTTPS listing URL and valid optional variant and device fields.",
        ) from None
    except LookupUnavailable:
        raise HTTPException(
            503, "Manufacturer source unavailable or changed."
        ) from None
    except sqlite3.Error:
        raise HTTPException(503, "Research cache unavailable.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


def create_link_app(service: LinkService | None = None) -> FastAPI:
    application = FastAPI(title="DoubleCheck Links")
    application.state.research_service = service
    application.include_router(router)
    return application


app = create_link_app()
