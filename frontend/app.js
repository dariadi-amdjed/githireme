(() => {
  "use strict";

  const USERNAME_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/;
  const CHART_COLORS = [
    "#0f5f66",
    "#8f5b00",
    "#3d5a80",
    "#7a5c8e",
    "#6b6b2e",
    "#9a5b3c",
    "#2c5f8a",
    "#5e6b62",
  ];
  const DEFAULT_TITLE = "GitHireMe — a GitHub profile review";

  const els = {
    searchView: document.getElementById("search-view"),
    reportView: document.getElementById("report-view"),
    form: document.getElementById("analyze-form"),
    input: document.getElementById("username"),
    submitBtn: document.getElementById("submit-btn"),
    searchError: document.getElementById("search-error"),
    backBtn: document.getElementById("back-btn"),
    brandLink: document.getElementById("brand-link"),
    loading: document.getElementById("report-loading"),
    loadingUser: document.getElementById("loading-user"),
    loadingText: document.getElementById("loading-text"),
    reportError: document.getElementById("report-error"),
    reportErrorMessage: document.getElementById("report-error-message"),
    retryBtn: document.getElementById("retry-btn"),
    errorHomeBtn: document.getElementById("error-home-btn"),
    reportContent: document.getElementById("report-content"),
    avatar: document.getElementById("avatar"),
    reportTitle: document.getElementById("report-title"),
    profileLink: document.getElementById("profile-link"),
    statFollowers: document.getElementById("stat-followers"),
    statRepos: document.getElementById("stat-repos"),
    statAge: document.getElementById("stat-age"),
    scoreGrid: document.getElementById("score-grid"),
    scoreValue: document.getElementById("score-value"),
    metricGrid: document.getElementById("metric-grid"),
    secondaryMetrics: document.getElementById("secondary-metrics"),
    chartWrap: document.getElementById("chart-wrap"),
    chartCanvas: document.getElementById("language-chart"),
    chartEmpty: document.getElementById("chart-empty"),
    legendList: document.getElementById("language-legend-list"),
    legendNote: document.getElementById("language-denominator"),
    aiColumns: document.getElementById("ai-columns"),
    aiSource: document.getElementById("ai-source"),
    strengthsList: document.getElementById("strengths-list"),
    weaknessesList: document.getElementById("weaknesses-list"),
    recommendationsList: document.getElementById("recommendations-list"),
    aiFallback: document.getElementById("ai-fallback"),
    aiFallbackMessage: document.getElementById("ai-fallback-message"),
    notesSection: document.getElementById("notes"),
    notesList: document.getElementById("notes-list"),
    generatedAt: document.getElementById("generated-at"),
    tabs: Array.from(document.querySelectorAll(".tab")),
  };

  const state = {
    chart: null,
    controller: null,
    requestId: 0,
    loadingTimer: null,
    lastUsername: "",
    lastMetrics: null,
    scoreBreakdown: null,
    navLock: false,
  };

  /* ---------- helpers ---------- */

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (typeof text === "string") node.textContent = text;
    return node;
  }

  function formatNumber(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return number.toLocaleString("en-US");
  }

  function formatPercent(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return `${Number.isInteger(number) ? number : number.toFixed(1)}%`;
  }

  function safeDecode(value) {
    try {
      return decodeURIComponent(value);
    } catch {
      return "";
    }
  }

  function sanitizeProfileUrl(profile) {
    const url = typeof profile.html_url === "string" ? profile.html_url : "";
    if (/^https:\/\/github\.com\/[A-Za-z0-9-]+\/?$/.test(url)) return url;
    return profile.login
      ? `https://github.com/${encodeURIComponent(profile.login)}`
      : "https://github.com";
  }

  function setText(node, text) {
    if (node) node.textContent = text;
  }

  /* ---------- routing ---------- */

  function handleRoute() {
    const match = window.location.hash.match(/^#u\/(.+)$/);
    if (!match) {
      showSearchView();
      return;
    }
    const username = safeDecode(match[1]).trim();
    if (!username) {
      showSearchView();
      return;
    }
    startAnalysis(username);
  }

  function goHome() {
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    showSearchView();
    window.scrollTo(0, 0);
  }

  function showSearchView() {
    if (state.controller) state.controller.abort();
    state.requestId += 1;
    stopLoadingTimer();
    els.searchView.hidden = false;
    els.reportView.hidden = true;
    els.reportContent.hidden = true;
    els.reportError.hidden = true;
    els.loading.hidden = true;
    setText(els.searchError, "");
    els.searchError.hidden = true;
    document.title = DEFAULT_TITLE;
    destroyChart();
    window.setTimeout(() => els.input.focus(), 60);
  }

  function showSearchError(message) {
    setText(els.searchError, message);
    els.searchError.hidden = false;
  }

  /* ---------- form ---------- */

  function onSubmit(event) {
    event.preventDefault();
    els.searchError.hidden = true;
    const username = els.input.value.trim().replace(/^@+/, "");
    if (!username) {
      showSearchError("Enter a GitHub username to analyze.");
      return;
    }
    if (!USERNAME_PATTERN.test(username)) {
      showSearchError("GitHub usernames use letters, numbers and hyphens (1–39 characters).");
      return;
    }

    state.lastUsername = username;
    const targetHash = `#u/${encodeURIComponent(username)}`;
    if (window.location.hash.toLowerCase() === targetHash.toLowerCase()) {
      startAnalysis(username);
    } else {
      window.location.hash = targetHash;
    }
  }

  /* ---------- analysis request ---------- */

  async function startAnalysis(rawUsername) {
    const username = String(rawUsername || "").trim().replace(/^@+/, "");
    if (!username) {
      showSearchView();
      return;
    }

    state.lastUsername = username;
    els.input.value = username;
    document.title = `Analyzing @${username} — GitHireMe`;

    if (state.controller) state.controller.abort();
    const controller = new AbortController();
    state.controller = controller;
    const requestId = ++state.requestId;

    showReportShell(username);

    try {
      const response = await fetch("http://127.0.0.1:8000/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username }),
        signal: controller.signal,
      });

      let payload = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }

      if (!response.ok) {
        throw new Error(extractErrorMessage(payload, response.status));
      }
      if (requestId !== state.requestId) return;
      renderReport(payload);
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (requestId !== state.requestId) return;
      showReportError(
        error instanceof Error
          ? error.message
          : "Something went wrong while analyzing this profile. Please try again."
      );
    } finally {
      if (requestId === state.requestId) {
        stopLoadingTimer();
        state.controller = null;
      }
    }
  }

  function extractErrorMessage(payload, status) {
    if (payload && typeof payload.detail === "string") return payload.detail;
    if (payload && Array.isArray(payload.detail) && payload.detail.length > 0) {
      const first = payload.detail[0];
      if (first && typeof first.msg === "string") {
        return first.msg.replace(/^Value error,\s*/, "");
      }
    }
    if (status === 404) {
      return "That GitHub username was not found. Check the spelling and try again.";
    }
    if (status === 422) {
      return "That doesn’t look like a valid GitHub username.";
    }
    if (status === 429) {
      return "GitHub’s rate limit was reached. Please wait a while and try again.";
    }
    return `The analysis failed (HTTP ${status}). Please try again.`;
  }

  /* ---------- view state ---------- */

  function showReportShell(username) {
    els.searchView.hidden = true;
    els.reportView.hidden = false;
    els.reportContent.hidden = true;
    els.reportError.hidden = true;
    els.loading.hidden = false;
    setText(els.loadingUser, username ? `@${username}` : "");
    window.scrollTo(0, 0);
    startLoadingTimer();
  }

  function startLoadingTimer() {
    stopLoadingTimer();
    setText(els.loadingText, "Fetching public GitHub data and computing metrics…");
    state.loadingTimer = window.setTimeout(() => {
      if (state.controller && !state.controller.signal.aborted) {
        setText(
          els.loadingText,
          "Computing metrics and generating the AI review…"
        );
      }
    }, 4000);
  }

  function stopLoadingTimer() {
    if (state.loadingTimer) {
      window.clearTimeout(state.loadingTimer);
      state.loadingTimer = null;
    }
  }

  function showReportError(message) {
    els.loading.hidden = true;
    els.reportContent.hidden = true;
    els.reportError.hidden = false;
    setText(els.reportErrorMessage, message);
    document.title = "Analysis failed — GitHireMe";
    window.scrollTo(0, 0);
  }

  /* ---------- rendering ---------- */

  function renderReport(data) {
    if (!data || typeof data !== "object" || !data.profile || !data.metrics) {
      throw new Error("The server returned an incomplete report. Please try again.");
    }
    if (typeof data.score !== "number") {
      throw new Error("The server returned a report without a score.");
    }

    const profile = data.profile;
    const metrics = data.metrics;
    const name = String(profile.name || profile.login || "GitHub profile").trim();

    state.lastMetrics = metrics;
    state.scoreBreakdown = data.score_breakdown || null;

    els.loading.hidden = true;
    els.reportError.hidden = true;
    els.reportContent.hidden = false;

    els.avatar.onerror = () => {
      els.avatar.style.visibility = "hidden";
    };
    els.avatar.onload = () => {
      els.avatar.style.visibility = "visible";
    };
    els.avatar.src = profile.avatar_url || "";
    els.avatar.alt = `${name}’s GitHub avatar`;

    setText(els.reportTitle, name);
    setText(els.profileLink, `@${profile.login || "unknown"}`);
    els.profileLink.href = sanitizeProfileUrl(profile);

    setText(els.statFollowers, formatNumber(profile.followers));
    setText(els.statRepos, formatNumber(profile.public_repos));
    const age = Number(metrics.account_age_years);
    setText(
      els.statAge,
      Number.isFinite(age) && age > 0 ? `${age.toFixed(1)} yr` : "—"
    );

    renderScore(data.score);
    renderMetrics(metrics, state.scoreBreakdown);
    renderChart(metrics.language_distribution);
    renderAiReport(data.ai);
    renderNotes(data.notes, data.notice);
    renderGeneratedAt(data.fetched_at);
    setActiveTab("metrics");

    document.title = `${name} (@${profile.login || "github"}) — GitHireMe`;
  }

  function renderScore(score) {
    const safeScore = Math.max(0, Math.min(100, Math.round(score)));
    const band = safeScore >= 75 ? "add" : safeScore >= 50 ? "ink" : "del";

    setText(els.scoreValue, String(safeScore));
    els.scoreGrid.replaceChildren();
    for (let index = 0; index < 100; index += 1) {
      const block = el("span", "score-block");
      if (index < safeScore) {
        block.classList.add("is-filled", `band-${band}`);
      }
      els.scoreGrid.append(block);
    }
    els.scoreGrid.setAttribute(
      "aria-label",
      `Overall profile score ${safeScore} out of 100`
    );
    els.scoreGrid.setAttribute("role", "img");
  }

  function pointsLabel(key) {
    const entry = state.scoreBreakdown && state.scoreBreakdown[key];
    if (!entry || typeof entry.points !== "number" || typeof entry.max !== "number") {
      return "measured locally";
    }
    return `${formatNumber(entry.points)} of ${formatNumber(entry.max)} pts`;
  }

  function metricBlock({ name, value, unit, caption, subnote, visual, points, modifier }) {
    const block = el(
      "article",
      modifier ? `metric-primary ${modifier}` : "metric-primary"
    );

    const head = el("div", "metric-head");
    head.append(el("span", "metric-name", name), el("span", "metric-points", points));

    const valueNode = el(
      "p",
      String(value).length > 5 ? "metric-value is-compact" : "metric-value"
    );
    valueNode.append(document.createTextNode(String(value)));
    if (unit) valueNode.append(el("span", "metric-unit", unit));

    block.append(head, valueNode);

    if (visual) {
      const visualWrap = el("div", "metric-visual");
      visualWrap.append(visual);
      block.append(visualWrap);
    }

    const captionWrap = el("div");
    captionWrap.append(el("p", "metric-caption", caption));
    if (subnote) captionWrap.append(el("p", "metric-subnote", subnote));
    block.append(captionWrap);

    return block;
  }

  function segmentedReadme(present, checked) {
    const segments = el("div", "segmented");
    const dots = Math.max(1, Math.min(checked, 16));
    const filled = checked > 0 ? Math.round((present / checked) * dots) : 0;
    segments.setAttribute("aria-hidden", "true");
    for (let index = 0; index < dots; index += 1) {
      const dot = el("span");
      if (index < filled) dot.classList.add("is-present");
      segments.append(dot);
    }
    return segments;
  }

  function readmeVisual(present, checked) {
    if (checked === 0) return null;
    if (checked > 16) {
      const track = el("div", "stacked-track");
      const fill = el("span");
      fill.style.width = `${(present / checked) * 100}%`;
      track.append(fill);
      track.setAttribute("aria-hidden", "true");
      return track;
    }
    return segmentedReadme(present, checked);
  }

  function renderMetrics(metrics, breakdown) {
    els.metricGrid.replaceChildren();

    const checked = Number(metrics.readme_checked) || 0;
    const readmes = Number(metrics.readmes_present) || 0;
    const originalRepos = Number(metrics.original_repos) || 0;
    const described = Math.round((Number(metrics.description_coverage_pct) || 0) / 100 * originalRepos);
    const missing = Math.max(originalRepos - described, 0);
    const readmeCaption = checked
      ? `${formatNumber(readmes)} of ${formatNumber(checked)} checked repositories have a README`
      : "No original repositories were available to check";
    const readmeSubnote = checked
      ? `${formatNumber(checked - readmes)} ${checked - readmes === 1 ? "repository is" : "repositories are"} missing one`
      : "README coverage is not scored for this profile";

    const descriptionTrack = el("div", "stacked-track");
    const descriptionFill = el("span");
    descriptionFill.style.width = `${Math.max(0, Math.min(100, Number(metrics.description_coverage_pct) || 0))}%`;
    descriptionTrack.append(descriptionFill);
    descriptionTrack.setAttribute("aria-hidden", "true");

    const descriptionCaption = originalRepos
      ? `${formatNumber(described)} of ${formatNumber(originalRepos)} original repositories describe themselves`
      : "No original repositories were available to describe";
    const descriptionSubnote = originalRepos
      ? missing
        ? `${formatNumber(missing)} missing a description · ${formatPercent(metrics.no_description_pct)} of originals`
        : "Every original repository has a description"
      : "Description coverage is not scored for this profile";

    const commitsAvailable = metrics.commits_available === true;
    const activityValue = commitsAvailable
      ? Number(metrics.commits_last_6_months) || 0
      : Number(metrics.pushes_last_6_months) || 0;
    const activityTarget = commitsAvailable ? 60 : 20;
    const activityTrack = el("div", "neutral-track");
    const activityFill = el("span");
    activityFill.style.width = `${Math.min(100, (activityValue / activityTarget) * 100)}%`;
    activityTrack.append(activityFill);
    activityTrack.setAttribute("aria-hidden", "true");

    const activeRepos = Number(metrics.active_repos_last_6_months) || 0;
    const noRepositories = (Number(metrics.repos_analyzed) || 0) === 0;
    const commitsCaption = commitsAvailable
      ? "Authored commits over the last six months"
      : "Public pushes in the last ~90 days";
    let commitsSubnote;
    if (noRepositories) {
      commitsSubnote = "No public repositories are available to measure";
    } else if (commitsAvailable && activityValue === 0) {
      commitsSubnote = "No authored public commits in owned repositories over the last six months";
    } else if (!commitsAvailable && activityValue === 0) {
      commitsSubnote = "No public push events in the last ~90 days";
    } else {
      commitsSubnote = commitsAvailable
        ? `${formatNumber(activeRepos)} active ${activeRepos === 1 ? "repository" : "repositories"} · ${activityTarget} commits is full activity credit`
        : `${formatNumber(activeRepos)} active ${activeRepos === 1 ? "repository" : "repositories"} · ${activityTarget} pushes is full activity credit`;
    }

    els.metricGrid.append(
      metricBlock({
        name: "README coverage",
        value: formatPercent(metrics.readme_coverage_pct),
        caption: readmeCaption,
        subnote: readmeSubnote,
        visual: readmeVisual(readmes, checked),
        points: pointsLabel("readme"),
      }),
      metricBlock({
        name: commitsAvailable ? "Commit activity" : "Push activity",
        value: formatNumber(commitsAvailable ? metrics.commits_last_6_months : metrics.pushes_last_6_months),
        caption: commitsCaption,
        subnote: commitsSubnote,
        visual: activityTrack,
        points: pointsLabel("activity"),
      }),
      metricBlock({
        name: "Descriptions",
        value: formatPercent(metrics.description_coverage_pct),
        caption: descriptionCaption,
        subnote: descriptionSubnote,
        visual: descriptionTrack,
        points: pointsLabel("description"),
        modifier: "metric-primary--description",
      })
    );

    renderSecondary(metrics);
  }

  function renderSecondary(metrics) {
    els.secondaryMetrics.replaceChildren();

    const topLanguages = Array.isArray(metrics.top_languages)
      ? metrics.top_languages
          .slice(0, 4)
          .map((item) => item && item.language)
          .filter(Boolean)
      : [];
    const diversity = Number(metrics.language_diversity) || 0;
    const forked = Number(metrics.forked_repos) || 0;
    const age = Number(metrics.account_age_years);

    const rows = [
      [
        "Languages",
        formatNumber(diversity),
        topLanguages.length
          ? `${topLanguages.join(", ")} · ${pointsLabel("diversity")}`
          : `No primary language detected · ${pointsLabel("diversity")}`,
      ],
      [
        "Stars earned",
        formatNumber(metrics.stars_total),
        `Depth credit for stars and repo count · ${pointsLabel("project_depth")}`,
      ],
      [
        "Original repos",
        formatNumber(metrics.original_repos),
        `${formatNumber(forked)} ${forked === 1 ? "fork" : "forks"} excluded from scoring`,
      ],
      [
        "Account age",
        Number.isFinite(age) && age > 0 ? `${age.toFixed(1)} yr` : "—",
        "Time since the GitHub account was created",
      ],
    ];

    rows.forEach(([name, value, detail]) => {
      const row = el("tr");
      row.append(el("td", "", name), el("td", "metric-cell", value), el("td", "detail-cell", detail));
      els.secondaryMetrics.append(row);
    });
  }

  function renderAiReport(ai) {
    const available =
      ai &&
      ai.available === true &&
      Array.isArray(ai.strengths) &&
      Array.isArray(ai.gaps) &&
      Array.isArray(ai.edits) &&
      ai.strengths.length > 0 &&
      ai.gaps.length > 0 &&
      ai.edits.length > 0;

    if (available) {
      els.aiColumns.hidden = false;
      els.aiFallback.hidden = true;
      const aiScore = Number(ai.score);
      const scoreNote = Number.isFinite(aiScore)
        ? ` Gemini’s qualitative score: ${Math.round(aiScore)}/100.`
        : "";
      setText(
        els.aiSource,
        `Written by Gemini from the measurements above.${scoreNote} Only aggregate metrics are shared; your identity stays here.`
      );
      fillList(els.strengthsList, ai.strengths);
      fillList(els.weaknessesList, ai.gaps);
      fillList(els.recommendationsList, ai.edits);
      return;
    }

    const fallbackMessage =
      (ai && typeof ai.message === "string" && ai.message) ||
      "The AI review is currently unavailable. The quantitative measurements above are still complete.";

    els.aiColumns.hidden = true;
    els.aiFallback.hidden = false;
    setText(
      els.aiSource,
      "The AI review is unavailable for this profile. Every number above was still measured locally."
    );
    setText(els.aiFallbackMessage, fallbackMessage);
    els.strengthsList.replaceChildren();
    els.weaknessesList.replaceChildren();
    els.recommendationsList.replaceChildren();
  }

  function fillList(list, items) {
    list.replaceChildren();
    items.slice(0, 3).forEach((item) => {
      if (typeof item === "string" && item.trim()) {
        list.append(el("li", "", item.trim()));
      }
    });
  }

  function renderNotes(notes, notice) {
    const list = [];
    const seen = new Set();
    const add = (value) => {
      if (typeof value !== "string") return;
      const text = value.trim();
      if (!text || seen.has(text)) return;
      seen.add(text);
      list.push(text);
    };

    if (notice && typeof notice.message === "string") add(notice.message);
    if (Array.isArray(notes)) notes.forEach(add);

    const hasNotes = list.length > 0;
    const notesTab = els.tabs.find((tab) => tab.dataset.target === "notes");

    els.notesList.replaceChildren();
    els.notesSection.hidden = !hasNotes;
    if (notesTab) notesTab.disabled = !hasNotes;
    if (!hasNotes) return;

    list.forEach((note) => els.notesList.append(el("li", "", note)));
  }

  function renderGeneratedAt(fetchedAt) {
    const date = fetchedAt ? new Date(fetchedAt) : new Date();
    if (Number.isNaN(date.getTime())) {
      setText(els.generatedAt, "");
      return;
    }
    setText(
      els.generatedAt,
      `Measured ${date.toLocaleString("en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      })}`
    );
  }

  /* ---------- chart ---------- */

  function destroyChart() {
    if (state.chart) {
      state.chart.destroy();
      state.chart = null;
    }
  }

  function renderChart(distribution) {
    destroyChart();
    els.chartEmpty.hidden = true;
    els.chartWrap.hidden = false;
    els.legendList.replaceChildren();
    setText(els.legendNote, "");

    const items = Array.isArray(distribution)
      ? distribution.filter(
          (item) => item && item.language && Number(item.count) > 0
        )
      : [];

    if (items.length === 0) {
      els.chartWrap.hidden = true;
      els.chartEmpty.hidden = false;
      setText(
        els.chartEmpty,
        "No language data available for these repositories."
      );
      return;
    }

    const total = items.reduce((sum, item) => sum + (Number(item.count) || 0), 0);

    let slices = items.slice(0, 7);
    if (items.length > 7) {
      const rest = items.slice(7);
      const count = rest.reduce((sum, item) => sum + (Number(item.count) || 0), 0);
      slices = slices.concat({
        language: `Other (${rest.length} languages)`,
        count,
        pct: total > 0 ? (count / total) * 100 : 0,
        aggregate: true,
      });
    }

    slices.forEach((item, index) => {
      const row = el("li");
      const swatch = el("span", "legend-swatch");
      swatch.style.backgroundColor = CHART_COLORS[index % CHART_COLORS.length];
      row.append(
        swatch,
        el("span", "legend-language", item.language),
        el("span", "legend-count", formatNumber(item.count)),
        el("span", "legend-share", formatPercent(item.pct))
      );
      els.legendList.append(row);
    });

    const repoWord = total === 1 ? "repository" : "repositories";
    setText(
      els.legendNote,
      `${formatNumber(total)} original ${repoWord} with a primary language · share is repos ÷ ${formatNumber(total)}`
    );

    if (typeof window.Chart === "undefined") {
      els.chartWrap.hidden = true;
      els.chartEmpty.hidden = false;
      setText(
        els.chartEmpty,
        "The chart library could not load. The language manifest beside this message still lists every total."
      );
      return;
    }

    state.chart = new window.Chart(els.chartCanvas.getContext("2d"), {
      type: "pie",
      data: {
        labels: slices.map((item) => item.language),
        datasets: [
          {
            data: slices.map((item) => Number(item.count)),
            backgroundColor: slices.map(
              (_, index) => CHART_COLORS[index % CHART_COLORS.length]
            ),
            borderColor: "#fbfcf8",
            borderWidth: 2,
            hoverOffset: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: "#17211b",
            titleColor: "#f2f4ee",
            bodyColor: "#f2f4ee",
            borderColor: "#5e6b62",
            borderWidth: 1,
            padding: 10,
            displayColors: true,
            callbacks: {
              label(context) {
                const item = slices[context.dataIndex];
                if (!item) return "";
                const repos = Number(item.count) === 1 ? "repository" : "repositories";
                return ` ${item.language} · ${formatNumber(item.count)} ${repos} (${formatPercent(item.pct)})`;
              },
            },
          },
        },
      },
    });
  }

  /* ---------- report tabs ---------- */

  function setActiveTab(targetId) {
    els.tabs.forEach((tab) => {
      const isActive = tab.dataset.target === targetId;
      tab.classList.toggle("is-active", isActive);
      tab.setAttribute("aria-current", isActive ? "true" : "false");
    });
  }

  function handleTabClick(tab) {
    const target = document.getElementById(tab.dataset.target);
    if (!target || target.hidden) return;
    state.navLock = true;
    setActiveTab(tab.dataset.target);
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function visibleTabs() {
    return els.tabs.filter((tab) => {
      const section = document.getElementById(tab.dataset.target);
      return Boolean(section) && !section.hidden;
    });
  }

  function syncTabsToScroll() {
    if (els.reportView.hidden || els.reportContent.hidden) return;
    const tabs = visibleTabs();
    if (tabs.length === 0) return;

    const atBottom =
      window.innerHeight + window.scrollY >=
      document.documentElement.scrollHeight - 4;

    let current = "";
    if (atBottom) {
      current = tabs[tabs.length - 1].dataset.target;
    } else {
      tabs.forEach((tab) => {
        const section = document.getElementById(tab.dataset.target);
        if (section.getBoundingClientRect().top <= 180) {
          current = tab.dataset.target;
        }
      });
      if (!current) current = tabs[0].dataset.target;
    }
    setActiveTab(current);
  }

  function releaseNavLock() {
    if (!state.navLock) return;
    state.navLock = false;
    syncTabsToScroll();
  }

  /* ---------- init ---------- */

  function init() {
    els.form.addEventListener("submit", onSubmit);
    els.backBtn.addEventListener("click", goHome);
    els.errorHomeBtn.addEventListener("click", goHome);
    els.brandLink.addEventListener("click", (event) => {
      event.preventDefault();
      goHome();
    });
    els.retryBtn.addEventListener("click", () => {
      if (state.lastUsername) startAnalysis(state.lastUsername);
    });

    document.querySelectorAll(".example").forEach((button) => {
      button.addEventListener("click", () => {
        els.input.value = button.dataset.username || "";
        els.form.requestSubmit();
      });
    });

    els.tabs.forEach((tab) => {
      tab.addEventListener("click", () => handleTabClick(tab));
    });
    window.addEventListener("scroll", () => {
      if (!state.navLock) syncTabsToScroll();
    }, { passive: true });
    window.addEventListener("wheel", releaseNavLock, { passive: true });
    window.addEventListener("touchmove", releaseNavLock, { passive: true });
    window.addEventListener("keydown", (event) => {
      if (["ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End", " "].includes(event.key)) {
        releaseNavLock();
      }
    });

    window.addEventListener("hashchange", handleRoute);
    handleRoute();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
