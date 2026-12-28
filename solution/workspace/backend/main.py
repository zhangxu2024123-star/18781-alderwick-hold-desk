"""FastAPI application for the Alderwick Tool Library — Hold Desk."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db, domain
from .domain import ApiError

log = logging.getLogger("alderwick")
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Alderwick Hold Desk API", version="1.0.0", docs_url=None, redoc_url=None,
              lifespan=lifespan)


# ------------------------------------------------------------------ error envelope


@app.exception_handler(ApiError)
async def api_error_handler(_request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request, exc: RequestValidationError):
    fields = []
    for item in exc.errors():
        loc = item.get("loc", ())
        # Drop the leading "body"/"query"/"path" loc marker; keep the field path.
        parts = [str(p) for p in loc[1:]] if len(loc) > 1 else [str(p) for p in loc]
        fields.append({"field": ".".join(parts) or "request", "message": str(item.get("msg", "Invalid value."))})
    return JSONResponse(status_code=422, content={
        "error": {"code": "VALIDATION_ERROR", "message": "The request is not valid.", "fields": fields}
    })


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request, exc: StarletteHTTPException):
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 400: "BAD_REQUEST"}
    return JSONResponse(status_code=exc.status_code, content={
        "error": {"code": codes.get(exc.status_code, "HTTP_ERROR"), "message": str(exc.detail)}
    })


@app.exception_handler(Exception)
async def unexpected_error_handler(_request, exc: Exception):
    log.exception("Unhandled error: %s", type(exc).__name__)
    return JSONResponse(status_code=500, content={
        "error": {"code": "INTERNAL_ERROR", "message": "Unexpected server error."}
    })


@app.middleware("http")
async def no_store_api(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ------------------------------------------------------------------ auth + schemas


def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization:
        raise ApiError(401, "UNAUTHENTICATED", "Sign in with a bearer token.")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError(401, "UNAUTHENTICATED", "Sign in with a bearer token.")
    user = domain.authenticate(token.strip())
    if user is None:
        raise ApiError(401, "UNAUTHENTICATED", "That access token is not recognised.")
    return user


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateHoldBody(StrictBody):
    tool_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(ge=1, le=3)
    note: str = Field(default="", max_length=2000)
    member_id: str | None = Field(default=None, max_length=32)


class VersionBody(StrictBody):
    expected_version: int = Field(ge=1)


class ReturnBody(VersionBody):
    condition: Literal["good", "damaged"]


# ------------------------------------------------------------------------- routes


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "alderwick-hold-desk", "time": db.utcnow()}


@app.get("/api/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": user}


@app.get("/api/members")
def members(user: dict = Depends(get_current_user)):
    return domain.list_members(user)


@app.get("/api/tools")
def tools(
    search: str | None = None,
    category: str | None = None,
    status: str | None = None,
    available: bool | None = None,
    sort: str = "name",
    order: str = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=8, ge=1, le=50),
    user: dict = Depends(get_current_user),
):
    return domain.list_tools(search=search, category=category, status=status, available=available,
                             sort=sort, order=order, page=page, page_size=page_size)


@app.get("/api/holds")
def holds(
    state: str | None = None,
    tool_id: str | None = None,
    member_id: str | None = None,
    sort: str = "created",
    order: str = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    user: dict = Depends(get_current_user),
):
    return domain.list_holds(user, state=state, tool_id=tool_id, member_id=member_id, sort=sort,
                             order=order, page=page, page_size=page_size)


@app.post("/api/holds", status_code=201)
def create_hold(body: CreateHoldBody, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                user: dict = Depends(get_current_user)):
    result, status, replayed = domain.create_hold(user, body.model_dump(), idempotency_key)
    headers = {"Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status, content=result, headers=headers)


@app.post("/api/holds/{hold_id}/approve")
def approve_hold(hold_id: str, body: VersionBody, user: dict = Depends(get_current_user)):
    return domain.approve_hold(user, hold_id, body.model_dump())


@app.post("/api/holds/{hold_id}/issue")
def issue_hold(hold_id: str, body: VersionBody, user: dict = Depends(get_current_user),
               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    result, status, replayed = domain.issue_hold(user, hold_id, body.model_dump(), idempotency_key)
    headers = {"Idempotent-Replayed": "true"} if replayed else None
    return JSONResponse(status_code=status, content=result, headers=headers)


@app.post("/api/holds/{hold_id}/return")
def return_hold(hold_id: str, body: ReturnBody, user: dict = Depends(get_current_user)):
    return domain.return_hold(user, hold_id, body.model_dump())


@app.post("/api/holds/{hold_id}/cancel")
def cancel_hold(hold_id: str, body: VersionBody, user: dict = Depends(get_current_user)):
    return domain.cancel_hold(user, hold_id, body.model_dump())


# ----------------------------------------------------------------------- static UI


def _asset(name: str, media_type: str) -> FileResponse:
    path = WEB_DIST / name
    if not path.is_file():
        raise ApiError(404, "NOT_FOUND", "The web bundle has not been built. Run npm run build in web/.")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@app.get("/", include_in_schema=False)
def index():
    return _asset("index.html", "text/html; charset=utf-8")


@app.get("/app.js", include_in_schema=False)
def app_js():
    return _asset("app.js", "text/javascript; charset=utf-8")


@app.get("/app.css", include_in_schema=False)
def app_css():
    return _asset("app.css", "text/css; charset=utf-8")
