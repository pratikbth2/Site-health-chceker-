"use strict";

const API_URL = "/api/check";
const MAX_POINTS = { availability: 30, ssl: 20, response_time: 20, seo: 15, page_size: 15 };

const $ = (id) => document.getElementById(id);
const el = {
  form: $("check-form"),
  input: $("url-input"),
  button: $("check-btn"),
  loading: $("loading"),
  loadingUrl: $("loading-url"),
  error: $("error-banner"),
  errorTitle: $("error-title"),
  errorText: $("error-text"),
  report: $("report"),
  score: $("score-value"),
  reportUrl: $("report-url"),
  scoreNote: $("score-note"),
  seoList: $("seo-list"),
  checkLinks: $("check-links"),
  checkPagespeed: $("check-pagespeed"),
  pagespeedOption: $("pagespeed-option"),
  pagespeedHint: $("pagespeed-hint"),
  pagespeedCard: $("pagespeed-card"),
  pagespeedMetrics: $("pagespeed-metrics"),
  history: $("history"),
  historyRows: $("history-rows"),
  linksCard: $("links-card"),
  linksList: $("links-list"),
};

/* ---------- helpers ---------- */

// Mirrors clean_input() in checker.py: trims spaces, invisible characters
// (zero-width spaces, BOM) and wrapping quotes/brackets from pasted URLs.
const INVISIBLE = /[\u200b\u200c\u200d\u2060\ufeff]/g;
const PAIRS = { "<": ">", "(": ")", "[": "]", '"': '"', "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019" };
const EDGE_QUOTES = /^["'`\u201c\u201d\u2018\u2019]+|["'`\u201c\u201d\u2018\u2019]+$/g;

function cleanInput(raw) {
  let text = (raw || "").replace(INVISIBLE, "");
  let previous;
  do {
    previous = text;
    text = text.trim();
    if (text.length >= 2 && PAIRS[text[0]] === text[text.length - 1]) text = text.slice(1, -1);
    text = text.replace(EDGE_QUOTES, "");
  } while (text !== previous);
  return text;
}

function grade(score) {
  return score >= 80 ? "good" : score >= 50 ? "warn" : "bad";
}

// Sets a card's main value and detail line. textContent only: page data can't inject HTML.
function setCard(prefix, value, detail = "", cls = "") {
  $(`${prefix}-value`).textContent = value;
  $(`${prefix}-value`).className = `card-value ${cls}`.trim();
  $(`${prefix}-detail`).textContent = detail;
}

function formatDate(iso) {
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/* ---------- UI states ---------- */

function showLoading(url) {
  el.error.hidden = true;
  el.report.hidden = true;
  el.loadingUrl.textContent = url;
  el.loading.hidden = false;
  el.button.disabled = true;
  el.button.textContent = "Checking…";
}

function hideLoading() {
  el.loading.hidden = true;
  el.button.disabled = false;
  el.button.textContent = "Check Health";
}

function showError(title, text) {
  el.errorTitle.textContent = title;
  el.errorText.textContent = text;
  el.error.hidden = false;
}

/* ---------- report ---------- */

function renderScore(data) {
  el.score.textContent = data.score;
  el.score.className = grade(data.score);
  const url = data.final_url || data.url;
  el.reportUrl.textContent = url;
  el.reportUrl.href = url;
  el.scoreNote.textContent = data.score_explanation;

  for (const [key, max] of Object.entries(MAX_POINTS)) {
    $(`pts-${key}`).textContent = `${data.score_breakdown?.[key] ?? 0}/${max} pts`;
  }
}

function renderStatus(data) {
  const ok = data.status_code < 400;
  setCard("status", ok ? "Up" : "Down", `HTTP ${data.status_code}`, ok ? "good" : "bad");
}

function renderTime(data) {
  const ms = data.response_time_ms;
  const [label, cls] = ms < 500 ? ["Fast", "good"] : ms < 2000 ? ["OK", "warn"] : ["Slow", "bad"];
  setCard("time", `${ms} ms`, label, cls);
}

function renderSSL(data) {
  if (!data.is_https) return setCard("ssl", "No HTTPS", "The final URL uses http://", "bad");
  if (!data.ssl?.valid) return setCard("ssl", "Invalid", data.ssl?.error || "Certificate could not be verified", "bad");

  const days = data.ssl.days_until_expiry;
  const cls = days < 14 ? "bad" : days < 30 ? "warn" : "good";
  const issuer = data.ssl.issuer ? ` · ${data.ssl.issuer}` : "";
  setCard("ssl", "Valid", `Expires ${formatDate(data.ssl.expires)} (${days} days)${issuer}`, cls);
}

function renderRedirects(data) {
  if (data.redirected) setCard("redirect", "Yes", `Ends at ${data.final_url}`);
  else setCard("redirect", "None", "Served directly");
}

function renderSize(data) {
  const kb = data.page_size_bytes / 1024;
  const [label, cls] = kb < 500 ? ["Light", "good"] : kb < 2048 ? ["Moderate", "warn"] : ["Heavy", "bad"];
  setCard("size", data.page_size, label, cls);
}

function renderSEO(data) {
  if (!data.html) {
    const li = document.createElement("li");
    li.className = "card-detail";
    li.textContent = "Not an HTML page, so there are no tags to check.";
    el.seoList.replaceChildren(li);
    return;
  }
  const tags = [
    ["Title", data.html.title],
    ["Meta description", data.html.meta_description],
    ["Meta viewport", data.html.meta_viewport],
  ];
  el.seoList.replaceChildren(
    ...tags.map(([name, tag]) => {
      const li = document.createElement("li");
      const mark = document.createElement("span");
      mark.className = `mark ${tag.present ? "good" : "bad"}`;
      mark.textContent = tag.present ? "✓" : "✗";
      const value = document.createElement("span");
      value.className = "tag-value";
      value.textContent = tag.present ? tag.value : "Missing";
      li.append(mark, name, value);
      return li;
    })
  );
}

function renderLinks(data) {
  const report = data.links;
  el.linksCard.hidden = !report;
  if (!report) return;

  const broken = report.broken;
  el.linksList.replaceChildren(
    ...broken.map((link) => {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = link.url;
      a.textContent = link.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      li.append(a, ` (${link.status_code})`);
      return li;
    })
  );

  if (report.checked === 0) {
    setCard("links", "No links", "No links found on the page to check.");
    return;
  }
  const failed = report.failed ? ` ${report.failed} could not be reached.` : "";
  const summary = `Checked ${report.checked} link${report.checked === 1 ? "" : "s"}.${failed}`;
  if (broken.length) setCard("links", `${broken.length} broken`, summary, "bad");
  else setCard("links", "None found", summary, "good");
}

function renderPageSpeed(data) {
  const ps = data.pagespeed;
  el.pagespeedCard.hidden = !ps;
  if (!ps) return;

  if (ps.score == null) {
    setCard("pagespeed", "Unavailable", ps.error || "No score returned.", "bad");
    el.pagespeedMetrics.replaceChildren();
    return;
  }
  setCard("pagespeed", `${ps.score}/100`, "Lighthouse performance score", grade(ps.score));
  el.pagespeedMetrics.replaceChildren(
    ...Object.entries(ps.metrics).map(([name, value]) => {
      const row = document.createElement("div");
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = name;
      dd.textContent = value;
      row.append(dt, dd);
      return row;
    })
  );
}

function renderReport(data) {
  renderScore(data);
  renderStatus(data);
  renderTime(data);
  renderSSL(data);
  renderRedirects(data);
  renderSize(data);
  renderSEO(data);
  renderLinks(data);
  renderPageSpeed(data);
  el.report.hidden = false;
}

/* ---------- API ---------- */

async function checkSite(input) {
  const url = cleanInput(input);
  el.input.value = url; // show the user exactly what is being checked
  if (!url) {
    el.report.hidden = true;
    showError("Invalid URL", "Please enter a website address, e.g. example.com.");
    el.input.focus();
    return;
  }

  const checkLinks = el.checkLinks.checked;
  const usePagespeed = el.checkPagespeed.checked && !el.checkPagespeed.disabled;
  showLoading(url);
  try {
    const res = await fetch(API_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, check_links: checkLinks, pagespeed: usePagespeed }),
    });
    const data = await res.json().catch(() => ({}));

    if (res.status === 422) {
      showError("Invalid URL", typeof data.detail === "string" ? data.detail : "Please check the address and try again.");
    } else if (!res.ok) {
      showError("Something went wrong", `The checker returned an error (${res.status}). Please try again.`);
    } else if (data.error) {
      showError(data.error, `${data.url} did not respond. It may not exist, or it timed out.`);
    } else {
      renderReport(data);
    }
  } catch {
    showError("Checker unavailable", "Could not reach the checker service. Is the server running?");
  } finally {
    hideLoading();
    loadHistory();
  }
}

el.form.addEventListener("submit", (e) => {
  e.preventDefault();
  checkSite(el.input.value);
});

/* ---------- recent checks (stored on the server) ---------- */

function cell(text, cls) {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  td.append(text);
  return td;
}

async function loadHistory() {
  let items = [];
  try {
    const res = await fetch("/api/history?limit=10");
    if (res.ok) items = await res.json();
  } catch {
    /* history is optional; ignore network errors */
  }
  el.history.hidden = items.length === 0;
  el.historyRows.replaceChildren(
    ...items.map((item) => {
      const tr = document.createElement("tr");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "link-btn";
      btn.dataset.url = item.url;
      btn.textContent = item.url;
      const status = item.status_code ? `${item.status} (${item.status_code})` : item.status;
      const when = new Date(item.checked_at).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
      tr.append(cell(String(item.score), grade(item.score)), cell(btn), cell(status), cell(when, "when"));
      return tr;
    })
  );
}

el.historyRows.addEventListener("click", (e) => {
  const url = e.target.closest("[data-url]")?.dataset.url;
  if (url) {
    el.input.value = url;
    window.scrollTo({ top: 0 });
    checkSite(url);
  }
});

// Disable the PageSpeed option when the server has no API key configured.
async function loadConfig() {
  try {
    const config = await (await fetch("/api/config")).json();
    if (!config.pagespeed) {
      el.checkPagespeed.disabled = true;
      el.pagespeedOption.classList.add("disabled");
      el.pagespeedHint.textContent = "not set up on this server";
    }
  } catch {
    /* keep the option enabled; the API reports problems itself */
  }
}

loadConfig();
loadHistory();
el.input.focus();
