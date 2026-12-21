"""GitHireMe FastAPI entry point.

Run from the project root:

    uvicorn backend.main:app --reload

The same server also serves the plain HTML/CSS/JS frontend from ``frontend/``.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

from . import ai_reporter  # noqa: E402  (loaded after .env for consistency)
from .analyzer import analyze_profile  # noqa: E402
from .github_fetcher import (  # noqa: E402
    GitHubAPIError,
    GitHubNetworkError,
    GitHubRateLimitError,
    UsernameNotFoundError,
    fetch_profile,
)

logger = logging.getLogger("githireme")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")

app = FastAPI(
    title="GitHireMe API",
    description=(
        "Quantitative GitHub profile analysis plus an AI-powered review. "
        "Only aggregate public-profile metrics are sent to the LLM."
    ),
    version="1.0.0",
)

# Local development only: the frontend may be served by a Live Server on :5500
# instead of by this FastAPI app.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalyzeRequest(BaseModel):
    username: str = Field(
        ...,
        max_length=39,
        description="GitHub username, optionally prefixed with @.",
    )

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        username = value.strip()
        if username.startswith("@"):
            username = username[1:].strip()
        if not username:
            raise ValueError("Enter a GitHub username.")
        if not USERNAME_PATTERN.fullmatch(username):
            raise ValueError("That does not look like a valid GitHub username.")
        return username


@app.post("/analyze")
async def analyze(request: AnalyzeRequest) -> dict:
    """Analyze a public GitHub profile.

    Returns quantitative metrics and a score computed locally, plus an AI review
    with strengths, gaps, edits and its own score. If the AI step fails the
    report still succeeds with ``ai.available = false``.
    """
    username = request.username

    try:
        profile = await fetch_profile(username)
    except UsernameNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GitHubRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except GitHubNetworkError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except GitHubAPIError as exc:
        logger.warning("GitHub API error for %s: %s", username, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    analysis = analyze_profile(profile)
    metrics = analysis["metrics"]

    notice = None
    if metrics["repos_reported"] == 0:
        notice = {
            "kind": "empty_profile",
            "message": (
                "This profile has no public repositories. The score is 0 and no AI "
                "review was generated."
            ),
        }
    elif metrics["repos_analyzed"] == 0:
        notice = {
            "kind": "no_analyzed_repositories",
            "message": (
                "GitHub reported public repositories, but none could be analyzed. "
                "The report below is incomplete."
            ),
        }
    elif metrics["original_repos"] == 0:
        notice = {
            "kind": "only_forks",
            "message": (
                "Every analyzed repository is a fork. Forked repositories are "
                "excluded from the repository-quality measurements."
            ),
        }

    try:
        ai_report = await ai_reporter.generate_ai_report(analysis)
    except Exception:  # defensive: the quantitative report must still render
        logger.exception("AI report generation crashed unexpectedly")
        ai_report = {
            "available": False,
            "model": ai_reporter.DEFAULT_MODEL,
            "score": None,
            "strengths": [],
            "gaps": [],
            "edits": [],
            "reason": "unexpected_error",
            "message": (
                "AI analysis is currently unavailable due to an unexpected error. "
                "The quantitative analysis below is still complete."
            ),
        }

    return {
        "profile": profile["user"],
        "score": analysis["score"],
        "score_breakdown": analysis["score_breakdown"],
        "metrics": metrics,
        "notes": analysis["notes"],
        "notice": notice,
        "ai": ai_report,
        "fetched_at": profile["fetched_at"],
    }


FRONTEND_DIR = PROJECT_ROOT / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
