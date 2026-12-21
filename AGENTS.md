# AGENTS.md — GitHireMe

## Project Overview

**GitHireMe** is a web tool that analyzes any user's GitHub profile and produces a clear,
actionable report: strengths, weaknesses, and specific recommendations to improve the
profile before applying to a university, scholarship, or job.

**Target audience:** students and beginner developers building their technical profile
(e.g., high school and university students preparing for scholarship applications or
internship opportunities).

**Built for the GenHacks 2026 hackathon** — Track: AI, Agentic Systems, Cybersecurity, and
Dev Tools. Software only (no hardware involved).

---

## How It Works (Flow)

1. The user enters a GitHub username in a simple input field on the frontend.
2. The backend fetches the user's data via the GitHub REST API (no token required — the
   60 requests/hour limit is enough for a demo).
3. A local quantitative analysis is computed (no AI involved): percentage of repos with a
   README, language diversity, commit activity over the last 6 months, percentage of repos
   with no description.
4. Summarized data (repo names + descriptions + top languages + the quantitative metrics)
   is sent to an external LLM, which returns: 3 strengths, 3 weaknesses, and 3 specific,
   actionable recommendations (not generic statements).
5. The result is displayed on a report page: a top card (avatar, name, score out of 100),
   strengths section, weaknesses section, recommendations section, and a chart (pie chart)
   of language distribution.

---

## Tech Stack (fixed — do not change)

```
githireme/
├── backend/
│   ├── main.py            ← FastAPI, entry point, one main POST /analyze endpoint
│   ├── github_fetcher.py  ← fetches data from the GitHub REST API (requests or httpx)
│   ├── analyzer.py        ← local quantitative metrics (no AI)
│   └── ai_reporter.py     ← builds the prompt, calls the LLM, parses the response
├── frontend/
│   ├── index.html
│   ├── app.js             ← fetches from backend, renders results, draws the pie chart
│   └── style.css
├── requirements.txt
├── .env.example           ← LLM API key is read from an environment variable, never hardcoded
└── README.md
```

- Backend: Python 3.11+, FastAPI, Uvicorn
- Frontend: plain HTML/CSS/JS (no framework — speed and simplicity are the priority given
  the hackathon time limit)
- Charting: Chart.js (via CDN)
- No database — everything is computed on request (stateless)

---

## AI Constraints (important — follow precisely)

1. **Transparency about external data:** the project sends public GitHub data (repo names,
   descriptions, languages) to an external LLM to generate the smart analysis. It must never
   send private or sensitive data (no emails, no tokens, no personal info from the profile).
   This must be clearly documented in README.md under a section titled "Privacy Note".
2. **No fake AI claims:** the quantitative part (analyzer.py) is computed with plain Python
   logic, with no LLM call involved. Only the final recommendations (3 strengths / 3
   weaknesses / 3 recommendations) are generated via the LLM. Do not claim in the UI or
   description that "everything is AI-analyzed" — be precise: "quantitative analysis +
   AI-powered recommendations".
3. **API key handling:** read only from an environment variable (`.env`, not committed to
   GitHub — add it to `.gitignore`). Never hardcode any API key in the code under any
   circumstance.
4. **Error handling:** if the LLM call fails (e.g., quota exceeded or network error), the
   report must still display the quantitative results with a clear message like "AI
   analysis is currently unavailable" — the app must not crash entirely.
5. **GitHub API rate limits:** handle the 60 requests/hour unauthenticated limit sensibly
   (e.g., cache the result in memory for the same username during a session to avoid
   burning the quota while testing).
6. **Disclose AI tools used in development:** at the end of README.md, add a section titled
   "Built With AI Assistance" stating that the code was developed with the help of Codex,
   as required by the GenHacks rules ("Acknowledge external resources, datasets, APIs, and
   AI tools used").

---

## Definition of Done

- [ ] The user can enter a real GitHub username and get a complete report within a few seconds
- [ ] The report shows: overall score, strengths, weaknesses, recommendations, and a
      language distribution chart
- [ ] The code runs locally with a single command for both backend and frontend (documented
      in README.md)
- [ ] Edge cases are handled: username not found, network failure, LLM failure
- [ ] README.md includes: project description, how to run it, a Privacy Note section, and a
      Built With AI Assistance section

---

## Out of Scope (don't waste time on)

- No user authentication (login) — the tool is open, no accounts
- No database or persistent storage
- No complex deployment — running clearly and correctly locally is enough; deploying to
  Vercel/Render is optional if time remains
- No complex UI design — clarity and simplicity matter more than visual polish