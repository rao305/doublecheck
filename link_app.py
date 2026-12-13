"""Isolated ASGI entry point for DoubleCheck link research."""

import os
import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials

from app import BODY_LIMIT, authorize, bearer
from link_check import LinkRequest, LinkResult, LinkService

app = FastAPI(title="DoubleCheck Links")


async def require_app_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    if not os.getenv("DOUBLECHECK_APP_TOKEN"):
        raise HTTPException(503, "Configure a dedicated DoubleCheck app token.")
    await authorize(request, credentials)


def link_service() -> LinkService:
    raise HTTPException(503, "Link research provider is not configured.")


@app.post(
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
    except sqlite3.Error:
        raise HTTPException(503, "Research cache unavailable.") from None
    response.headers["Cache-Control"] = "no-store"
    return result
