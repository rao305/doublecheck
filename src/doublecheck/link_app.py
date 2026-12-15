"""Isolated ASGI entry point for DoubleCheck link research."""

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials

from .app import BODY_LIMIT, authorize, bearer
from .link_check import (
    LineExtractor,
    LinkRequest,
    LinkResult,
    LinkService,
    ResearchCache,
    ResearchProvider,
)
from .link_discovery import DiscoveryResearch
from .link_sources import LookupUnavailable, PublicResearchProvider, read_manifest
from .tavily_discovery import (
    DiscoveryFailure,
    TavilyDiscovery,
    TavilySearch,
    fetch_listing,
    read_policy,
)

router = APIRouter()


async def require_app_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if not os.getenv("DOUBLECHECK_APP_TOKEN"):
        raise HTTPException(503, "Configure a dedicated DoubleCheck app token.")
    await authorize(request, credentials)


@lru_cache(maxsize=1)
def configured_service(
    manifest_path: str | None, cache_path: str, policy_path: str | None
) -> LinkService:
    direct = (
        PublicResearchProvider(read_manifest(Path(manifest_path)))
        if manifest_path
        else None
    )
    provider: ResearchProvider
    if policy_path:
        token = os.getenv("TAVILY_API_KEY")
        if os.getenv("DOUBLECHECK_TAVILY_FREE_PLAN") != "1" or not token:
            raise ValueError("Tavily free access is not configured.")
        if token.startswith("sk-or-") or token in {
            os.getenv("DOUBLECHECK_APP_TOKEN"),
            os.getenv("DOUBLECHECK_API_KEY"),
        }:
            raise ValueError("Tavily requires a separate developer key.")
        policy = read_policy(Path(policy_path))
        discovery = TavilyDiscovery(
            policy,
            TavilySearch(token, policy.max_searches),
            listing_fetch=fetch_listing,
        )
        provider = DiscoveryResearch(discovery, policy.domains, direct)
    elif direct:
        provider = direct
    else:
        raise ValueError("No link provider is configured.")
    return LinkService(provider, LineExtractor(), ResearchCache(Path(cache_path)))


def link_service(request: Request) -> LinkService:
    provided = getattr(request.app.state, "research_service", None)
    if isinstance(provided, LinkService):
        return provided
    manifest = os.getenv("DOUBLECHECK_SOURCE_MANIFEST")
    cache = os.getenv("DOUBLECHECK_RESEARCH_CACHE")
    policy = os.getenv("DOUBLECHECK_TAVILY_POLICY")
    if not (manifest or policy) or not cache:
        raise HTTPException(503, "Link research provider is not configured.")
    try:
        return configured_service(manifest, cache, policy)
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
    except DiscoveryFailure as exc:
        raise HTTPException(503, exc.code) from None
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
