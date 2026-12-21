"""GitHub REST API data fetching for GitHireMe.

Only public GitHub data is fetched. The module never requests private data. A
``GITHUB_TOKEN`` is used only on api.github.com to raise the hourly rate limit;
if it is missing or rejected, every request is retried without it at the lower
unauthenticated limit. An in-memory cache protects the quota during a session.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_URL = "https://api.github.com"
GITHUB_RAW_URL = "https://raw.githubusercontent.com"
USER_AGENT = "GitHireMe/1.0"

# Up to three pages of the most recently pushed owned repositories. A cap keeps
# one analysis predictably fast and well inside the authenticated quota while
# still paginating (rather than silently looking only at the first page).
DEFAULT_MAX_REPOS = 300
HARD_MAX_REPOS = 1000
REPOS_PER_PAGE = 100
MAX_EVENTS = 100
ACTIVITY_WINDOW_DAYS = 180
# GitHub commit search exposes at most the first 1,000 results (10 pages).
COMMIT_SEARCH_PAGE_SIZE = 100
COMMIT_SEARCH_MAX_RESULTS = 1000
DEFAULT_CACHE_TTL_SECONDS = 600
README_CONCURRENCY = 24
README_CANDIDATES = ("README.md", "readme.md", "README.rst", "README")

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_cache_lock = asyncio.Lock()


class _AuthState:
    """Track the optional GitHub token for one fetch.

    A rejected token is disabled and the request is retried without it. This
    keeps a bad/expired token from turning into a hard failure.
    """

    def __init__(self, token: str | None) -> None:
        self.token = token
        self.rejected = False
        self.logged = False
        self.limit: int | None = None

    @property
    def authenticated(self) -> bool:
        return bool(self.token) and not self.rejected

    def headers(self) -> dict[str, str]:
        if self.authenticated:
            return {"Authorization": f"Bearer {self.token}"}
        return {}

    def reject(self) -> None:
        self.rejected = True
        if not self.logged:
            logger.warning(
                "GITHUB_TOKEN was rejected by GitHub; continuing without "
                "authentication at the 60 requests/hour limit."
            )
            self.logged = True


class GitHubAPIError(Exception):
    """Base class for errors raised while talking to GitHub."""


class UsernameNotFoundError(GitHubAPIError):
    def __init__(self, username: str) -> None:
        self.username = username
        super().__init__(f"GitHub user '{username}' was not found.")


class GitHubRateLimitError(GitHubAPIError):
    def __init__(
        self,
        reset_at: datetime | None = None,
        *,
        limit: int | None = None,
        authenticated: bool = False,
    ) -> None:
        self.reset_at = reset_at
        self.limit = limit
        self.authenticated = authenticated
        if limit:
            plan = f"{limit:,} requests/hour"
            plan += " authenticated" if authenticated else " unauthenticated"
        else:
            plan = "60 requests/hour unauthenticated"
        message = f"GitHub API rate limit exceeded ({plan}). Please try again later."
        if reset_at is not None:
            message += f" The limit resets at {reset_at.strftime('%H:%M UTC')}."
        super().__init__(message)


class GitHubNetworkError(GitHubAPIError):
    """Raised when GitHub cannot be reached or returns a server error."""


def _cache_ttl_seconds() -> int:
    raw = os.getenv("GITHUB_CACHE_TTL_SECONDS", str(DEFAULT_CACHE_TTL_SECONDS))
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_CACHE_TTL_SECONDS


def _max_repos() -> int:
    raw = os.getenv("GITHUB_MAX_REPOS", str(DEFAULT_MAX_REPOS))
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_REPOS
    return max(1, min(value, HARD_MAX_REPOS))


def _github_token() -> str | None:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    return token or None


def _request_headers() -> dict[str, str]:
    return {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def fetch_profile(username: str, *, force_refresh: bool = False) -> dict[str, Any]:
    """Fetch the public profile, repositories and recent activity of a user.

    Results are cached in memory for ``GITHUB_CACHE_TTL_SECONDS`` seconds.
    """
    cache_key = username.strip().lower()
    if not force_refresh:
        cached = _get_cached(cache_key)
        if cached is not None:
            return cached

    auth = _AuthState(_github_token())
    async with httpx.AsyncClient(
        headers=_request_headers(),
        timeout=httpx.Timeout(20.0, connect=10.0),
        follow_redirects=True,
    ) as client:
        user_payload = await _request_json(
            client, auth, f"/users/{cache_key}", username=cache_key
        )
        login = str(user_payload.get("login") or cache_key)

        # The commit search can take a few seconds on GitHub's side; run it
        # alongside the repository/event fetches and README checks. A profile
        # with no public repositories cannot have commits in owned repositories,
        # so skip the search instead of spending its separate rate limit.
        public_repos = int(user_payload.get("public_repos") or 0)
        commit_task: asyncio.Task[dict[str, Any] | None] | None = None
        if public_repos > 0:
            commit_task = asyncio.create_task(
                _fetch_commit_activity(client, auth, login)
            )

        try:
            repos_payload, events_payload = await asyncio.gather(
                _fetch_repos(client, auth, login),
                _request_json(
                    client,
                    auth,
                    f"/users/{login}/events/public",
                    params={"per_page": MAX_EVENTS},
                    username=login,
                ),
            )
        except BaseException:
            if commit_task is not None:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass
            raise

        user = _select_user(user_payload)
        repos = [_select_repo(repo) for repo in repos_payload if isinstance(repo, dict)]
        await _attach_readme_flags(client, login, repos)
        commit_activity = await commit_task if commit_task is not None else None
        if commit_activity is None and public_repos == 0:
            # No public repositories means no owned commits to search for.
            commit_activity = {"commit_count": 0, "active_repo_count": 0}
        events = _summarize_events(events_payload, commit_activity)

    profile = {
        "user": user,
        "repos": repos,
        "events": events,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "repos_analyzed": len(repos),
        "repos_reported": user["public_repos"],
    }

    async with _cache_lock:
        _cache[cache_key] = (time.time(), profile)
        if login.lower() != cache_key:
            _cache[login.lower()] = (time.time(), profile)

    return copy.deepcopy(profile)


def _get_cached(cache_key: str) -> dict[str, Any] | None:
    entry = _cache.get(cache_key)
    if entry is None:
        return None
    stored_at, profile = entry
    ttl = _cache_ttl_seconds()
    if ttl <= 0 or (time.time() - stored_at) > ttl:
        _cache.pop(cache_key, None)
        return None
    return copy.deepcopy(profile)


def clear_cache() -> None:
    """Drop every cached profile (useful for tests and demos)."""
    _cache.clear()


def _select_user(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep only the public fields the UI needs.

    Email addresses, tokens and similar personal data are deliberately dropped
    here so they can never reach the LLM layer.
    """
    return {
        "login": payload.get("login") or "",
        "name": payload.get("name") or "",
        "avatar_url": payload.get("avatar_url") or "",
        "html_url": payload.get("html_url") or "",
        "public_repos": int(payload.get("public_repos") or 0),
        "followers": int(payload.get("followers") or 0),
        "following": int(payload.get("following") or 0),
        "created_at": payload.get("created_at"),
    }


def _select_repo(payload: dict[str, Any]) -> dict[str, Any]:
    description = payload.get("description") or ""
    topics = payload.get("topics") or []
    return {
        "name": payload.get("name") or "",
        "description": str(description).strip(),
        "language": payload.get("language"),
        "stars": int(payload.get("stargazers_count") or 0),
        "forks": int(payload.get("forks_count") or 0),
        "fork": bool(payload.get("fork")),
        "archived": bool(payload.get("archived")),
        "topics": [str(topic) for topic in topics if isinstance(topic, str)],
        "created_at": payload.get("created_at"),
        "pushed_at": payload.get("pushed_at"),
        "default_branch": payload.get("default_branch") or "main",
        "has_readme": None,
    }


async def _fetch_repos(
    client: httpx.AsyncClient,
    auth: _AuthState,
    login: str,
) -> list[dict[str, Any]]:
    """Fetch owned repositories page by page, up to ``GITHUB_MAX_REPOS``."""
    limit = _max_repos()
    collected: list[dict[str, Any]] = []
    page = 1

    while len(collected) < limit:
        payload = await _request_json(
            client,
            auth,
            f"/users/{login}/repos",
            params={
                "per_page": REPOS_PER_PAGE,
                "page": page,
                "sort": "pushed",
                "direction": "desc",
                "type": "owner",
            },
            username=login,
        )
        if not isinstance(payload, list):
            raise GitHubAPIError("GitHub returned an unexpected repository list.")

        collected.extend(repo for repo in payload if isinstance(repo, dict))
        if len(payload) < REPOS_PER_PAGE:
            break
        page += 1

    return collected[:limit]


async def _attach_readme_flags(
    client: httpx.AsyncClient,
    owner: str,
    repos: list[dict[str, Any]],
) -> None:
    """Mark whether each original repository has a README file.

    README presence is checked against raw.githubusercontent.com so that these
    checks do not consume the REST API quota. Failures are recorded as ``None``
    ("unknown") rather than crashing the whole report.
    """
    targets = [repo for repo in repos if not repo["fork"] and repo["name"]]
    semaphore = asyncio.Semaphore(README_CONCURRENCY)

    async def fill(repo: dict[str, Any]) -> None:
        repo["has_readme"] = await _repo_has_readme(
            client, owner, repo["name"], repo["default_branch"], semaphore
        )

    await asyncio.gather(*(fill(repo) for repo in targets))


async def _repo_has_readme(
    client: httpx.AsyncClient,
    owner: str,
    repo: str,
    branch: str,
    semaphore: asyncio.Semaphore,
) -> bool | None:
    async with semaphore:
        for filename in README_CANDIDATES:
            url = f"{GITHUB_RAW_URL}/{owner}/{repo}/{branch}/{filename}"
            try:
                response = await client.head(url, timeout=httpx.Timeout(8.0))
            except httpx.RequestError:
                continue
            if response.status_code == 200:
                return True
            if response.status_code in (403, 429):
                # Raw content CDN asked us to slow down; do not guess.
                return None
        return False


def _summarize_events(
    events_payload: Any, commit_activity: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Summarize public activity over the last six months.

    The commit count and the distinct active-repository count both come from
    GitHub's commit search API so the two metrics describe the same set of
    authored commits. Push events are only the fallback when that search is
    rate limited or unavailable; GitHub exposes roughly the last 90 days of
    public events, and they are not scoped to authored commits.

    If commit search is unavailable, ``commits_last_6_months`` is ``None``
    instead of being silently reported as zero and active repositories fall
    back to distinct repositories in recent PushEvents.
    """
    if not isinstance(events_payload, list):
        events_payload = []

    cutoff = datetime.now(timezone.utc) - timedelta(days=ACTIVITY_WINDOW_DAYS)
    push_events = 0
    push_active_repos: set[str] = set()
    last_push: datetime | None = None

    for event in events_payload:
        if not isinstance(event, dict) or event.get("type") != "PushEvent":
            continue
        created_at = _parse_datetime(event.get("created_at"))
        if created_at is None or created_at < cutoff:
            continue

        push_events += 1

        repo = event.get("repo") or {}
        repo_name = repo.get("name")
        if isinstance(repo_name, str) and repo_name:
            push_active_repos.add(repo_name)

        if last_push is None or created_at > last_push:
            last_push = created_at

    commit_count: int | None = None
    commit_active_repo_count = 0
    if isinstance(commit_activity, dict):
        raw_count = commit_activity.get("commit_count")
        if (
            isinstance(raw_count, int)
            and not isinstance(raw_count, bool)
            and raw_count >= 0
        ):
            commit_count = raw_count
            raw_active = commit_activity.get("active_repo_count")
            if (
                isinstance(raw_active, int)
                and not isinstance(raw_active, bool)
                and raw_active >= 0
            ):
                commit_active_repo_count = raw_active
            if commit_count > 0 and commit_active_repo_count == 0:
                # A positive commit total necessarily means at least one repo.
                commit_active_repo_count = 1

    commits_available = commit_count is not None
    active_repo_count = (
        commit_active_repo_count
        if commits_available
        else len(push_active_repos)
    )

    if commits_available:
        note = (
            "Commits and active repositories come from GitHub's commit search "
            "API; active repositories are counted from up to the first 1,000 "
            "matched commits. Push events come from the public events feed, "
            "which GitHub limits to roughly 90 days and 100 returned events "
            "per request."
        )
    else:
        note = (
            "GitHub's commit search was unavailable, so activity falls back to "
            "public PushEvents from the events feed, which GitHub limits to "
            "roughly 90 days and 100 returned events per request."
        )

    return {
        "window_days": ACTIVITY_WINDOW_DAYS,
        "public_push_events": push_events,
        "commits_last_6_months": commit_count,
        "commits_available": commits_available,
        "active_repos_last_6_months": active_repo_count,
        "last_push_at": last_push.isoformat() if last_push else None,
        "events_returned": len(events_payload),
        "note": note,
    }


async def _fetch_commit_activity(
    client: httpx.AsyncClient,
    auth: _AuthState,
    login: str,
) -> dict[str, Any] | None:
    """Fetch the authored commit count and active repository count together.

    Both values are derived from the same GitHub commit search, which is scoped
    to repositories owned by the profile. This guarantees a positive commit
    count always has at least one active repository instead of mixing a
    six-month commit total with a separate 90-day push-event feed.

    The search API has its own 10 requests/minute unauthenticated quota (30/min
    authenticated). Any failure returns ``None`` so a report can still be
    generated from push events. The counts are indexed public-commit estimates:
    search can lag, private/unindexed commits are absent, and GitHub only
    exposes the first 1,000 results, so for very large profiles the distinct
    repository count is a lower bound based on the most recent 1,000 matches.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=ACTIVITY_WINDOW_DAYS)).date()
    # Scope to repositories owned by this user. A plain `author:` query also
    # matches the same authored commits in unrelated forks and can inflate the
    # count dramatically. Contributions to repositories owned by other people
    # are excluded, which is a documented limitation of the activity metric.
    query = f"user:{login} author:{login} author-date:>={since.isoformat()}"
    base_params: dict[str, Any] = {
        "q": query,
        "per_page": COMMIT_SEARCH_PAGE_SIZE,
        "sort": "author-date",
        "order": "desc",
    }

    try:
        first_page = await _request_json(
            client,
            auth,
            "/search/commits",
            params={**base_params, "page": 1},
            username=login,
        )
    except GitHubAPIError:
        return None

    if not isinstance(first_page, dict):
        return None
    total = first_page.get("total_count")
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        return None

    active_repos = _extract_commit_repository_names(first_page.get("items"))
    capped_total = min(total, COMMIT_SEARCH_MAX_RESULTS)
    max_pages = (
        capped_total + COMMIT_SEARCH_PAGE_SIZE - 1
    ) // COMMIT_SEARCH_PAGE_SIZE

    for page in range(2, max_pages + 1):
        try:
            payload = await _request_json(
                client,
                auth,
                "/search/commits",
                params={**base_params, "page": page},
                username=login,
            )
        except GitHubAPIError:
            # The total is already known; keep the repositories counted so far.
            break
        if not isinstance(payload, dict):
            break
        active_repos.update(_extract_commit_repository_names(payload.get("items")))

    active_repo_count = len(active_repos)
    if total > 0 and active_repo_count == 0:
        # Search reported commits but omitted repository metadata; at least one
        # repository must contain them.
        active_repo_count = 1

    return {
        "commit_count": total,
        "active_repo_count": active_repo_count,
    }


def _extract_commit_repository_names(items: Any) -> set[str]:
    repos: set[str] = set()
    if not isinstance(items, list):
        return repos
    for item in items:
        if not isinstance(item, dict):
            continue
        repository = item.get("repository")
        if not isinstance(repository, dict):
            continue
        full_name = repository.get("full_name")
        if isinstance(full_name, str) and full_name.strip():
            repos.add(full_name.strip().lower())
    return repos


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


async def _request_json(
    client: httpx.AsyncClient,
    auth: _AuthState,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    username: str | None = None,
) -> Any:
    url = f"{GITHUB_API_URL}{path}"
    attempted_without_token = auth.rejected

    while True:
        headers = auth.headers()
        try:
            response = await client.get(url, params=params, headers=headers)
        except httpx.RequestError as exc:
            raise GitHubNetworkError(
                "Could not reach GitHub. Check your internet connection and try again."
            ) from exc

        _remember_limit(auth, response)

        if response.status_code == 401 and auth.authenticated:
            auth.reject()
            attempted_without_token = True
            continue

        if response.status_code == 403 and auth.authenticated:
            remaining = response.headers.get("x-ratelimit-remaining")
            if remaining != "0":
                # A public endpoint should never need scopes. Try once without
                # the token so an invalid/blocked token cannot hard-fail.
                auth.reject()
                attempted_without_token = True
                continue

        break

    if response.status_code == 404:
        raise UsernameNotFoundError(username or path.rstrip("/").rsplit("/", 1)[-1])

    if response.status_code in (403, 429):
        remaining = response.headers.get("x-ratelimit-remaining")
        reset_at = _parse_github_reset(response.headers.get("x-ratelimit-reset"))
        if remaining == "0" or response.status_code == 429:
            raise GitHubRateLimitError(
                reset_at,
                limit=auth.limit,
                authenticated=auth.authenticated,
            )
        raise GitHubAPIError(
            "GitHub rejected the request. Please wait a moment and try again."
        )

    if response.status_code >= 500:
        raise GitHubNetworkError(
            "GitHub is having trouble right now. Please try again shortly."
        )

    if response.status_code != 200:
        message = _extract_error_message(response)
        if attempted_without_token and response.status_code in (401, 403):
            message += " The configured GITHUB_TOKEN may be invalid."
        raise GitHubAPIError(message)

    try:
        return response.json()
    except ValueError as exc:
        raise GitHubAPIError("GitHub returned an unexpected response.") from exc


def _remember_limit(auth: _AuthState, response: httpx.Response) -> None:
    raw = response.headers.get("x-ratelimit-limit")
    if not raw:
        return
    try:
        auth.limit = int(raw)
    except ValueError:
        return


def _parse_github_reset(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def _extract_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("message"), str):
        message = payload["message"].strip()
        if message:
            return f"GitHub API error: {message}"
    return f"GitHub API error (HTTP {response.status_code})."
