# GitHireMe data contract

This file is the single source of truth for the JSON exchanged between the
backend and the frontend. The frontend already renders this shape; the backend
must not invent extra keys for the AI review and must not change the meaning of
the metric keys.

## `POST /analyze`

Request:

```json
{ "username": "octocat" }
```

Successful response (`200`):

```json
{
  "profile": {
    "login": "octocat",
    "name": "The Octocat",
    "avatar_url": "https://avatars.githubusercontent.com/...",
    "html_url": "https://github.com/octocat",
    "public_repos": 8,
    "followers": 25595,
    "following": 9,
    "created_at": "2011-01-25T18:44:36Z"
  },
  "score": 72,
  "score_breakdown": {
    "readme": { "points": 16.7, "max": 25 },
    "description": { "points": 13.3, "max": 20 },
    "activity": { "points": 20.0, "max": 25 },
    "diversity": { "points": 5.0, "max": 10 },
    "project_depth": { "points": 17.5, "max": 20 }
  },
  "metrics": {},
  "notes": [],
  "notice": null,
  "ai": {},
  "fetched_at": "2026-12-14T12:00:00+00:00"
}
```

- `profile` is the small set of public profile fields the report header needs.
- `score` is the deterministic, locally computed 0–100 score. It is always
  present and never depends on Gemini.
- `score_breakdown` explains the local score. Points add up to the score.
- `notice` is `null` or a single `{ "kind": string, "message": string }` object
  for a report-level data caveat. `kind` is `empty_profile`,
  `no_analyzed_repositories`, or `only_forks`.
- `notes` are additional data caveats displayed under "About this data".
- `fetched_at` is an ISO 8601 UTC timestamp.

## Metrics object

Everything in `metrics` is computed with plain Python from public GitHub data.
No AI is involved. It deliberately contains aggregate values only: no login,
name, email, repository description, token, private repository or other
identity field.

| Key | Type | Meaning |
| --- | --- | --- |
| `followers` | integer | Public follower count. |
| `public_repos` | integer | Count reported by the GitHub profile. |
| `repos_reported` | integer | Same public repository count, kept for the coverage note. |
| `repos_analyzed` | integer | Repository records actually fetched and measured. |
| `original_repos` | integer | Non-fork repositories among those analyzed. |
| `forked_repos` | integer | Fork repositories among those analyzed; excluded from scoring. |
| `readme_checked` | integer | Original repositories whose README presence was established. |
| `readmes_present` | integer | Of those checked, how many have a README. |
| `readme_coverage_pct` | number | `readmes_present / readme_checked * 100`, rounded to 1 decimal. |
| `description_coverage_pct` | number | % of original repositories with a non-empty description. |
| `no_description_pct` | number | `100 - description_coverage_pct`. |
| `language_diversity` | integer | Number of distinct primary languages among original repositories. |
| `language_repos_total` | integer | Original repositories with a primary language (the chart denominator). |
| `language_distribution` | array | `{ "language": string, "count": integer, "pct": number }`, sorted by count descending. |
| `top_languages` | array | First 8 entries of `language_distribution`. |
| `stars_total` | integer | Stars across original repositories only. |
| `commits_last_6_months` | integer or null | Authored public commits in the last 180 days from GitHub commit search, scoped to repositories owned by the profile. |
| `commits_available` | boolean | `false` when commit search was unavailable; activity then uses push events. |
| `active_repos_last_6_months` | integer | Distinct repositories with at least one authored public commit in the last 180 days, counted from the same commit search. Falls back to distinct repositories in recent PushEvents only when commit search is unavailable (`commits_last_6_months` is then `null`). |
| `pushes_last_6_months` | integer | Public PushEvents in the latest 100 events (GitHub exposes ~90 days). |
| `activity_source` | `"commits"` or `"pushes"` | Which activity source the score used. |
| `last_push_at` | string or null | Most recent public push event timestamp. |
| `account_age_years` | number | Years since account creation, 1 decimal. |

Language distribution uses each repository's primary `language` field from the
repository list. It is a count of repositories, not bytes, because the report
chart is labelled "Primary language of original repositories" and counts repos
on its legend.

Coverage limit: at most `GITHUB_MAX_REPOS` (default 300) of the most recently
pushed owned repositories are analyzed. When `repos_reported` is greater, a
note says how many were covered. Forked repositories remain in the fetch so
they can be counted and excluded explicitly.

Commit-search limit: GitHub exposes at most the first 1,000 results (10 pages of
100), ordered by author date. `commits_last_6_months` is the search's
`total_count`, while `active_repos_last_6_months` counts distinct repositories
among those returned matches. When the total is positive the active-repository
count is at least 1; above 1,000 matching commits the repository count is a
lower bound. When `commits_available` is `true`,
`active_repos_last_6_months` is computed from commit search, never from push
events. When `commits_available` is `false`, `commits_last_6_months` is `null`
and `active_repos_last_6_months` counts repositories in recent PushEvents.

## AI review object

The AI input is **only** the metrics object above. Repository names,
descriptions, profile identity fields and tokens are never sent.

Successful AI review (`ai.available === true`):

```json
{
  "available": true,
  "model": "gemini-3.1-flash-lite",
  "score": 78,
  "strengths": ["...", "...", "..."],
  "gaps": ["...", "...", "..."],
  "edits": ["...", "...", "..."],
  "generated_at": "2026-12-14T12:00:05+00:00"
}
```

- `score` is an integer 0–100: Gemini's qualitative read of the metrics.
- There are exactly 3 non-empty strings in each of `strengths`, `gaps` and
  `edits`.
- The UI keeps its existing labels: `gaps` is rendered under "Weaknesses" and
  `edits` under "Recommended edits".
- `ai.score` is shown as a secondary AI read. The report badge continues to
  show the deterministic local `score`.

Unavailable AI review (`ai.available === false`), with the same fixed keys:

```json
{
  "available": false,
  "model": "gemini-3.1-flash-lite",
  "score": null,
  "strengths": [],
  "gaps": [],
  "edits": [],
  "reason": "missing_api_key",
  "message": "AI analysis is currently unavailable because no Gemini API key is configured."
}
```

The metrics report is still a `200` in this state.

## Error responses

All errors use FastAPI's `{ "detail": "..." }` shape and are rendered by the
existing terminal/diff error panel.

| Status | Condition | Example detail |
| --- | --- | --- |
| `404` | Username does not exist | `GitHub user 'nope' was not found.` |
| `422` | Username is empty | `Enter a GitHub username.` |
| `422` | Username is malformed | `That does not look like a valid GitHub username.` |
| `429` | GitHub rate limit hit (`403` with `x-ratelimit-remaining: 0`, or `429`) | Includes the active limit (60 or 5000/hour) and reset time when available. |
| `502` | GitHub unreachable or GitHub server error | `GitHub is having trouble right now.` |

A profile with zero public repositories returns `200`, zeros in the metrics,
`notice.kind = "empty_profile"`, and `ai.available = false` with
`reason = "no_repositories"`. It is a valid report, not a crash.

## Privacy invariants

- GitHub requests use `GITHUB_TOKEN` when present; if the token is missing or
  rejected, the fetcher retries unauthenticated and continues at 60 requests/hour.
- Only `api.github.com` REST requests receive the GitHub token. Raw README
  checks go to `raw.githubusercontent.com` without it.
- The Gemini prompt contains only `metrics`. `GEMINI_API_KEY` stays server-side.
- No database or persistent storage is used; the in-memory GitHub cache is the
  only server-side state and it is cleared on restart.
