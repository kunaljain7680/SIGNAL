(() => {
  "use strict";

  const config = window.SIGNAL_CONFIG || {};
  const API_BASE = String(config.apiBaseUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const state = {
    token: localStorage.getItem("signal.access_token") || "",
    user: null,
    technologies: [],
    signals: new Map(),
    recommendations: [],
    recommendationJob: null,
    history: [],
    skills: [],
    profile: null,
    category: "",
    page: "overview",
    operations: {ingestionRuns: [], ingestionFailures: [], recommendationJobs: []},
    authMode: "login",
    authPendingEmail: "",
    adminToken: "",
    selectedTechnology: null,
    exploreQuery: "",
    exploreResults: null,
    exploreSequence: 0
  };
  let exploreSearchTimer = null;

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));
  const initials = (value) => String(value || "S").trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase();
  const titleCase = (value) => String(value || "").toLowerCase().replace(/(^|[_\s-])([a-z])/g, (_, sep, letter) => " " + letter.toUpperCase()).trim();
  const scoreOf = (technologyId) => state.signals.get(technologyId) || null;
  const safeExternalUrl = (value) => {
    try {
      const parsed = new URL(String(value || ""));
      return parsed.protocol === "http:" || parsed.protocol === "https:"
        ? parsed.href
        : "";
    } catch {
      return "";
    }
  };
  const formatDate = (value) => value ? new Intl.DateTimeFormat(undefined, {month: "short", day: "numeric", year: "numeric"}).format(new Date(value)) : "—";
  const formatShortDate = (value) => value ? new Intl.DateTimeFormat(undefined, {month: "short", day: "numeric"}).format(new Date(value)) : "—";
  const formatRelativeAge = (value) => {
    if (!value) return "never";
    const elapsed = Math.max(0, Date.now() - new Date(value).getTime());
    const minutes = Math.floor(elapsed / 60000);
    if (minutes < 1) return "just now";
    if (minutes < 60) return minutes + "m ago";
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return hours + "h ago";
    return Math.floor(hours / 24) + "d ago";
  };
  const formatNumber = (value, digits = 0) => Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : "—";
  const showToast = (message, type = "") => {
    const region = $("#toast-region");
    const toast = document.createElement("div");
    toast.className = "toast " + type;
    toast.textContent = message;
    region.append(toast);
    window.setTimeout(() => toast.remove(), 3600);
  };
  const api = async (path, options = {}) => {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    if (state.token && !headers.has("Authorization")) headers.set("Authorization", "Bearer " + state.token);
    const response = await fetch(API_BASE + path, {...options, headers});
    const raw = await response.text();
    let data = null;
    if (raw) {
      try { data = JSON.parse(raw); } catch { data = raw; }
    }
    if (!response.ok) {
      const detail = data && typeof data === "object" ? data.detail : data;
      const error = new Error(typeof detail === "string" ? detail : ("Request failed (" + response.status + ")."));
      error.status = response.status;
      throw error;
    }
    return data;
  };

  function setApiState(ok, text) {
    const node = $("#api-status");
    node.classList.toggle("error", !ok);
    node.innerHTML = '<span class="pulse-dot"></span><span>' + escapeHtml(text) + "</span>";
  }

  function setHealthRows(rows) {
    const map = {hn: "health-hn", github: "health-github", jobs: "health-jobs"};
    for (const [type, id] of Object.entries(map)) {
      const source = rows.find(row => row.type === type);
      const node = $("#" + id);
      if (!source) {
        node.textContent = "Not configured";
        node.title = "This source is not configured.";
        node.className = "health-state";
      } else {
        const value = source.is_active ? source.health_status : "inactive";
        const lastSuccess = formatRelativeAge(source.last_successful_run_at);
        node.textContent = source.is_active
          ? titleCase(value) + " · " + (source.last_successful_run_at ? lastSuccess : "no success")
          : "Inactive";
        node.title = [
          "Last attempt: " + (source.last_run_at ? formatDate(source.last_run_at) : "never"),
          "Last successful run: " + (source.last_successful_run_at ? formatDate(source.last_successful_run_at) : "never"),
          "Next scheduled check: " + (source.next_run_at ? formatDate(source.next_run_at) : "not scheduled")
        ].join("\n");
        node.className = "health-state " + (value === "healthy" ? "healthy" : value === "down" ? "down" : "");
      }
    }
    const active = rows.filter(row => row.is_active);
    const healthy = active.filter(row => row.health_status === "healthy").length;
    const latestSuccess = active
      .map(row => row.last_successful_run_at)
      .filter(Boolean)
      .sort((a, b) => new Date(b).getTime() - new Date(a).getTime())[0];
    const nextRun = active
      .map(row => row.next_run_at)
      .filter(value => value && new Date(value).getTime() > Date.now())
      .sort((a, b) => new Date(a).getTime() - new Date(b).getTime())[0];
    const summary = active.length
      ? healthy + " of " + active.length + " active sources healthy"
      : "No active sources configured";
    const freshness = latestSuccess ? " · success " + formatRelativeAge(latestSuccess) : " · no successful ingestion yet";
    const schedule = nextRun
      ? " · next check " + new Intl.DateTimeFormat(undefined, {hour: "numeric", minute: "2-digit"}).format(new Date(nextRun))
      : "";
    $("#health-foot").textContent = summary + freshness + schedule;
  }

  async function loadHealth() {
    try {
      const health = await api("/health");
      setApiState(true, "API connected");
      try {
        const rows = await api("/sources/health");
        setHealthRows(rows || []);
      } catch {
        $("#health-foot").textContent = "Source status unavailable";
      }
      return health;
    } catch (error) {
      setApiState(false, "API unavailable");
      $("#health-foot").textContent = "Start the backend API to connect";
      throw error;
    }
  }

  async function loadCatalogue() {
    const technologies = await api("/technologies/");
    state.technologies = Array.isArray(technologies) ? technologies : [];
    const settled = await Promise.allSettled(
      state.technologies.map(technology =>
        api("/technologies/" + encodeURIComponent(technology.id) + "/signal")
      )
    );
    state.signals.clear();
    settled.forEach((result, index) => {
      if (result.status === "fulfilled") state.signals.set(state.technologies[index].id, result.value);
    });
    populateDomainFilter();
    populateSkillSelector();
    return state.technologies;
  }

  async function loadPersonalData() {
    if (!state.token) {
      state.user = null;
      state.profile = null;
      state.skills = [];
      state.recommendations = [];
      state.recommendationJob = null;
      state.history = [];
      updateAccount();
      return;
    }
    const entries = await Promise.allSettled([
      api("/me/profile"),
      api("/me/skills"),
      api("/recommendations/?limit=100"),
      api("/recommendations/history?limit=50"),
      api("/recommendations/jobs/latest")
    ]);
    const unauthorized = entries.find(entry => entry.status === "rejected" && entry.reason?.status === 401);
    if (unauthorized) {
      clearSession();
      showToast("Your session expired. Please sign in again.", "error");
      return;
    }
    const [profile, skills, recommendations, history, recommendationJob] = entries;
    if (profile.status === "fulfilled") state.profile = profile.value;
    if (skills.status === "fulfilled") state.skills = Array.isArray(skills.value) ? skills.value : [];
    if (recommendations.status === "fulfilled") state.recommendations = Array.isArray(recommendations.value) ? recommendations.value : [];
    if (history.status === "fulfilled") state.history = Array.isArray(history.value) ? history.value : [];
    if (recommendationJob.status === "fulfilled") state.recommendationJob = recommendationJob.value || null;
    const failed = entries.find(entry => entry.status === "rejected");
    updateAccount();
    if (failed) showToast(failed.reason?.message || "Some personal data could not be loaded.", "error");
  }

  async function refreshAll() {
    $("#refresh-button").classList.add("spinning");
    try {
      await loadHealth();
      await loadCatalogue();
      await loadPersonalData();
      renderAll();
      showToast("SIGNAL data refreshed.");
    } catch (error) {
      showToast(error.message || "Unable to connect to SIGNAL API.", "error");
    } finally {
      $("#refresh-button").classList.remove("spinning");
    }
  }

  function updateAccount() {
    const name = state.user?.display_name || state.user?.email || "Guest session";
    $("#account-name").textContent = name;
    $("#account-subtitle").textContent = state.user?.email || "Sign in to personalize";
    $("#user-avatar").textContent = initials(name);
    $("#top-login-button").textContent = state.user ? "Sign out ↗" : "Sign in ↗";
    $("#recommendation-count").textContent = state.recommendations.length || "—";
    $("#greeting-title").innerHTML = state.user
      ? "Welcome back, " + escapeHtml(state.user.display_name || "there") + ".<br><em>Stay ahead of the curve.</em>"
      : "See the signal.<br><em>Skip the noise.</em>";
  }

  function goToPage(page) {
    if (!$("#page-" + page)) return;
    state.page = page;
    $$(".page").forEach(node => node.classList.toggle("active", node.id === "page-" + page));
    $$(".nav-item").forEach(node => node.classList.toggle("active", node.dataset.page === page));
    $("#page-breadcrumb").textContent = ({
      overview: "Overview", explore: "Explore signals", recommendations: "My recommendations",
      profile: "Career profile", activity: "Activity & history", review: "Candidate review",
      operations: "Operations"
    })[page] || "Workspace";
    $("#sidebar").classList.remove("open");
    if (page === "recommendations") renderRecommendations();
    if (page === "profile") renderProfile();
    if (page === "activity") renderActivity();
    if (page === "explore") renderExplore();
    if (page === "operations") renderOperations();
  }

  function sortedSignals() {
    return state.technologies.map(technology => ({
      technology,
      signal: scoreOf(technology.id)
    })).filter(item => item.signal)
      .sort((a, b) => Number(b.signal.final_score || 0) - Number(a.signal.final_score || 0));
  }

  function confidenceOf(signal) {
    if (!signal) return null;
    const value = signal.confidence ?? signal.component_scores?.confidence ?? signal.raw_features?.confidence;
    return value == null ? null : Number(value);
  }

  function renderOverview() {
    const ranked = sortedSignals();
    const strongest = ranked[0];
    $("#metric-strongest").textContent = strongest ? strongest.technology.canonical_name : "—";
    $("#metric-strongest-score").textContent = strongest ? formatNumber(strongest.signal.final_score) + " / 100 signal" : "No signal snapshots yet";
    $("#metric-tracked").textContent = state.technologies.length || "—";
    const learn = state.recommendations.filter(item => item.category === "LEARN_NOW");
    $("#metric-learn").textContent = state.token ? learn.length : "—";
    $("#metric-learn-note").textContent = state.token ? "Matched against your profile" : "Sign in for personalized results";
    const confidences = ranked.map(item => confidenceOf(item.signal)).filter(value => value != null);
    $("#metric-confidence").textContent = confidences.length
      ? Math.round(confidences.reduce((a, b) => a + b, 0) / confidences.length * 100) + "%"
      : "—";

    const bars = ranked.slice(0, 6);
    $("#signal-bars").innerHTML = bars.length ? bars.map(({technology, signal}) => {
      const score = Math.max(0, Math.min(100, Number(signal.final_score || 0)));
      return '<div class="signal-bar-row" data-technology="' + escapeHtml(technology.id) + '">' +
        '<span class="bar-label">' + escapeHtml(technology.canonical_name) + '</span>' +
        '<span class="bar-track"><i class="bar-fill" style="width:' + score + '%"></i></span>' +
        '<span class="bar-score">' + Math.round(score) + "</span></div>";
    }).join("") : '<div class="empty-inline">No signal snapshots are stored yet. Run the analysis pipeline after ingestion.</div>';
    const latestWindow = bars[0]?.signal?.window_end;
    $("#signal-window").textContent = latestWindow ? "Latest window ending " + formatDate(latestWindow) : "Awaiting first signal_v1 snapshot";
    $("#focus-list").innerHTML = state.token ? renderFocusList() :
      '<div class="empty-state compact-empty"><span class="empty-orb">✳</span><strong>Make the radar yours</strong><p>Sign in and add your domains and skills to see personalized recommendations.</p><button class="button button-primary small" id="focus-signin">Set up profile <span>→</span></button></div>';
    $("#recent-list").innerHTML = bars.slice(0, 3).map(({technology, signal}) =>
      '<article class="recent-card" data-technology="' + escapeHtml(technology.id) + '">' +
      '<span class="tech-monogram">' + escapeHtml(initials(technology.canonical_name)) + '</span>' +
      '<div class="recent-card-copy"><strong>' + escapeHtml(technology.canonical_name) + '</strong>' +
      '<p>' + escapeHtml((technology.description || technology.domain_tags?.join(" · ") || "Tracked technology").slice(0, 92)) + '</p></div>' +
      '<span class="recent-score">' + Math.round(Number(signal.final_score || 0)) + "</span></article>"
    ).join("") || '<div class="empty-inline">No signal data is available.</div>';
  }

  function renderFocusList() {
    const items = [...state.recommendations].sort((a, b) =>
      (b.category === "LEARN_NOW") - (a.category === "LEARN_NOW") ||
      Number(b.relevance_score || 0) - Number(a.relevance_score || 0)
    ).slice(0, 4);
    if (!items.length) return '<div class="empty-state compact-empty"><span class="empty-orb">✳</span><strong>No saved recommendations yet</strong><p>Run recommendation generation after saving your profile and computing signal snapshots.</p><button class="button button-secondary small" data-page="profile">Review profile <span>→</span></button></div>';
    return items.map(item =>
      '<div class="focus-item" data-technology="' + escapeHtml(item.technology_id) + '">' +
      '<span class="tech-monogram">' + escapeHtml(initials(item.canonical_name)) + '</span>' +
      '<span><strong>' + escapeHtml(item.canonical_name) + '</strong><small>' + escapeHtml(titleCase(item.category)) + " · " + Math.round(Number(item.relevance_score || 0)) + " relevance</small></span>" +
      '<span class="focus-score">' + Math.round(Number(item.signal_score || 0)) + "</span></div>"
    ).join("");
  }

  function populateDomainFilter() {
    const domains = [...new Set(state.technologies.flatMap(item => item.domain_tags || []))]
      .sort((a, b) => a.localeCompare(b));
    const select = $("#domain-filter");
    const current = select.value;
    select.innerHTML = '<option value="">All domains</option>' + domains.map(domain =>
      '<option value="' + escapeHtml(domain) + '">' + escapeHtml(titleCase(domain)) + "</option>"
    ).join("");
    select.value = domains.includes(current) ? current : "";
  }

  function populateSkillSelector() {
    const select = $("#skill-technology-select");
    if (!select) return;
    select.innerHTML = '<option value="">Choose a technology…</option>' + state.technologies.map(item =>
      '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.canonical_name) + "</option>"
    ).join("");
  }

  function renderExplore() {
    const rawQuery = ($("#technology-search").value || "").trim();
    const query = rawQuery.toLowerCase();
    const domain = $("#domain-filter").value;
    const sort = $("#signal-sort").value;

    if (query && query.length < 2) {
      $("#explore-result-count").textContent = "TYPE AT LEAST 2 CHARACTERS";
      $("#technology-grid").innerHTML = '<div class="empty-inline">Type at least two characters to search the catalogue.</div>';
      return;
    }
    if (query && (state.exploreQuery !== query || state.exploreResults === null)) {
      $("#explore-result-count").textContent = "SEARCHING CATALOGUE…";
      $("#technology-grid").innerHTML = '<div class="empty-inline">Searching names, aliases and possible spelling matches…</div>';
      return;
    }

    const catalogue = query ? (state.exploreResults || []) : state.technologies;
    let items = catalogue.filter(technology =>
      !domain || (technology.domain_tags || []).includes(domain)
    ).map(technology => ({technology, signal: scoreOf(technology.id)}));
    items.sort((a, b) => {
      if (sort === "name") return a.technology.canonical_name.localeCompare(b.technology.canonical_name);
      if (sort === "confidence") return Number(confidenceOf(b.signal) || 0) - Number(confidenceOf(a.signal) || 0);
      return Number(b.signal?.final_score || 0) - Number(a.signal?.final_score || 0);
    });
    $("#explore-result-count").textContent = items.length + " TECHNOLOGIES";
    if (!items.length) {
      const safeQuery = escapeHtml(rawQuery);
      const requestAction = state.token
        ? '<button class="button button-secondary small" data-request-technology="' + safeQuery + '">Ask SIGNAL to review this technology</button>'
        : '<button class="button button-secondary small" id="request-technology-signin">Sign in to request this technology</button>';
      $("#technology-grid").innerHTML =
        '<div class="empty-state compact-empty"><strong>“' + safeQuery + '” is not in the tracked catalogue yet.</strong>' +
        '<p>Submit a request for AI classification. New technologies and aliases still go through human review before becoming canonical.</p>' +
        requestAction + '</div>';
      return;
    }
    $("#technology-grid").innerHTML = items.map(({technology, signal}) => {
      const score = signal ? Math.round(Number(signal.final_score || 0)) : null;
      const conf = confidenceOf(signal);
      const matchLabel = technology.match_type === "fuzzy"
        ? "Possible spelling match · " + Math.round(Number(technology.similarity || 0) * 100) + "%"
        : technology.match_type === "exact_alias" ? "Alias match" : "Exact match";
      return '<article class="technology-card" data-technology="' + escapeHtml(technology.id) + '">' +
        '<div class="tech-card-top"><span class="tech-monogram">' + escapeHtml(initials(technology.canonical_name)) + '</span>' +
        (score == null ? '<span class="score-pill">NO SNAPSHOT</span>' : '<span class="score-pill">' + score + " SIGNAL</span>") + "</div>" +
        '<h3>' + escapeHtml(technology.canonical_name) + '</h3>' +
        '<p>' + escapeHtml(technology.description || "Tracked technology in the SIGNAL catalogue.") + '</p>' +
        '<div class="tag-row">' + (technology.domain_tags || []).slice(0, 3).map(tag => '<span class="tag">' + escapeHtml(tag) + "</span>").join("") + "</div>" +
        '<div class="tech-card-foot"><span>' + (query ? escapeHtml(matchLabel) : (conf == null ? "Confidence unavailable" : '<i class="confidence-dot"></i>' + Math.round(conf * 100) + "% confidence")) + '</span><span>Inspect ↗</span></div>' +
      "</article>";
    }).join("");
  }

  function scheduleTechnologySearch() {
    const query = ($("#technology-search").value || "").trim();
    const normalizedQuery = query.toLowerCase();
    state.exploreQuery = normalizedQuery;
    state.exploreResults = normalizedQuery ? null : null;
    state.exploreSequence += 1;
    const sequence = state.exploreSequence;
    window.clearTimeout(exploreSearchTimer);
    if (!normalizedQuery) {
      renderExplore();
      return;
    }
    renderExplore();
    if (normalizedQuery.length < 2) return;
    exploreSearchTimer = window.setTimeout(async () => {
      try {
        const results = await api(
          "/technologies/search?q=" + encodeURIComponent(query) + "&limit=50"
        );
        if (sequence !== state.exploreSequence) return;
        state.exploreResults = Array.isArray(results) ? results : [];
        renderExplore();
      } catch (error) {
        if (sequence !== state.exploreSequence) return;
        state.exploreResults = [];
        renderExplore();
        showToast(error.message || "Technology search failed.", "error");
      }
    }, 250);
  }

  async function requestTechnology(mentionText) {
    if (!state.token) return showAuth("login");
    try {
      const candidate = await api("/technology-candidates/request", {
        method: "POST",
        body: JSON.stringify({
          mention_text: mentionText,
          context: "Requested by a signed-in user from the SIGNAL technology catalogue."
        })
      });
      const unclassified = Number(candidate.confidence || 0) === 0 &&
        String(candidate.reasoning || "").startsWith("Unclassified user request:");
      const statusText = candidate.status === "approved"
        ? "This request has already been reviewed and approved."
        : candidate.status === "rejected"
          ? "This technology request was previously rejected."
          : unclassified
            ? "Your request is saved in the review queue. AI classification did not complete, so no catalogue entry was created. An administrator must verify it before it appears in Explore."
            : "AI classification completed and the request is in the human-review queue. It becomes searchable only after approval.";
      const requestStatus = $("#technology-request-status");
      requestStatus.textContent = statusText;
      requestStatus.classList.remove("hidden");
      showToast(candidate.status === "pending" ? "Technology request saved for review." : statusText);
    } catch (error) {
      showToast(error.message || "Technology request could not be submitted.", "error");
    }
  }

  function categoryClass(category) {
    return category === "LEARN_NOW" ? "learn" : category === "WATCH" ? "watch" : category === "HYPE_RISK" ? "hype" : "later";
  }

  function renderRecommendations() {
    const filtered = state.category
      ? state.recommendations.filter(item => item.category === state.category)
      : state.recommendations;
    ["", "LEARN_NOW", "WATCH", "LATER", "HYPE_RISK"].forEach((category, index) => {
      const count = category ? state.recommendations.filter(item => item.category === category).length : state.recommendations.length;
      const id = ["tab-all", "tab-learn", "tab-watch", "tab-later", "tab-hype"][index];
      $("#" + id).textContent = count;
    });
    $$(".filter-tab").forEach(tab => tab.classList.toggle("active", tab.dataset.category === state.category));
    const job = state.recommendationJob;
    const statusNode = $("#recommendation-status");
    if (statusNode) {
      if (!state.token) {
        statusNode.textContent = "";
        statusNode.classList.add("hidden");
      } else if (job && ["PENDING", "RUNNING", "RETRYING", "REASONING_DONE", "PUBLISHING"].includes(job.status)) {
        statusNode.textContent = "Updating your recommendations · " + titleCase(job.current_step || job.status) + "…";
        statusNode.classList.remove("hidden");
      } else if (job && ["FAILED", "DEAD_LETTER"].includes(job.status)) {
        statusNode.textContent = "The latest refresh did not complete. Your previously saved recommendations remain available.";
        statusNode.classList.remove("hidden");
      } else if (job?.status === "COMPLETED" && state.recommendations.length) {
        statusNode.textContent = "Last updated " + formatDate(job.completed_at || job.updated_at);
        statusNode.classList.remove("hidden");
      } else {
        statusNode.textContent = "";
        statusNode.classList.add("hidden");
      }
    }
    if (!state.token) {
      $("#recommendation-list").innerHTML = '<div class="auth-empty"><span class="empty-orb">✳</span><h3>Your personalized radar starts with you.</h3><p>Sign in to save your career goal, domains and skills.</p><button class="button button-primary" id="recommendation-signin">Sign in / create account <span>→</span></button></div>';
      return;
    }
    $("#recommendation-list").innerHTML = filtered.length ? filtered.map(item =>
      '<article class="recommendation-card">' +
      '<div class="recommendation-card-top"><span class="tech-monogram">' + escapeHtml(initials(item.canonical_name)) + '</span>' +
      '<div class="recommendation-card-title"><h3>' + escapeHtml(item.canonical_name) + '</h3><small>' + escapeHtml((item.domain_tags || []).join(" · ")) + '</small></div>' +
      '<span class="category-badge ' + categoryClass(item.category) + '">' + escapeHtml(titleCase(item.category)) + "</span>" +
      (item.stale ? '<span class="stale-badge" title="A newer signal snapshot exists or the evidence is older than seven days.">STALE</span>' : "") +
      "</div>" +
      '<div class="recommendation-scores">' +
      '<div class="score-mini"><small>SIGNAL</small><strong>' + Math.round(Number(item.signal_score || 0)) + "</strong></div>" +
      '<div class="score-mini"><small>RELEVANCE</small><strong>' + Math.round(Number(item.relevance_score || 0)) + "</strong></div>" +
      '<div class="score-mini"><small>CONFIDENCE</small><strong>' + Math.round(Number(item.confidence || 0) * 100) + "%</strong></div></div>" +
      '<div class="recommendation-reason">' + escapeHtml(item.reasoning_text || "Deterministic recommendation explanation is not available yet.") + "</div>" +
      '<div class="recommendation-actions">' +
      '<button class="action-button primary" data-open-tech="' + escapeHtml(item.technology_id) + '">View evidence</button>' +
      '<button class="action-button" data-feedback="' + escapeHtml(item.technology_id) + '">Rate</button>' +
      '<button class="action-button" data-telemetry="marked_learning" data-tech="' + escapeHtml(item.technology_id) + '">Mark learning</button>' +
      '<button class="action-button" data-telemetry="completed_learning" data-tech="' + escapeHtml(item.technology_id) + '">Complete learning</button>' +
      '<button class="action-button" data-telemetry="ignored" data-tech="' + escapeHtml(item.technology_id) + '">Ignore</button>' +
      "</div></article>"
    ).join("") : '<div class="empty-inline">' +
      (job && ["PENDING", "RUNNING", "RETRYING", "REASONING_DONE", "PUBLISHING"].includes(job.status)
        ? "Your latest profile changes are being processed. Recommendations will appear here when the job completes."
        : "No recommendations are available in this category yet.") +
      "</div>";
    $("#history-preview").innerHTML = state.history.slice(0, 4).map(renderHistoryRow).join("") || '<div class="empty-inline">No category changes recorded yet.</div>';
  }

  function renderHistoryRow(item) {
    return '<div class="history-row"><strong>' + escapeHtml(item.canonical_name) + '</strong><span>' +
      escapeHtml(item.previous_category ? titleCase(item.previous_category) : "New") + " → " +
      escapeHtml(titleCase(item.new_category)) + '</span><time>' + escapeHtml(formatShortDate(item.changed_at)) + "</time></div>";
  }

  async function renderProfile() {
    const gate = $("#profile-auth-gate");
    const content = $("#profile-content");
    gate.classList.toggle("hidden", !!state.token);
    content.classList.toggle("hidden", !state.token);
    if (!state.token) return;
    if (!state.profile) await loadPersonalData();
    if (!state.profile) return;
    $("#career-goal").value = state.profile.career_goal || "";
    $("#experience-level").value = state.profile.experience_level || "junior";
    $("#target-domains").value = (state.profile.target_domains || []).join(", ");
    $("#interests").value = (state.profile.interests || []).join(", ");
    renderSkills();
  }

  function renderSkills() {
    $("#skills-list").innerHTML = state.skills.length ? state.skills.map(skill =>
      '<div class="skill-row"><span class="tech-monogram">' + escapeHtml(initials(skill.canonical_name)) + '</span>' +
      '<strong>' + escapeHtml(skill.canonical_name) + '</strong>' +
      '<select data-skill-status="' + escapeHtml(skill.technology_id) + '">' +
      '<option value="current"' + (skill.status === "current" ? " selected" : "") + '>Current</option>' +
      '<option value="pending"' + (skill.status === "pending" ? " selected" : "") + '>Learning</option></select>' +
      '<button class="delete-skill" data-delete-skill="' + escapeHtml(skill.technology_id) + '" aria-label="Remove skill">×</button></div>'
    ).join("") : '<div class="empty-inline">Add technologies you already know or are learning.</div>';
  }

  async function renderActivity() {
    const gate = $("#activity-auth-gate");
    const content = $("#activity-content");
    gate.classList.toggle("hidden", !!state.token);
    content.classList.toggle("hidden", !state.token);
    if (!state.token) return;
    if (!state.history.length) await loadPersonalData();
    $("#full-history").innerHTML = state.history.length ? state.history.map(item =>
      '<div class="timeline-item"><span class="timeline-rail"><i class="timeline-node"></i></span><div class="timeline-copy"><strong>' +
      escapeHtml(item.canonical_name) + " · " + escapeHtml(titleCase(item.new_category)) +
      '</strong><p>' + (item.previous_category ? escapeHtml(titleCase(item.previous_category)) + " → " : "First recommendation → ") + escapeHtml(titleCase(item.new_category)) +
      '</p><time>' + escapeHtml(formatDate(item.changed_at)) + "</time></div></div>"
    ).join("") : '<div class="empty-inline">No recommendation category changes yet.</div>';
  }

  function showAuth(mode = "login") {
    setAuthMode(mode);
    $("#auth-modal").classList.remove("hidden");
    $("#auth-message").textContent = "";
    $("#auth-email").focus();
  }
  function closeModals() {
    $$(".modal-backdrop").forEach(modal => modal.classList.add("hidden"));
  }
  function setAuthMode(mode) {
    state.authMode = mode;
    const isLogin = mode === "login";
    const isRegister = mode === "register";
    const isVerify = mode === "verify_email";
    const isForgot = mode === "forgot_password";
    const isReset = mode === "reset_password";
    const isPasswordMode = isLogin || isRegister || isReset;
    $$("[data-auth-mode]").forEach(button => {
      button.classList.toggle("active", button.dataset.authMode === mode);
      button.disabled = !(isLogin || isRegister);
    });
    $(".auth-switch").classList.toggle("hidden", !(isLogin || isRegister));
    $("#auth-title").innerHTML = ({
      login: "Make the signal <em>personal.</em>",
      register: "Start with your <em>signal.</em>",
      verify_email: "Verify your <em>email.</em>",
      forgot_password: "Recover your <em>account.</em>",
      reset_password: "Choose a new <em>password.</em>"
    })[mode] || "Make the signal <em>personal.</em>";
    $("#auth-submit").textContent = ({
      login: "Sign in",
      register: "Create account",
      verify_email: "Verify email",
      forgot_password: "Send reset code",
      reset_password: "Reset password"
    })[mode] || "Continue";
    $("#auth-password").autocomplete = isRegister || isReset ? "new-password" : "current-password";
    $("#auth-password-field").classList.toggle("hidden", !isPasswordMode);
    $("#auth-password").required = isPasswordMode;
    $("#auth-password").minLength = isRegister || isReset ? 12 : 1;
    $("#auth-password-label").textContent = isReset ? "NEW PASSWORD" : "PASSWORD";
    $("#auth-code-field").classList.toggle("hidden", !(isVerify || isReset));
    $("#auth-code").required = isVerify || isReset;
    $("#auth-email").required = true;
    if (isVerify || isReset) $("#auth-email").value = state.authPendingEmail || $("#auth-email").value;
    $("#auth-display-name-field").classList.toggle("hidden", !isRegister);
    $("#auth-display-name").required = isRegister;
    $("#auth-display-name").disabled = !isRegister;
    $("#auth-forgot-link").classList.toggle("hidden", !isLogin);
    $("#auth-resend-code").classList.toggle("hidden", !(isVerify || isReset));
    $("#auth-resend-code").textContent = isReset ? "Request another reset code" : "Resend verification code";
    $("#auth-back-login").classList.toggle("hidden", isLogin || isRegister);
    $("#auth-password-hint").textContent = isRegister || isReset
      ? "Use 12+ characters with uppercase, lowercase and a number."
      : isVerify
        ? "Enter the six-digit code sent to your email. It expires in 10 minutes."
        : isForgot
          ? "Enter the email address associated with your account."
          : "Use your account password to continue.";
    $("#auth-email").readOnly = isVerify || isReset;
  }
  function clearSession() {
    state.token = "";
    state.user = null;
    localStorage.removeItem("signal.access_token");
    updateAccount();
    loadPersonalData().then(renderAll);
  }

  async function submitAuth(event) {
    event.preventDefault();
    const message = $("#auth-message");
    message.textContent = "";
    const email = $("#auth-email").value.trim();
    const password = $("#auth-password").value;
    const code = $("#auth-code").value.trim();
    const mode = state.authMode;
    const submit = $("#auth-submit");
    submit.disabled = true;
    submit.textContent = "Connecting…";
    try {
      if (mode === "register") {
        await api("/auth/register", {
          method: "POST",
          body: JSON.stringify({
            email,
            display_name: $("#auth-display-name").value.trim(),
            password
          })
        });
        state.authPendingEmail = email;
        $("#auth-code").value = "";
        setAuthMode("verify_email");
        message.textContent = "Account created. Check your inbox for the six-digit verification code.";
        return;
      }
      if (mode === "verify_email") {
        const response = await api("/auth/verify-email", {
          method: "POST",
          body: JSON.stringify({email: state.authPendingEmail || email, code})
        });
        state.token = response.access_token;
        state.user = response.user;
        localStorage.setItem("signal.access_token", state.token);
        closeModals();
        await loadPersonalData();
        await ensureRecommendations();
        renderAll();
        showToast("Email verified. Welcome to SIGNAL, " + (state.user.display_name || "there") + ".");
        return;
      }
      if (mode === "forgot_password") {
        await api("/auth/password-reset/request", {
          method: "POST",
          body: JSON.stringify({email})
        });
        state.authPendingEmail = email;
        $("#auth-code").value = "";
        setAuthMode("reset_password");
        message.textContent = "If the account is eligible, a reset code has been sent. Check your inbox.";
        return;
      }
      if (mode === "reset_password") {
        const result = await api("/auth/password-reset/confirm", {
          method: "POST",
          body: JSON.stringify({
            email: state.authPendingEmail || email,
            code,
            new_password: password
          })
        });
        setAuthMode("login");
        $("#auth-password").value = "";
        $("#auth-code").value = "";
        message.textContent = result.message || "Password updated. Sign in again.";
        return;
      }
      const response = await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({email, password})
      });
      state.token = response.access_token;
      state.user = response.user;
      state.authPendingEmail = email;
      localStorage.setItem("signal.access_token", state.token);
      closeModals();
      await loadPersonalData();
      await ensureRecommendations();
      renderAll();
      showToast("Signed in. Welcome back, " + (state.user.display_name || "there") + ".");
    } catch (error) {
      if (mode === "login" && error.status === 403 && /verify your email/i.test(error.message)) {
        state.authPendingEmail = email;
        setAuthMode("verify_email");
        message.textContent = "This account still needs email verification. Enter the code from your inbox or request a new one.";
      } else {
        message.textContent = error.message;
      }
    } finally {
      submit.disabled = false;
      setAuthMode(state.authMode);
    }
  }

  async function resendVerificationCode() {
    const message = $("#auth-message");
    message.textContent = "";
    const email = state.authPendingEmail || $("#auth-email").value.trim();
    const isReset = state.authMode === "reset_password";
    try {
      await api(isReset ? "/auth/password-reset/request" : "/auth/resend-verification", {
        method: "POST",
        body: JSON.stringify({email})
      });
      message.textContent = isReset
        ? "If the account is eligible, another reset code may be sent. Requests are limited to one per minute."
        : "If the account needs verification, a code may be sent. Requests are limited to one per minute.";
    } catch (error) {
      message.textContent = error.message;
    }
  }

  async function watchRecommendationJob() {
    if (!state.token) return;
    for (let attempt = 0; attempt < 60; attempt += 1) {
      await new Promise(resolve => window.setTimeout(resolve, 1000));
      try {
        const [job, recommendations, history] = await Promise.all([
          api("/recommendations/jobs/latest"),
          api("/recommendations/?limit=100"),
          api("/recommendations/history?limit=50")
        ]);
        state.recommendationJob = job || null;
        state.recommendations = recommendations || [];
        state.history = history || [];
        renderRecommendations();
        renderOverview();
        if (!job || ["COMPLETED", "FAILED", "DEAD_LETTER"].includes(job.status)) {
          if (job?.status === "COMPLETED") showToast("Your recommendations are up to date.");
          if (job && ["FAILED", "DEAD_LETTER"].includes(job.status)) {
            showToast("Recommendation refresh failed. Your previous results are still available.", "error");
          }
          return;
        }
      } catch (error) {
        showToast(error.message || "Unable to check recommendation status.", "error");
        return;
      }
    }
    const statusNode = $("#recommendation-status");
    if (statusNode) {
      statusNode.textContent = "Recommendation generation is still running. Your last saved results remain available.";
      statusNode.classList.remove("hidden");
    }
  }

  async function ensureRecommendations() {
    if (!state.token) return;
    const today = new Date().toISOString().slice(0, 10);
    const job = state.recommendationJob;
    const needsRun = !job || job.recommendation_date !== today ||
      ["PENDING", "FAILED", "DEAD_LETTER"].includes(job.status);
    if (needsRun) {
      try {
        state.recommendationJob = await api("/recommendations/refresh", {method: "POST"});
        renderRecommendations();
      } catch (error) {
        showToast(error.message || "Could not queue recommendation generation.", "error");
        return;
      }
    }
    if (state.recommendationJob &&
        ["PENDING", "RUNNING", "RETRYING", "REASONING_DONE", "PUBLISHING"].includes(state.recommendationJob.status)) {
      void watchRecommendationJob();
    }
  }

  async function refreshRecommendations() {
    if (!state.token) return showAuth("login");
    const button = $("#recommendation-refresh");
    if (button) button.disabled = true;
    try {
      state.recommendationJob = await api("/recommendations/refresh", {method: "POST"});
      renderRecommendations();
      showToast("Recommendation refresh queued. Your saved results remain available.");
      void watchRecommendationJob();
    } catch (error) {
      showToast(error.message || "Could not queue recommendation refresh.", "error");
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function saveProfile(event) {
    event.preventDefault();
    const payload = {
      career_goal: $("#career-goal").value.trim() || null,
      experience_level: $("#experience-level").value,
      target_domains: $("#target-domains").value.split(",").map(x => x.trim()).filter(Boolean),
      interests: $("#interests").value.split(",").map(x => x.trim()).filter(Boolean)
    };
    try {
      state.profile = await api("/me/profile", {method: "PATCH", body: JSON.stringify(payload)});
      $("#profile-save-status").textContent = "Saved. Updating recommendations…";
      await loadPersonalData();
      renderAll();
      showToast("Profile saved. SIGNAL is updating your recommendations.");
      void watchRecommendationJob();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function addSkill() {
    const technologyId = $("#skill-technology-select").value;
    if (!technologyId) return showToast("Choose a technology first.", "error");
    try {
      await api("/me/skills", {method: "POST", body: JSON.stringify({
        technology_id: technologyId,
        status: $("#skill-status-select").value
      })});
      await loadPersonalData();
      renderSkills();
      renderRecommendations();
      showToast("Skill saved. SIGNAL is updating your recommendations.");
      void watchRecommendationJob();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function updateSkill(technologyId, status) {
    try {
      await api("/me/skills/" + encodeURIComponent(technologyId), {
        method: "PATCH",
        body: JSON.stringify({status})
      });
      await loadPersonalData();
      renderSkills();
      renderRecommendations();
      showToast("Skill updated. SIGNAL is updating your recommendations.");
      void watchRecommendationJob();
    } catch (error) {
      showToast(error.message, "error");
      renderSkills();
    }
  }

  async function deleteSkill(technologyId) {
    try {
      await api("/me/skills/" + encodeURIComponent(technologyId), {method: "DELETE"});
      await loadPersonalData();
      renderSkills();
      renderRecommendations();
      showToast("Skill removed. SIGNAL is updating your recommendations.");
      void watchRecommendationJob();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function submitTelemetry(technologyId, eventType) {
    if (!state.token) return showAuth("login");
    try {
      await api("/me/telemetry", {
        method: "POST",
        body: JSON.stringify({technology_id: technologyId, event_type: eventType})
      });
      if (eventType === "marked_learning" || eventType === "completed_learning") {
        await loadPersonalData();
        renderSkills();
        renderRecommendations();
        showToast("Skill updated. SIGNAL is refreshing your recommendations; domain affinity updates in the next batch.");
        void watchRecommendationJob();
      } else {
        showToast("Action recorded. Domain affinity updates in the next batch.");
        if (state.page === "recommendations") {
          await loadPersonalData();
          renderRecommendations();
        }
      }
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function submitRating(recommendationId, rating) {
    try {
      await api("/me/feedback", {
        method: "POST",
        body: JSON.stringify({recommendation_id: recommendationId, rating})
      });
      showToast("Rating saved. It will inform future affinity recomputation.");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function openTechnology(technologyId) {
    const technology = state.technologies.find(item => item.id === technologyId);
    if (!technology) return;
    state.selectedTechnology = technology;
    $("#technology-modal").classList.remove("hidden");
    $("#technology-detail").innerHTML = '<div class="empty-inline">Loading signal and evidence…</div>';
    if (state.token) {
      api("/me/telemetry", {
        method: "POST",
        body: JSON.stringify({technology_id: technologyId, event_type: "viewed"})
      }).catch(() => {});
    }
    const [signalResult, evidenceResult] = await Promise.allSettled([
      api("/technologies/" + encodeURIComponent(technologyId) + "/signal"),
      api("/technologies/" + encodeURIComponent(technologyId) + "/evidence?limit=20")
    ]);
    const signal = signalResult.status === "fulfilled" ? signalResult.value : null;
    const evidence = evidenceResult.status === "fulfilled" ? evidenceResult.value : [];
    if (state.token && evidence.length) {
      api("/me/telemetry", {
        method: "POST",
        body: JSON.stringify({technology_id: technologyId, event_type: "opened_evidence"})
      }).catch(() => {});
    }
    const conf = confidenceOf(signal);
    const recommendation = state.recommendations.find(item => item.technology_id === technologyId);
    $("#technology-detail").innerHTML =
      '<div class="detail-header"><span class="tech-monogram">' + escapeHtml(initials(technology.canonical_name)) + '</span><div><div class="panel-kicker">TECHNOLOGY DETAIL</div><h2 id="technology-modal-title">' +
      escapeHtml(technology.canonical_name) + '</h2><p>' + escapeHtml(technology.description || "Tracked technology") + '</p><div class="tag-row" style="margin-top:8px">' +
      (technology.domain_tags || []).map(tag => '<span class="tag">' + escapeHtml(tag) + "</span>").join("") + "</div></div></div>" +
      '<div class="detail-stat-row">' +
      '<div class="detail-stat"><small>SIGNAL SCORE</small><strong>' + (signal ? formatNumber(signal.final_score) : "—") + "</strong></div>" +
      '<div class="detail-stat"><small>CONFIDENCE</small><strong>' + (conf == null ? "—" : Math.round(conf * 100) + "%") + "</strong></div>" +
      '<div class="detail-stat"><small>FORMULA</small><strong>' + escapeHtml(signal?.formula_version || "—") + "</strong></div>" +
      '<div class="detail-stat"><small>SNAPSHOT</small><strong>' + escapeHtml(formatShortDate(signal?.window_end)) + "</strong></div></div>" +
      '<div class="detail-actions">' +
      '<button class="action-button primary" data-detail-action="marked_learning" data-tech="' + escapeHtml(technologyId) + '">Mark learning</button>' +
      '<button class="action-button" data-detail-action="completed_learning" data-tech="' + escapeHtml(technologyId) + '">Complete learning</button>' +
      '<button class="action-button" data-detail-action="saved" data-tech="' + escapeHtml(technologyId) + '">Save</button>' +
      '<button class="action-button" data-detail-action="ignored" data-tech="' + escapeHtml(technologyId) + '">Ignore</button>' +
      '<button class="action-button" data-detail-action="opened_evidence" data-tech="' + escapeHtml(technologyId) + '">Evidence opened</button>' +
      "</div>" +
      '<div class="panel-kicker">SOURCE EVIDENCE · ' + evidence.length + " ITEMS</div>" +
      '<div class="evidence-list">' + (evidence.length ? evidence.map(item =>
        '<article class="evidence-item"><p>' + escapeHtml(item.summary_text) + '</p><div class="evidence-meta"><span>' +
        escapeHtml(item.source_name + " · " + item.source_type + " · " + formatDate(item.occurred_at)) +
        '</span>' + (safeExternalUrl(item.source_url) ? '<a href="' + escapeHtml(safeExternalUrl(item.source_url)) + '" target="_blank" rel="noopener noreferrer">Open source ↗</a>' : "<span>Source link unavailable</span>") +
        "</div></article>"
      ).join("") : '<div class="empty-inline">' + (evidenceResult.status === "rejected" ? "Evidence unavailable." : "No normalized evidence is stored for this technology yet.") + "</div>") +
      "</div>" +
      (state.token && recommendation ? '<div class="rating-row"><span class="muted-text">Rate this recommendation</span>' +
        [1,2,3,4,5].map(n => '<button data-rate="' + n + '" data-rec="' + escapeHtml(recommendation.id) + '">' + (n <= 3 ? "★" : "☆") + "</button>").join("") + "</div>" : "") +
      '<div class="chart-foot"><span>Evidence is traceable to original source events.</span><span>Scores are not computed in this view.</span></div>';
  }

  async function loadCandidates() {
    const token = $("#admin-token").value.trim();
    if (!token) return showToast("Enter SIGNAL_ADMIN_TOKEN.", "error");
    state.adminToken = token;
    const container = $("#candidate-list");
    container.innerHTML = '<div class="empty-inline">Loading pending candidates…</div>';
    try {
      const response = await fetch(API_BASE + "/technology-candidates/?status=pending&limit=100", {
        headers: {"X-SIGNAL-ADMIN-TOKEN": token}
      });
      const rows = await response.json();
      if (!response.ok) throw new Error(rows.detail || "Unable to load candidate queue.");
      container.innerHTML = rows.length ? rows.map(candidate =>
        '<div class="candidate-row"><div><h3>' + escapeHtml(candidate.mention_text) + '</h3><p>' +
        escapeHtml(candidate.reasoning || "No model reasoning supplied.") + '</p><div class="candidate-meta">' +
        escapeHtml(titleCase(candidate.is_known_alias ? "known alias" : candidate.is_new_technology ? "new technology" : "noise")) +
        " · confidence " + Math.round(Number(candidate.confidence || 0) * 100) + "% · " +
        Number(candidate.occurrence_count || 1) + " occurrence(s)</div></div><div class=\"candidate-actions\">" +
        (candidate.matched_technology_id ? '<button class="action-button primary" data-candidate-action="approve_alias" data-candidate="' + escapeHtml(candidate.id) + '" data-tech="' + escapeHtml(candidate.matched_technology_id) + '">Approve alias</button>' :
          candidate.is_new_technology ? '<button class="action-button primary" data-candidate-action="create_technology" data-candidate="' + escapeHtml(candidate.id) + '">Create technology</button>' : "") +
        '<button class="action-button" data-candidate-action="reject" data-candidate="' + escapeHtml(candidate.id) + '">Reject</button></div></div>'
      ).join("") : '<div class="empty-inline">No pending candidates. The taxonomy is clean for now.</div>';
    } catch (error) {
      container.innerHTML = '<div class="empty-inline">' + escapeHtml(error.message) + "</div>";
    }
  }

  async function reviewCandidate(candidateId, action, technologyId = null) {
    const candidate = null;
    const body = {action};
    if (technologyId) body.technology_id = technologyId;
    if (action === "create_technology") {
      const name = window.prompt("Canonical technology name to create after your review:");
      if (!name || name.trim().length < 2) return;
      body.canonical_name = name.trim();
      body.domain_tags = [];
    }
    try {
      const response = await fetch(API_BASE + "/technology-candidates/" + encodeURIComponent(candidateId) + "/review", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-SIGNAL-ADMIN-TOKEN": state.adminToken},
        body: JSON.stringify(body)
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Candidate review failed.");
      showToast("Candidate " + action.replaceAll("_", " ") + " completed.");
      await loadCandidates();
      if (action !== "reject") await refreshAll();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function adminApi(path, options = {}) {
    if (!state.adminToken) throw new Error("Enter the SIGNAL admin token.");
    return api(path, {
      ...options,
      headers: {
        ...(options.headers || {}),
        "X-SIGNAL-ADMIN-TOKEN": state.adminToken
      }
    });
  }

  function renderOperationsMetrics() {
    const metrics = state.operations.metrics;
    const grid = $("#ops-metrics-grid");
    const sources = $("#ops-source-metrics");
    if (!metrics) {
      grid.innerHTML = '<div class="empty-inline">Load operations to calculate metrics.</div>';
      sources.innerHTML = "";
      return;
    }

    const pending = metrics.pipeline.pending_ingestion_runs +
      metrics.pipeline.pending_recommendation_jobs;
    const deadLetters = metrics.pipeline.ingestion_run_dead_letters +
      metrics.pipeline.ingestion_failure_dead_letters +
      metrics.pipeline.recommendation_dead_letters;
    const totalEvents = metrics.sources.reduce((sum, source) => sum + source.events_24h, 0);
    const llmFailureRate = metrics.ai.attempts_24h
      ? Math.round((metrics.ai.failures_24h / metrics.ai.attempts_24h) * 100) + "% failures"
      : "No provider attempts";
    const cards = [
      ["PENDING WORK", pending, "Ingestion + recommendation queues"],
      ["DEAD LETTERS", deadLetters, "Runs, quarantined events and jobs"],
      ["RAW EVENTS · 24H", totalEvents, "Persisted source events"],
      ["SIGNAL SNAPSHOTS · 24H", metrics.analysis.signal_snapshots_24h, "Computed snapshots"],
      ["AI COST · 24H", "$" + Number(metrics.ai.estimated_cost_usd_24h).toFixed(4), metrics.ai.input_tokens_24h + " input · " + metrics.ai.output_tokens_24h + " output tokens"],
      ["AI AVG LATENCY", metrics.ai.average_latency_ms_24h == null ? "—" : metrics.ai.average_latency_ms_24h + " ms", llmFailureRate],
      ["CATEGORY CHANGES · 24H", metrics.analysis.recommendation_category_changes_24h, "Recommendation history rows"]
    ];
    grid.innerHTML = cards.map(card =>
      '<article class="ops-metric-card"><span>' + escapeHtml(card[0]) + '</span><strong>' +
      escapeHtml(card[1]) + '</strong><small>' + escapeHtml(card[2]) + '</small></article>'
    ).join("");

    sources.innerHTML = metrics.sources.length ? metrics.sources.map(source => {
      const freshness = source.freshness_seconds == null
        ? "never run"
        : Math.floor(source.freshness_seconds / 3600) + "h ago";
      const failureRate = source.failure_rate_24h == null
        ? "no runs"
        : Math.round(source.failure_rate_24h * 100) + "% failed";
      return '<div class="ops-source-row"><strong>' + escapeHtml(source.name) + '</strong>' +
        '<span class="status-chip ' + escapeHtml(String(source.health_status).toLowerCase()) + '">' +
        escapeHtml(source.health_status) + '</span><small>' +
        escapeHtml(source.events_24h + " events · " + source.runs_24h + " runs · " +
          failureRate + " · " + freshness) +
        '</small></div>';
    }).join("") : '<div class="empty-inline">No source rows are configured.</div>';
  }

  function renderOperations() {
    const runs = state.operations.ingestionRuns || [];
    const failures = state.operations.ingestionFailures || [];
    const jobs = state.operations.recommendationJobs || [];
    renderOperationsMetrics();

    $("#ingestion-run-list").innerHTML = runs.length ? runs.map(run =>
      '<div class="operation-row"><div class="operation-copy"><div class="operation-title"><strong>' +
      escapeHtml(run.status) + '</strong><span class="status-chip ' +
      escapeHtml(String(run.status).toLowerCase()) + '">' + escapeHtml(run.current_step) + '</span></div>' +
      '<p>Source ' + escapeHtml(String(run.source_id).slice(0, 8)) + ' · ' +
      escapeHtml(formatDate(run.started_at)) + ' · retries ' + escapeHtml(run.retry_count) +
      '</p>' + (run.error_message ? '<small>' + escapeHtml(run.error_message) + '</small>' : '') +
      '</div>' +
      (["FAILED", "DEAD_LETTER"].includes(run.status)
        ? '<button class="action-button primary" data-ops-action="recover-ingestion" data-id="' + escapeHtml(run.id) + '">Recover</button>'
        : "") +
      '</div>'
    ).join("") : '<div class="empty-inline">No ingestion runs have been recorded.</div>';

    $("#ingestion-failure-list").innerHTML = failures.length ? failures.map(failure =>
      '<div class="operation-row"><div class="operation-copy"><div class="operation-title"><strong>' +
      escapeHtml(failure.scope_key) + '</strong><span class="status-chip ' +
      escapeHtml(String(failure.status).toLowerCase()) + '">' + escapeHtml(failure.status) + '</span></div>' +
      '<p>' + escapeHtml(failure.source_native_id || "No native ID") + ' · ' +
      escapeHtml(failure.error_type) + ' · ' + escapeHtml(formatDate(failure.created_at)) + '</p>' +
      '<small>' + escapeHtml(failure.error_message) + '</small></div>' +
      (failure.status !== "RESOLVED"
        ? '<button class="action-button" data-ops-action="resolve-failure" data-id="' + escapeHtml(failure.id) + '">Resolve</button>'
        : "") +
      '</div>'
    ).join("") : '<div class="empty-inline">No quarantined failures are recorded.</div>';

    $("#recommendation-job-list").innerHTML = jobs.length ? jobs.map(job =>
      '<div class="operation-row"><div class="operation-copy"><div class="operation-title"><strong>' +
      escapeHtml(String(job.user_id).slice(0, 8)) + ' · ' + escapeHtml(job.recommendation_date) +
      '</strong><span class="status-chip ' + escapeHtml(String(job.status).toLowerCase()) + '">' +
      escapeHtml(job.status) + '</span></div><p>' + escapeHtml(job.current_step) +
      ' · retries ' + escapeHtml(job.retry_count) +
      (job.next_retry_at ? ' · next retry ' + escapeHtml(formatDate(job.next_retry_at)) : "") +
      '</p>' + (job.error_message ? '<small>' + escapeHtml(job.error_message) + '</small>' : '') +
      '</div>' +
      (["FAILED", "DEAD_LETTER"].includes(job.status)
        ? '<button class="action-button primary" data-ops-action="recover-recommendation" data-id="' + escapeHtml(job.id) + '">Recover</button>'
        : "") +
      '</div>'
    ).join("") : '<div class="empty-inline">No recommendation jobs have been recorded.</div>';
  }

  async function loadOperations() {
    const token = $("#ops-admin-token").value.trim();
    if (!token) {
      showToast("Enter SIGNAL_ADMIN_TOKEN.", "error");
      return;
    }
    state.adminToken = token;
    $("#operations-status").textContent = "Loading protected operational state…";
    try {
      const [ingestionRuns, ingestionFailures, recommendationJobs, metrics] = await Promise.all([
        adminApi("/admin/ingestion-runs?limit=30"),
        adminApi("/admin/ingestion-failures?limit=30"),
        adminApi("/admin/recommendation-jobs?limit=30"),
        adminApi("/admin/metrics")
      ]);
      state.operations = {
        ingestionRuns: ingestionRuns || [],
        ingestionFailures: ingestionFailures || [],
        recommendationJobs: recommendationJobs || [],
        metrics: metrics || null
      };
      $("#operations-status").textContent =
        state.operations.ingestionRuns.length + " runs · " +
        state.operations.ingestionFailures.length + " failures · " +
        state.operations.recommendationJobs.length + " recommendation jobs · " +
        (state.operations.metrics ? "metrics refreshed " + formatDate(state.operations.metrics.generated_at) : "metrics unavailable");
      renderOperations();
    } catch (error) {
      $("#operations-status").textContent = error.message;
      showToast(error.message, "error");
    }
  }

  async function runOperationsAction(action, id) {
    const requests = {
      "recover-ingestion": ["/admin/ingestion-runs/" + encodeURIComponent(id) + "/recover", "POST"],
      "resolve-failure": ["/admin/ingestion-failures/" + encodeURIComponent(id) + "/resolve", "POST"],
      "recover-recommendation": ["/admin/recommendation-jobs/" + encodeURIComponent(id) + "/recover", "POST"]
    };
    const request = requests[action];
    if (!request) return;
    try {
      await adminApi(request[0], {method: request[1]});
      showToast(action === "resolve-failure" ? "Failure marked resolved." : "Recovery action submitted.");
      await loadOperations();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  function renderAll() {
    updateAccount();
    renderOverview();
    renderExplore();
    renderRecommendations();
    if (state.page === "profile") renderProfile();
    if (state.page === "activity") renderActivity();
    if (state.page === "operations") renderOperations();
  }

  function bindEvents() {
    document.addEventListener("click", async event => {
      const pageButton = event.target.closest("[data-page]");
      if (pageButton) {
        event.preventDefault();
        goToPage(pageButton.dataset.page);
        return;
      }
      if (event.target.closest("#menu-button")) {
        $("#sidebar").classList.toggle("open");
        return;
      }
      if (event.target.closest("#theme-toggle")) {
        applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
        return;
      }
      if (event.target.closest("#text-size-toggle")) {
        applyTextSize(document.documentElement.dataset.textSize === "large" ? "standard" : "large");
        return;
      }
      if (event.target.closest("#refresh-button")) return refreshAll();
      if (event.target.closest("#top-login-button") || event.target.closest("#account-button")) {
        if (state.user) return clearSession();
        return showAuth("login");
      }
      if (event.target.closest("[data-close-modal]")) return closeModals();
      if (event.target.classList.contains("modal-backdrop")) return closeModals();
      if (event.target.closest("#personalize-cta")) {
        if (state.token) return goToPage("profile");
        return showAuth("register");
      }
      const requestTechnologyButton = event.target.closest("[data-request-technology]");
      if (requestTechnologyButton) return requestTechnology(requestTechnologyButton.dataset.requestTechnology);
      if (event.target.closest("#request-technology-signin")) return showAuth("login");
      if (event.target.closest("#focus-signin") || event.target.closest("#recommendation-signin") ||
          event.target.closest("#profile-signin") || event.target.closest("#activity-signin")) {
        return showAuth("login");
      }
      const techCard = event.target.closest("[data-technology]");
      if (techCard) return openTechnology(techCard.dataset.technology);
      const openTech = event.target.closest("[data-open-tech]");
      if (openTech) return openTechnology(openTech.dataset.openTech);
      const tab = event.target.closest("[data-category]");
      if (tab && tab.classList.contains("filter-tab")) {
        state.category = tab.dataset.category;
        renderRecommendations();
        return;
      }
      const telemetry = event.target.closest("[data-telemetry]");
      if (telemetry) return submitTelemetry(telemetry.dataset.tech, telemetry.dataset.telemetry);
      const detailAction = event.target.closest("[data-detail-action]");
      if (detailAction) {
        await submitTelemetry(detailAction.dataset.tech, detailAction.dataset.detailAction);
        if (detailAction.dataset.detailAction === "marked_learning") closeModals();
        return;
      }
      const deleteButton = event.target.closest("[data-delete-skill]");
      if (deleteButton) return deleteSkill(deleteButton.dataset.deleteSkill);
      const rating = event.target.closest("[data-rate]");
      if (rating) return submitRating(rating.dataset.rec, Number(rating.dataset.rate));
      const feedback = event.target.closest("[data-feedback]");
      if (feedback) {
        const recommendation = state.recommendations.find(item => item.technology_id === feedback.dataset.feedback);
        if (recommendation) openTechnology(feedback.dataset.feedback);
        return;
      }
      const candidateAction = event.target.closest("[data-candidate-action]");
      if (candidateAction) return reviewCandidate(
        candidateAction.dataset.candidate,
        candidateAction.dataset.candidateAction,
        candidateAction.dataset.tech || null
      );
    });

    $$("[data-auth-mode]").forEach(button => button.addEventListener("click", () => setAuthMode(button.dataset.authMode)));
    $("#auth-form").addEventListener("submit", submitAuth);
    $("#auth-forgot-link").addEventListener("click", () => {
      state.authPendingEmail = $("#auth-email").value.trim();
      setAuthMode("forgot_password");
      $("#auth-message").textContent = "";
    });
    $("#auth-resend-code").addEventListener("click", resendVerificationCode);
    $("#auth-back-login").addEventListener("click", () => {
      state.authPendingEmail = "";
      $("#auth-code").value = "";
      setAuthMode("login");
      $("#auth-message").textContent = "";
    });
    $("#profile-form").addEventListener("submit", saveProfile);
    $("#add-skill-button").addEventListener("click", addSkill);
    $("#technology-search").addEventListener("input", scheduleTechnologySearch);
    $("#signal-sort").addEventListener("change", renderExplore);
    $("#domain-filter").addEventListener("change", renderExplore);
    $("#recommendation-refresh").addEventListener("click", refreshRecommendations);
    $("#load-candidates").addEventListener("click", loadCandidates);
    $("#load-operations").addEventListener("click", loadOperations);
    document.addEventListener("click", event => {
      const action = event.target.closest("[data-ops-action]");
      if (action) runOperationsAction(action.dataset.opsAction, action.dataset.id);
    });
    $("#menu-button").addEventListener("keydown", event => { if (event.key === "Escape") $("#sidebar").classList.remove("open"); });
    $("#skills-list").addEventListener("change", event => {
      const select = event.target.closest("[data-skill-status]");
      if (select) updateSkill(select.dataset.skillStatus, select.value);
    });
  }


  function applyTheme(theme) {
    const selected = theme === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = selected;
    localStorage.setItem("signal.theme", selected);
    const button = $("#theme-toggle");
    if (button) {
      button.textContent = selected === "dark" ? "☼" : "☾";
      button.setAttribute("aria-label", selected === "dark" ? "Switch to light theme" : "Switch to dark theme");
      button.title = selected === "dark" ? "Switch to light theme" : "Switch to dark theme";
    }
  }

  function applyTextSize(size) {
    const selected = size === "large" ? "large" : "standard";
    document.documentElement.dataset.textSize = selected;
    localStorage.setItem("signal.textSize", selected);
    const button = $("#text-size-toggle");
    if (button) {
      button.textContent = selected === "large" ? "A−" : "A+";
      button.setAttribute("aria-label", selected === "large" ? "Use standard text size" : "Increase text size");
      button.title = selected === "large" ? "Use standard text size" : "Increase text size";
    }
  }

  async function initialize() {
    applyTheme(localStorage.getItem("signal.theme") || "dark");
    applyTextSize(localStorage.getItem("signal.textSize") || "standard");
    $("#today-label").textContent = new Intl.DateTimeFormat(undefined, {weekday: "short", month: "short", day: "numeric"}).format(new Date()).toUpperCase();
    bindEvents();
    if (state.token) {
      try {
        state.user = await api("/auth/me");
      } catch (error) {
        if (error.status === 401) clearSession();
        else showToast(error.message || "Could not restore the signed-in account.", "error");
      }
    }
    try {
      await loadHealth();
      await loadCatalogue();
      await loadPersonalData();
      await ensureRecommendations();
      renderAll();
    } catch (error) {
      $("#signal-bars").innerHTML = '<div class="empty-inline">Connect to the SIGNAL API at ' + escapeHtml(API_BASE) + " to load real data.</div>";
      $("#technology-grid").innerHTML = '<div class="empty-inline">Backend connection required.</div>';
      showToast(error.message || "SIGNAL API is unavailable.", "error");
    }
  }

  initialize();
})();
