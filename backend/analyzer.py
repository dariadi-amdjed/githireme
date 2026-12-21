"""Local quantitative analysis for GitHireMe.

Everything in this module is plain Python logic. No LLM is involved here; the
AI layer only consumes the summarized metrics produced by :func:`analyze_profile`.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

# Transparent, documented scoring weights. They add up to 100.
WEIGHT_README = 25
WEIGHT_DESCRIPTION = 20
WEIGHT_ACTIVITY = 25
WEIGHT_DIVERSITY = 10
WEIGHT_PROJECT_DEPTH = 20

# Reference points at which each component earns full marks.
COMMITS_FOR_FULL_ACTIVITY = 60
PUSHES_FOR_FULL_ACTIVITY = 20
ACTIVE_REPOS_FOR_FULL_ACTIVITY = 4
LANGUAGES_FOR_FULL_DIVERSITY = 4
REPOS_FOR_FULL_DEPTH = 8
STARS_FOR_FULL_DEPTH = 50


def analyze_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Return metrics, a 0-100 score and the score breakdown for a profile."""
    repos = profile.get("repos") or []
    events = profile.get("events") or {}
    user = profile.get("user") or {}

    original = [repo for repo in repos if not repo.get("fork")]
    forks = [repo for repo in repos if repo.get("fork")]

    readme_checked = [repo for repo in original if repo.get("has_readme") is not None]
    readmes_present = sum(1 for repo in readme_checked if repo.get("has_readme"))
    readme_coverage = _percentage(readmes_present, len(readme_checked))

    described = sum(1 for repo in original if str(repo.get("description") or "").strip())
    description_coverage = _percentage(described, len(original))

    language_counter = Counter(
        repo["language"] for repo in original if repo.get("language")
    )
    language_repos = sum(language_counter.values())
    language_distribution = [
        {
            "language": language,
            "count": count,
            "pct": _percentage(count, language_repos),
        }
        for language, count in language_counter.most_common()
    ]

    stars_total = sum(int(repo.get("stars") or 0) for repo in original)
    commits = events.get("commits_last_6_months")
    commits_available = isinstance(commits, int) and commits >= 0
    active_repos = int(events.get("active_repos_last_6_months") or 0)
    if commits_available and commits > 0 and active_repos == 0:
        # Defensive invariant: authored commits imply at least one active repo.
        active_repos = 1
    pushes = int(events.get("public_push_events") or 0)

    readme_points = (readme_coverage / 100) * WEIGHT_README
    description_points = (description_coverage / 100) * WEIGHT_DESCRIPTION

    if commits_available:
        activity_source = "commits"
        activity_base = min(commits / COMMITS_FOR_FULL_ACTIVITY, 1.0)
    else:
        activity_source = "pushes"
        activity_base = min(pushes / PUSHES_FOR_FULL_ACTIVITY, 1.0)
    active_repo_ratio = min(active_repos / ACTIVE_REPOS_FOR_FULL_ACTIVITY, 1.0)
    activity_points = activity_base * (WEIGHT_ACTIVITY - 5) + active_repo_ratio * 5

    diversity_points = (
        min(len(language_counter) / LANGUAGES_FOR_FULL_DIVERSITY, 1.0)
        * WEIGHT_DIVERSITY
    )

    repo_points = min(len(original) / REPOS_FOR_FULL_DEPTH, 1.0) * 10
    star_points = min(stars_total / STARS_FOR_FULL_DEPTH, 1.0) * 10
    depth_points = repo_points + star_points

    breakdown = {
        "readme": round(readme_points, 1),
        "description": round(description_points, 1),
        "activity": round(activity_points, 1),
        "diversity": round(diversity_points, 1),
        "project_depth": round(depth_points, 1),
    }
    score = max(0, min(100, round(sum(breakdown.values()))))

    metrics = {
        "followers": int(user.get("followers") or 0),
        "public_repos": int(user.get("public_repos") or 0),
        "repos_analyzed": len(repos),
        "repos_reported": int(profile.get("repos_reported") or 0),
        "original_repos": len(original),
        "forked_repos": len(forks),
        "readme_checked": len(readme_checked),
        "readmes_present": readmes_present,
        "readme_coverage_pct": readme_coverage,
        "description_coverage_pct": description_coverage,
        "no_description_pct": round(100.0 - description_coverage, 1),
        "language_diversity": len(language_counter),
        "language_repos_total": language_repos,
        "language_distribution": language_distribution,
        "top_languages": language_distribution[:8],
        "stars_total": stars_total,
        "commits_last_6_months": commits if commits_available else None,
        "commits_available": commits_available,
        "active_repos_last_6_months": active_repos,
        "pushes_last_6_months": pushes,
        "activity_source": activity_source,
        "last_push_at": events.get("last_push_at"),
        "account_age_years": _account_age_years(user.get("created_at")),
    }

    return {
        "score": score,
        "score_breakdown": {
            "readme": {"points": breakdown["readme"], "max": WEIGHT_README},
            "description": {
                "points": breakdown["description"],
                "max": WEIGHT_DESCRIPTION,
            },
            "activity": {"points": breakdown["activity"], "max": WEIGHT_ACTIVITY},
            "diversity": {
                "points": breakdown["diversity"],
                "max": WEIGHT_DIVERSITY,
            },
            "project_depth": {
                "points": breakdown["project_depth"],
                "max": WEIGHT_PROJECT_DEPTH,
            },
        },
        "metrics": metrics,
        "notes": _build_notes(profile, metrics),
    }


def _percentage(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((part / total) * 100.0, 1)


def _account_age_years(created_at: Any) -> float:
    if not isinstance(created_at, str) or not created_at:
        return 0.0
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - created
    return round(max(delta.days, 0) / 365.25, 1)


def _build_notes(profile: dict[str, Any], metrics: dict[str, Any]) -> list[str]:
    """Human-readable caveats so the report never overstates its data."""
    notes: list[str] = []
    analyzed = metrics["repos_analyzed"]
    reported = metrics["repos_reported"]
    original = metrics["original_repos"]
    forks = metrics["forked_repos"]

    if reported == 0:
        # The API response carries a report-level notice for this case; avoid a
        # duplicate sentence in the notes list.
        pass
    elif original == 0:
        notes.append(
            f"All {analyzed} analyzed repositories are forks. Forked repositories "
            "are excluded from README, description, language and star scoring."
        )
    elif reported > analyzed:
        notes.append(
            f"Metrics cover the {analyzed} most recently pushed repositories out of "
            f"{reported} public repositories."
        )

    unchecked = original - metrics["readme_checked"]
    if unchecked > 0:
        notes.append(
            f"README presence could not be checked for {unchecked} "
            f"{'repository' if unchecked == 1 else 'repositories'}; coverage uses "
            "the repositories that could be checked."
        )

    if not metrics["commits_available"]:
        notes.append(
            "The six-month commit count was unavailable from GitHub; activity is "
            "estimated from public push events instead."
        )
    if profile.get("events", {}).get("note"):
        notes.append(str(profile["events"]["note"]))
    return notes
