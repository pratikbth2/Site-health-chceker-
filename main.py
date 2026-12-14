"""Website Health Checker - FastAPI entry point."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
import pagespeed
from checker import InvalidURLError, check_url, normalize_url
from scoring import calculate_score

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init()
    yield


app = FastAPI(title="Website Health Checker", version="0.6.0", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CheckRequest(BaseModel):
    url: str = Field(..., max_length=2048, examples=["google.com"])
    check_links: bool = Field(False, description="Also check up to 10 links on the page for 404s (slower).")
    pagespeed: bool = Field(False, description="Also fetch a Google PageSpeed score (needs PAGESPEED_API_KEY, ~10-30 s).")


class SSLInfoModel(BaseModel):
    valid: bool
    expires: str | None
    days_until_expiry: int | None
    issuer: str | None
    error: str | None


class TagCheckModel(BaseModel):
    present: bool
    value: str | None


class HTMLInfoModel(BaseModel):
    title: TagCheckModel
    meta_description: TagCheckModel
    meta_viewport: TagCheckModel


class BrokenLinkModel(BaseModel):
    url: str
    status_code: int


class LinkReportModel(BaseModel):
    checked: int
    broken: list[BrokenLinkModel]
    failed: int


class PageSpeedModel(BaseModel):
    available: bool
    score: int | None
    strategy: str
    metrics: dict[str, str]
    error: str | None


class CheckResponse(BaseModel):
    url: str
    status: str
    status_code: int | None
    response_time_ms: int | None
    redirected: bool
    final_url: str | None
    page_size: str | None
    page_size_bytes: int | None
    is_https: bool | None
    ssl: SSLInfoModel | None
    html: HTMLInfoModel | None
    links: LinkReportModel | None
    pagespeed: PageSpeedModel | None = None
    score: int
    score_explanation: str
    score_breakdown: dict[str, int]
    error: str | None


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """Serve the frontend page."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict:
    """Liveness probe for local checks and the hosting platform."""
    return {"status": "ok"}


@app.get("/api/config")
async def api_config() -> dict:
    """Which optional features this server has enabled (used by the frontend)."""
    return {"pagespeed": pagespeed.is_enabled()}


class HistoryItem(BaseModel):
    url: str
    final_url: str | None
    status: str
    status_code: int | None
    score: int
    response_time_ms: int | None
    checked_at: str


@app.get("/api/history", response_model=list[HistoryItem])
async def api_history(limit: int = Query(10, ge=1, le=50)) -> list[dict]:
    """Most recent checks, newest first."""
    return await db.recent_checks(limit)


@app.post("/api/check", response_model=CheckResponse)
async def api_check(body: CheckRequest) -> dict:
    """Check a website. Returns 422 with a readable message for invalid URLs."""
    try:
        url = normalize_url(body.url)
        # PageSpeed runs on Google's side, so run it alongside our own check.
        tasks = [check_url(url, check_broken_links=body.check_links)]
        if body.pagespeed:
            tasks.append(pagespeed.run_pagespeed(url))
        result, *extra = await asyncio.gather(*tasks)
    except InvalidURLError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    score = calculate_score(result)
    response = {
        **result.to_dict(),
        "score": score.score,
        "score_explanation": score.explanation,
        "score_breakdown": score.breakdown,
        "pagespeed": extra[0].to_dict() if extra else None,
    }
    await db.save_check(response)  # never raises; storage problems are only logged
    return response
