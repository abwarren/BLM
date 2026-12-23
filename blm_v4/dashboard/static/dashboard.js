/* ═══════════════════════════════════════════════════════════════
   LIVE ANALYTICS — descriptive pace-Z operator dashboard.
   Polls /api/v4/live every 5s; renders game cards + a detail modal.

   SCOPE: LIVE + CLEAN + DESCRIPTIVE.  Observation surface for clean
   post-epoch data ONLY.  Cards and the modal present measured state:
   game state (provider/competition/period/clock/score), market state
   (observed live O/U line, age, SCORE − LINE gap), pace state
   (actual/required pace, pace gap), and the PACE Z-SCORE — the
   current actual pace compared with the strictly-prior historical
   actual-pace distribution at the same (provider, competition,
   period, progress) key.  z = (x − μ) / σ is consumed verbatim from
   the authoritative /pace-z endpoint; it is never computed here and
   it is descriptive only — it states how unusual the current pace is
   versus history, never what happens next.

   The expanded game view shows exactly ONE primary chart — SCORE vs
   LIVE LINE — MARKET MOVEMENT (actual cumulative score + every valid
   observed live O/U line, gaps kept as gaps) — plus the PACE Z panel
   chart below it on the same game-time axis.  The view carries only
   observed series and the descriptive pace-Z measurement; nothing
   derived from any other analytical source is presented here.

   A read-only HISTORICAL UNDER-CONDITION layer sits on top of this
   surface: when the current live state matches fixed findings from
   settled games (pace gap > +1.5, late Q4 progress, stored pace-z),
   a badge/panel shows the matching archive statistics and marks the
   market freshness.  Presentation of past observations only — the
   frozen descriptive model stays authoritative.
   ═══════════════════════════════════════════════════════════════ */
"use strict";

/* ═══ AUTH TRANSPORT (BLM login layer) ══════════════════════════════
   Every request carries the session cookie (same-origin) plus the
   per-session CSRF header, and an expired session sends the operator to
   /login instead of leaving a half-rendered terminal on screen.
   Nothing is stored in localStorage — the session cookie is HTTP-only
   and the CSRF token lives in memory for the life of this page only. */
const BLM_AUTH = (() => {
  const LOGIN_URL = "/login";
  let csrf = "";
  const originalFetch = window.fetch.bind(window);
  const isLoginUrl = (u) => typeof u === "string" && u.indexOf("/login") === 0;
  window.fetch = function (input, init) {
    init = Object.assign({}, init);
    if (!("credentials" in init)) init.credentials = "same-origin";
    const method = String(
      init.method || (input && input.method) || "GET").toUpperCase();
    if (csrf && method !== "GET" && method !== "HEAD") {
      const headers = new Headers(init.headers || {});
      if (!headers.has("X-CSRF-Token")) headers.set("X-CSRF-Token", csrf);
      init.headers = headers;
    }
    return originalFetch(input, init).then((res) => {
      if (res.status === 401 && !isLoginUrl(input)) {
        // SESSION EXPIRED.  A 401 is an AUTHENTICATION fact, never a
        // collector fact: it must not be rendered as "COLLECTOR OFFLINE"
        // (2026-10-01 incident: a tab left open past the idle timeout sat
        // on a 401 wall for hours while collection was healthy).  Stop
        // hammering the protected endpoints first, show an explicit
        // SESSION EXPIRED state, then send the user to authentication.
        onSessionExpired();
      }
      return res;
    });
  };
  return {
    setCsrf: (v) => { if (v) csrf = v; },
    load: () => originalFetch("/api/auth/me", {
      credentials: "same-origin",
      headers: { "Accept": "application/json" },
      cache: "no-store"
    }).then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d && d.csrf_token) csrf = d.csrf_token; return d; })
      .catch(() => null),
    logout: () => {
      const done = () => window.location.replace(LOGIN_URL);
      return originalFetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf, "Accept": "application/json" },
        cache: "no-store"
      }).then(done).catch(done);
    }
  };
})();

/* ── SESSION EXPIRED — one-shot, idempotent ────────────────────────────
   Invoked by the fetch guard above on the first 401 from any protected
   endpoint.  Halts every poller (no more requests to protected endpoints),
   paints an unmistakable state, and redirects to the login page carrying
   the reason so the login screen explains itself.  A silent redirect looks
   like a random logout.  Guarded so concurrent 401s fire it once. */
let sessionExpiredFired = false;
function onSessionExpired() {
  if (sessionExpiredFired) return;
  sessionExpiredFired = true;
  try { stopAllPolling(); } catch (_) {}
  try { paintSessionExpired(); } catch (_) {}
  // Give the paint one frame before navigating.  `error=expired` is the
  // login page's existing flash code ("Your session expired…").
  setTimeout(() => {
    window.location.replace("/login?error=expired");
  }, 400);
}

const POLL_MS = 5000;
const API_LIVE = "/api/v4/live";
/* /api/v4/live is a heavy server-side analysis (tens of seconds on the
   production DB) served behind a short single-flight cache.  It therefore
   gets its OWN cadence, deliberately longer than the server cache TTL, and
   is NEVER allowed to overlap itself: a new poll cannot start while the
   previous request is still in flight.  Overlap is prevented by GATING,
   not by aborting — an aborted fetch does NOT cancel the server-side
   Python work, so relying on AbortController to stop concurrent builds
   would be a lie.  The abort below is only a safety valve for a request
   that never returns at all. */
const LIVE_POLL_MS = 20000;
const LIVE_TIMEOUT_MS = 45000;
// READ-ONLY: the settled outcome block for games OUTSIDE the /live window.
// /live carries only the 100 most recent games, so an alert record whose game
// has since dropped out of it would never receive a verdict — this delivers
// the SAME per-game block, by id, so those rows can still be settled.
const API_ALERT_OUTCOMES = (ids) =>
  `/api/v4/alert-outcomes?ids=${encodeURIComponent(ids.join(","))}`;
const API_GAME = (id) => `/api/v4/game/${encodeURIComponent(id)}`;
// READ-ONLY additive exposure: the observed live-line history (every
// valid observed line at its exact observation time — the same
// market_observations rows the collector writes; no fabrication).
const API_GAME_LINES = (id) => `/api/v4/game/${encodeURIComponent(id)}/market-lines`;
const API_GAME_PACE_Z = (id) => `/api/v4/game/${encodeURIComponent(id)}/pace-z`;
const API_GAME_HIST_CTX = (id) => `/api/v4/game/${encodeURIComponent(id)}/historical-context`;

const state = {
  filter: "",
  games: [],
  cards: new Map(),        // game_id -> {el, spark, detOpen, chartsOpen}
  cardZ: new Map(),        // game_id -> cached /pace-z payload (or {pending:true})
  modalGameId: null,
  modalDetailOk: null,     // detail-endpoint liveness for the open modal (null = pending)
  modalCharts: {},
  modalZText: null,        // cached PACE Z readout across header re-renders
  modalGapText: null,      // cached SCORE − LINE readout across header re-renders
  modalZMeta: null,        // authoritative /pace-z payload block for the Z panel
  hideNonLive: true,       // default view: LIVE games only
  windowOnly: true,        // default view: ONLY games inside the execution window (operator 2026-11-01)
  lastPayload: null,
  betting: null,
  checkpointFilter: "",
  directionFilter: "",
  alertStateFilter: "",
  betStateFilter: "",
  gameStateFilter: "",
  search: "",
};

/* ── UI section preferences — persisted in localStorage ─────
   Frontend presentation state only (no backend involvement).
     pz.gameDetailsCollapsed  — DETAILS in game cards / detail modal
     pz.chartsCollapsed       — CHARTS (cards' sparkline / modal)
   Defaults: game details collapsed; charts visible.
   "1" = collapsed, "0" = expanded.  New users get the defaults. */
const PREF = {
  GAME_DETAILS: "pz.gameDetailsCollapsed",
  CHARTS: "pz.chartsCollapsed",
  ALERT_AUDIO: "pz.alertAudioEnabled",
};
const prefGet = (key, dflt) => {
  try {
    const v = localStorage.getItem(key);
    return v == null ? dflt : v === "1";
  } catch (_) { return dflt; }
};
const prefSet = (key, collapsed) => {
  try { localStorage.setItem(key, collapsed ? "1" : "0"); } catch (_) {}
};

/* ── LIVE-state gate — the single predicate every live surface uses ────
   The BACKEND owns live-state (api._live_state): `live` is true only for a
   game whose status is an explicitly supported in-progress state, whose own
   latest frame proves it is not at/past the end of the game, AND whose
   latest observation is fresh.  Freshness alone is never sufficient.

   A game is NOT live merely because it appears in /api/v4/live, has a
   recent observation, a score, a market line, an eligible alert, or
   historical context — every one of those can be true of a finished game.
   The supported-status list mirrors api.LIVE_STATUSES and is applied on top
   of the backend flag (it can only ever REMOVE a game), so a stale cached
   payload cannot leak a non-live card back in. */
const LIVE_STATUSES = ["live", "halftime", "in_progress", "in-play", "inplay"];
function isActuallyLive(g) {
  if (!g || g.live !== true) return false;
  const s = String(g.status || "").trim().toLowerCase();
  return LIVE_STATUSES.indexOf(s) !== -1;
}
/* GAME-STATE filter fact — the same classes the card chip renders
   (LIVE / STALE / ENDED, plus the backend's quality gate INVALID).  The
   state is derived from the payload's own flags; nothing is invented. */
function gameMatchesGameState(g, wanted) {
  if (!wanted) return true;
  if (wanted === "invalid") return g.quality_status === "INVALID";
  if (g.quality_status === "INVALID") return false;
  if (wanted === "live") return isActuallyLive(g);
  if (wanted === "ended") return g.status === "ended" && !isActuallyLive(g);
  if (wanted === "stale") return !isActuallyLive(g) && g.status !== "ended";
  return true;
}

// keep a collapsible section's ▸/▾ arrow in sync with its state
function setSectionLabel(det) {
  if (!det) return;
  const sum = det.querySelector(":scope > summary");
  const lab = sum && sum.dataset.label;
  if (sum && lab) sum.textContent = `${lab} ${det.open ? "▾" : "▸"}`;
}
// bind a collapsible <details>; syncs its label and, when a pref key is
// given, persists the collapsed preference on user toggles.
function bindCollapsible(det, prefKey) {
  if (!det) return;
  setSectionLabel(det);
  det.addEventListener("toggle", () => {
    setSectionLabel(det);
    if (prefKey) prefSet(prefKey, !det.open);
  });
}

// ── RESULTED ALERTS section — always rendered, collapsed by default ──
// The section header stays visible at all times; only the body toggles.
// The expand/collapse button lives in the header; the state persists per
// session via localStorage so the panel opens on the next visit if the
// user expanded it.  Collapsing is PRESENTATION-ONLY: the stores, the
// poll, settlement and the out-of-window hydration all keep running and
// the header count keeps counting — a collapsed panel never hides data.
// Arrow convention (directive mock): ▼ while COLLAPSED — click expands;
// ▲ while EXPANDED — click collapses.  Collapsing is PRESENTATION-ONLY:
// the stores, the poll, settlement and the out-of-window hydration all
// keep running and the header count keeps counting — a collapsed panel
// never hides data.
const RESULTED_COLLAPSED_PREF = "pz.resultedAlertsCollapsed";

/* __ACCORDION_BEGIN__ */
/* REUSABLE ACCORDION (directive: the same pattern serves future
   historical/result panels).  One call gives a <details class="resulted-details">
   the full behaviour: session-persisted collapsed/expanded state, the
   ▼/▲ header arrow kept in sync from BOTH interactions (the header button
   and a native click on the summary row), and — via .resulted-details
   .alerts-body in styles.css — an independently scrollable expanded body
   so a 50+-row history never pushes the rest of the dashboard down. */
function initAccordionSection({ detailsId, buttonId, prefKey,
                                panelLabel = "resulted alerts",
                                defaultCollapsed = true }) {
  const det = $(detailsId);
  const btn = buttonId ? $(buttonId) : null;
  if (!det) return null;
  const apply = (open) => {
    if (det.open !== open) det.open = open;
    if (btn) {
      // directive mock: ▼ while collapsed, ▲ while expanded
      btn.textContent = open ? "▲" : "▼";
      btn.title = open ? `Collapse ${panelLabel} panel`
                       : `Expand ${panelLabel} panel`;
    }
  };
  apply(!prefGet(prefKey, defaultCollapsed));
  if (btn) {
    btn.addEventListener("click", (ev) => {
      ev.preventDefault();       // the click must not ALSO hit the <summary>
      ev.stopPropagation();
      apply(!det.open);
      prefSet(prefKey, !det.open);
    });
    btn.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        ev.stopPropagation();
        apply(!det.open);
        prefSet(prefKey, !det.open);
      }
    });
  }
  det.addEventListener("toggle", () => {
    apply(det.open);             // covers native <summary> clicks too
    prefSet(prefKey, !det.open);
  });
  return det;
}
/* __ACCORDION_END__ */

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (iso) => {
  if (!iso) return "--";
  const d = new Date(iso);
  return d.toLocaleTimeString("en-GB", { hour12: false });
};
const fmtAge = (s) => {
  if (s == null) return "--";
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  return `${Math.round(s / 3600)}h ago`;
};
// exact age for market freshness: "18s", "4m 21s", "1h 05m" — never
// fabricated; null renders the en dash.
const fmtAgeExact = (s) => {
  if (s == null) return "—";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
};
// market freshness status at the 300s threshold — LIVE/STALE/MISSING,
// exactly the backend classification; never re-derived differently.
const mktStatusWord = (age, hasLine) => {
  if (!hasLine) return "MISSING";
  if (age == null) return null;
  return age <= 300 ? "LIVE" : "STALE";
};
const num = (v, d = 1) => (v == null ? "–" : Number(v).toFixed(d));
const sig = (x) => x == null ? "–" : (x > 0 ? "+" : "") + x;

/* ── GLOBAL SEARCH — one predicate for every live-data surface ──────
   Fast substring match across the operator-identifying fields of a game
   and of the executions bound to it.  Presentation-layer only: it can
   hide a card from view, never alter any store, verdict or decision. */
function searchableText(g) {
  const exec = (state.betting && state.betting.recent || []).find(
    (r) => String(r.game_id) === String(g.game_id));
  return [
    g.game_id, g.home_team, g.away_team, g.competition_slug, g.competition,
    g.classification, g.status, g.provider, g.source,
    exec && exec.execution_id, exec && exec.alert_id,
    exec && exec.provider_ref, exec && exec.error_code,
  ].map((v) => (v == null ? "" : String(v).toLowerCase())).join("\u0001");
}
function gameMatchesSearch(g, needle) {
  if (!needle) return true;
  return searchableText(g).includes(needle);
}

/* ── UNDER-condition layer (READ-ONLY PRESENTATION) ──
   TWO descriptive states, both against fixed archive findings:

   PRIMARY (pace-state, frozen forensic audit 2026-09-11 archive): the
   league/state-relative relationship — actual pace BELOW the observation's
   own PROVIDER|COMPETITION|PERIOD|PROGRESS historical average AND required
   pace AT/ABOVE that same average, with remaining_game_minutes >= 2.5
   (2.50 included) and a mature benchmark (N>=30).  Historical rate:
   69.75% observation UNDER / 73.02% equal-game / 12,444 obs / 1,515 games.
   All inputs come from the authoritative /historical-context payload —
   never recomputed in the browser.

   LEGACY (pace-gap tiers, retained as historical research context):
     base   pace_gap > +1.5              → 72.65% / 87.31% / 1,489
     strong + Q4 + progress >= 90        → 78.01% / 87.71% / 1,446
     high   + pace_z < -1                → 85.74% / 89.27% /   363

   The pace-state condition drives the alert; the pace-gap tier still
   renders when it matches but the pace-state condition outranks it.
   UNDER only — no opposite-direction alert and no forward claim. */
/* __PURE_ALERT_BEGIN__ */
// pace-state level: fires from the authoritative /historical-context
// payload only (under_state + eligible + benchmark_n >= 30).  z is
// secondary context and never part of the primary condition.
function paceStateLevel(ctx) {
  if (!ctx || ctx.status !== "matched" || !ctx.eligible) return null;
  if (!(ctx.benchmark_n >= 30)) return null;
  return ctx.under_state ? "pace-state" : null;
}
// UNDER level selection — consumes ONLY pre-extracted authoritative
// state: { hasLine, periodQ, progressPct, paceGap, z }  (z optional: the
// live card list carries no z, so the card path cannot reach the
// z-dependent levels until the modal's /pace-z payload lands).
function histAlertLevel(s) {
  if (!s || !s.hasLine) return null;               // missing line → no alert
  if (s.paceGap == null || !(s.paceGap > 1.5)) return null;
  const late = s.periodQ === "Q4" && s.progressPct != null && s.progressPct >= 90;
  if (late && s.z != null && s.z < -1) return "high";
  if (late) return "strong";
  return "base";
}
// pulse decision — the attention treatment fires ONLY when the level
// RISES (entry none→Lx or an escalation Lx→Ly with rank Ly>Lx).  Steady
// state and downgrades re-render without any pulse; returns the new level
// when it should pulse, else null.  pace-state outranks the legacy tiers.
const ALERT_RANK = { base: 1, strong: 2, high: 3, "pace-state": 4 };
function alertEscalation(prevLvl, nextLvl) {
  if (!nextLvl) return null;
  const rPrev = prevLvl ? (ALERT_RANK[prevLvl] || 0) : 0;
  return (ALERT_RANK[nextLvl] || 0) > rPrev ? nextLvl : null;
}
// ALERT ELIGIBILITY — the backend's own gate (api._alert_gate), consumed
// verbatim.  This governs the PACE-STATE historical-condition badge below;
// it is NOT consulted for the UNDER alert store, whose only input is the
// authoritative g.under_alert.active.
function alertEligible(g) {
  return !!(g && g.alert && g.alert.eligible === true);
}
// ── the UNDER alert store ─────────────────────────────────────────────
// One INDEPENDENT record per game per checkpoint, identified by
// game_id + checkpoint.  A record's existence is decided by ONE thing: the
// backend's authoritative g.under_alert.active (see reconcileUnderAlerts).
// The condition itself is never evaluated here.
function underAlertId(gameId, checkpoint) {
  return `${gameId}|${checkpoint}`;
}
function fmtDuration(ms) {
  if (ms == null || !isFinite(ms) || ms < 0) return "—";
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  return m > 0 ? `${m}m ${s % 60}s` : `${s}s`;
}
/* __PURE_ALERT_END__ */
// fixed archive statistics bound to each UNDER level (display values only)
const HIST_ALERTS = {
  "pace-state": { label: "UNDER CONDITION — PACE STATE",
    obs: "69.75%", game: "73.02%", n: "1,515" },
  base: { label: "UNDER CONDITION",
    obs: "72.65%", game: "87.31%", n: "1,489" },
  strong: { label: "UNDER CONDITION — STRONG",
    obs: "78.01%", game: "87.71%", n: "1,446" },
  high: { label: "UNDER CONDITION — VERY STRONG",
    obs: "85.74%", game: "89.27%", n: "363" },
};
// CYBER archive result — shown as READ-ONLY context with its thin sample
// flagged; it is deliberately NOT an alert level (no CYBER tier exists).
const CYBER_HIST = { obs: "59.3%", game: "56.5%", n: "84" };

/* __ALERT_STORE_BEGIN__ */
/* ── UNDER ALERTS: ACTIVE vs HISTORY — two SEPARATE stores ──────────
   `active` holds ONLY the records whose condition is TRUE on the
   current poll; `history` holds every record that has ever triggered,
   resolved ones included.  Two distinct containers, never one array
   doing both jobs, and no poll ever rebuilds one from the other: a
   polling cycle cannot resurrect a resolved record as active, and it
   cannot erase history.

   Identity = game_id + checkpoint, so a single game carries up to three
   independent records across its life (25%, 50%, 75%) and an earlier
   checkpoint never suppresses a later one.

   Lifecycle:  INACTIVE → ACTIVE → RESOLVED
     FALSE→TRUE   open a record in `history`, add it to `active`
     TRUE→TRUE    refresh the ACTIVE display values only — the history
                  record keeps its original trigger snapshot untouched
     TRUE→FALSE   drop it from `active`, mark the record RESOLVED in
                  `history` (never deleted)

   The league reference is NOT carried in this file.  Each game arrives
   with its own server-evaluated `under_alert` block (active, checkpoint,
   actual/required/league-average pace), built from the mean settled final
   total / regulation minutes of the game's OWN competition — league-
   specific by construction, never one global number.  The browser holds no
   competition identifier of its own, so it can neither merge two leagues
   nor invent one; a competition with no reference gets active:false rather
   than borrowing another league's rate.

   Display labels are read from the filter buttons that already carry the
   canonical slug → label mapping in the page. */
const LEAGUE_LABELS = {};
function leagueLabelsFrom(root) {
  const map = {};
  const nodes = (root && root.querySelectorAll)
    ? root.querySelectorAll("#filters .filter[data-filter]") : [];
  for (const b of nodes) {
    const slug = b.dataset ? b.dataset.filter : "";
    const label = (b.textContent || "").trim();
    if (slug && label) map[slug] = label;
  }
  return map;
}
const UNDER_ALERTS = { active: new Map(), history: [] };
const ALERT_HISTORY_MAX = 300;
const ALERT_HISTORY_KEY = "pz.underAlertHistory";
/* Which quantitative predicate created a record.  A record is valid for the
   CURRENT rule ONLY when it carries ALERT_RULE_ID; every other record — one
   with no stamp at all, or one stamped by a rule that has since been
   SUPERSEDED — is rendered with an explicit audit marker and is never
   silently reinterpreted as validated under the current rule.
   v4 (2026-09-14): progress at 75% or beyond, plus a required pace above
   league_avg * 1.04 — and nothing else.  The v3 progress-tiered rule (a 50%
   tier, plus an actual<average leg below 75%) is SUPERSEDED, so every
   v3-stamped record is audited rather than presented as a validated alert. */
const ALERT_RULE_ID = "v4-progress-75-margin-2026-09-14";
/* RE-FIRE COOLING-OFF — the ONE time-based suppression on this path.
   A RE-FIRE is reopening a record whose condition already fired once.  A
   first activation is NEVER cooled (the first alert must be immediate), and
   a standing alert is never cooled either — only the reopen is.  The window
   is measured from the record's LAST ACTIVATION (its first trigger, or its
   most recent legitimate re-fire), never from the moment the condition went
   false, so a flicker cannot restart the clock.  Policy 2026-09-20. */
const UNDER_ALERT_REFIRES_COOLDOWN_S = 300;
const UNDER_ALERT_REFIRES_COOLDOWN_MS = UNDER_ALERT_REFIRES_COOLDOWN_S * 1000;

const num2 = (x) => (x == null || !isFinite(x)) ? "–" : x.toFixed(2);
const num1 = (x) => (x == null || !isFinite(x)) ? "–" : x.toFixed(1);

/* ── FINAL OUTCOME — coloring only, never recomputation ──────────
   The outcome arrives per alert record in the game's authoritative
   `under_alert_outcome` block (backend-computed from the game's final
   total vs the IMMUTABLE trigger market total — never the opening,
   closing or any later line).  The browser maps status → class/word
   and renders it; it does not compare lines itself.
     under → GREEN   over → RED   push → neutral
     no_final/unknown → no coloring and no fake verdict
     null/absent  → still-active or pre-outcome record: existing look */
/* THE single result-status → colour-class mapping.  Every surface that
   colours a settled result — the ACTIVE alert row, the RESULTED ALERTS row
   and the game card's FINAL RESULT — resolves its class through here, so no
   two components can disagree about what colour a status is.  The status
   itself is always the backend's (never re-derived in the browser), and it
   is NORMALIZED before comparison (case, whitespace, stray quotes) so
   "UNDER" / "under" / " Under " all classify identically:
     under → GREEN   over → RED   push → neutral verdict classes
     null/absent → null (a genuinely unsettled game: no fake verdict)
     anything else → al-unknown (the explicit fallback state — an
       unknown/malformed status is never silently rendered as an uncoloured
       settled row and never faked as a verdict) */
/* UNPROVABLE-RESULT logging — a settled-looking row that still carries no
   verdict is never silent: each distinct cause is reported once per page load
   (console only — never a visual or data mutation) so the data-path defect
   behind an unclassified row is visible in the browser log for diagnosis.
     NO LINE  — the game HAS a final, but no market line was ever observed by
                the checkpoint boundary, so no verdict can exist for that line
     RESULT PENDING — the record has resolved (its game ended / left the
                window) and NEITHER a final NOR a line is provable: an
                outstanding reconciliation job, never a completed result
   A record that may still settle (nothing resolved yet) is ordinary PENDING
   and is never logged — that is the normal pre-outcome state. */
const UNPROVABLE_WARNED = new Set();
function warnUnprovableResult(where, kind, rec) {
  try {
    const key = kind + ":" + (rec && (rec.game_id != null ? rec.game_id : rec.id));
    if (UNPROVABLE_WARNED.has(key)) return;
    UNPROVABLE_WARNED.add(key);
    console.warn(`[alerts] ${where}: ${kind}`
      + ` — game ${JSON.stringify(rec && rec.game_id)} checkpoint`
      + ` ${JSON.stringify(rec && rec.checkpoint)}`
      + ` triggered ${JSON.stringify(rec && rec.triggered_at)}`
      + `: verdict unprovable (no market line at the checkpoint boundary)`);
  } catch (_) { /* diagnostics must never break rendering */ }
}

function resultColorClass(status) {
  const s = String(status == null ? "" : status).trim()
    .replace(/^[\"'`]+|[\"'`]+$/g, "").trim().toLowerCase();
  return s === "under" ? "al-under"
    : s === "over" ? "al-over"
    : s === "push" ? "al-push"
    : s === "" || s === "pending" || s === "no_final" || s === "unknown"
      ? null                          // genuinely unsettled — PENDING look
    : "al-unknown";                   // malformed/foreign verdict — fallback
}

/* THE status normalizer — trim, strip stray quotes, lowercase — applied by
   resultColorClass before comparison so every spelling of a result
   classifies identically. */
function normalizedResultStatus(status) {
  return String(status == null ? "" : status).trim()
    .replace(/^[\"'`]+|[\"'`]+$/g, "").trim().toLowerCase();
}

/* The result vocabulary — ONE map, shared by the history outcome line and
   the active-alert result line, so both surfaces word a verdict the same
   way (and neither invents a synonym). */
const ALERT_RESULT_WORDS = { under: "UNDER", over: "OVER", push: "PUSH",
  no_final: "RESULT PENDING", unknown: "RESULT PENDING" };

/* Unknown/malformed statuses are reported once per distinct value (console
   only — never a visual or data mutation) so a payload regression is visible
   in the browser log for diagnosis, while the row still renders its explicit
   fallback state instead of silently looking like a settled verdict. */
const RESULT_WARNED = new Set();
function warnUnknownResult(where, status) {
  try {
    if (RESULT_WARNED.has(status)) return;
    RESULT_WARNED.add(status);
    console.warn(`[alerts] ${where}: unknown result status ${JSON.stringify(status)}`
      + ` — rendered as RESULT UNKNOWN (fallback)`);
  } catch (_) { /* diagnostics must never break rendering */ }
}

/* One VERDICT state for every record — the result line's colour AND word,
   and the row's class, all come from this, so a RESULTED row can never
   render without its result colour:
     under/over/push → the verdict class + word
     anything else   → al-unknown + RESULT UNKNOWN (explicit fallback state)
     no status at all → the explicit UNPROVABLE states (NO LINE /
       RESULT PENDING / PENDING — see alertVerdictStateFor), never an
       anonymous blank */
function alertVerdictState(oc) {
  return alertVerdictStateFor(oc, null);
}

/* The FULL verdict state, with the two UNPROVABLE-RESULT refinements: a
   record whose status is null is not left as an anonymous blank — the block's
   own fields say WHY there is no verdict, and the row shows that state
   explicitly instead of looking like an unstyled settled row.
     status != null             → the verdict (coloured; unchanged rule)
     status == null + final     → NO LINE  (final provable, line never
                                  observed at the boundary — a real cause,
                                  logged once per game, never colourable)
     status == null, resolved   → RESULT PENDING (the record has closed and
                                  the backend still proves neither final
                                  nor line — never shown as a result)
     status == null, unresolved → PENDING  (may still settle — never logged)
   Every branch here is still the PENDING family for COLOURING: none of these
   rows ever receives a verdict colour class, so the acceptance invariant
   (a colour only from a settled verdict) is untouched. */
function alertVerdictStateFor(oc, why) {
  if (!oc || oc.status == null) {
    if (oc && oc.final_total != null) {
      if (why && why.onUnprovable) why.onUnprovable("NO LINE", why.rec);
      return { cls: null, word: "NO LINE", kind: "noline" };
    }
    if (why && why.resolved) {
      if (why && why.onUnprovable) why.onUnprovable("RESULT PENDING", why.rec);
      return { cls: null, word: "RESULT PENDING", kind: "nofinal" };
    }
    return { cls: null, word: "PENDING" };   // may still settle
  }
  const cls = resultColorClass(oc.status);
  if (cls === "al-unknown") {
    warnUnknownResult("resulted alert", oc.status);
    return { cls, word: "RESULT UNKNOWN" };
  }
  if (cls == null) return { cls: null, word: "PENDING" };   // pending family
  return { cls,
    word: ALERT_RESULT_WORDS[normalizedResultStatus(oc.status)] || "PENDING" };
}

/* An alert record's settled outcome → class.  Thin wrapper over the ONE
   mapping above (kept as a named function because alert surfaces read the
   status off the record's `outcome` object).  A known result returns its
   verdict class, an unknown/malformed one the explicit al-unknown fallback,
   and null only while the record carries no status at all (genuinely
   unsettled) — a result colour is never gated on anything else. */
function alertOutcomeClass(oc) {
  if (!oc || oc.status == null) return null;
  return resultColorClass(oc.status);
}
/* The result line of a RESULTED alert — the two halves of the trigger,
   worded with the SAME vocabulary as the active row so the panels never
   disagree:
     the VERDICT (UNDER / OVER / PUSH / RESULT PENDING), coloured from the
     status
     the IMMUTABLE TRIGGERED LINE the verdict was settled against — the
     record's own sealed value, NEVER the opening, latest or closing market
     line — and the FINAL total it was compared with.
   This is what makes the panel reviewable: a verdict and the exact line it
   came from, side by side. */
function alertOutcomeLine(rec) {
  const oc = rec.outcome;
  // EXPLICIT UNPROVABLE-RESULT STATES: a resolved record with no verdict is
  // never an empty line — it states WHY there is no verdict (NO LINE / NO
  // FINAL) instead of rendering as a bare, unstyled row.
  if (!oc || oc.status == null) {
    const st2 = alertVerdictStateFor(oc, { resolved: !!rec.resolved_at,
      rec, onUnprovable: (kind, r) => warnUnprovableResult(
        "resulted alert", kind, r) });
    return `<div class="al-line"><span class="al-outcome"
      ${st2.kind === "noline" ? "data-noline" : ""}
      ${st2.kind === "nofinal" ? "data-nofinal" : ""}
      >${st2.word}</span>${st2.kind === "noline" && oc.final_total != null
      ? ` · Final: <span class="al-num">${
        ((v) => (v == null || !isFinite(v)) ? "–" : v.toFixed(1))(
          oc.final_total)}</span> · no line captured` : ""}</div>`;
  }
  const t = (v) => (v == null || !isFinite(v)) ? "–" : v.toFixed(1);
  const st = alertVerdictState(oc);
  const line = triggeredLineOf(rec);
  const trigger = `Triggered Line: <span class="al-trigger-line">${t(line)}</span>`;
  const fin = (oc.final_total != null)
    ? ` · Final: <span class="al-num">${t(oc.final_total)}</span>` : "";
  return `<div class="al-line"><span class="al-outcome">${st.word}</span>`
    + ` · ${trigger}${fin}</div>`;
}

/* ── THE RESULT of an alert — PENDING until the backend settles it ──
   Consumed verbatim from the game's `under_alert_outcome` block for THIS
   record's own checkpoint (the same block settlement is computed from).
     no settled status  → PENDING, NEUTRAL — an unresolved alert is never
                          coloured green or red
     settled            → UNDER (green) / OVER (red) / PUSH (neutral),
                          worded and coloured from the backend verdict
   The result is a property of the alert's OWN trigger line: the final
   total is shown against the record's sealed triggered line.  The current
   live line is NEVER used to infer or imply a result. */
function alertResultHTML(rec) {
  const oc = rec && rec.outcome;
  const st = alertVerdictStateFor(oc, { resolved: !!(rec && rec.resolved_at),
    rec, onUnprovable: (kind, r) => warnUnprovableResult(
      "active alert", kind, r) });
  if (!st || (st.cls == null && !st.kind)) {
    return `<span class="al-pending">PENDING</span>`;
  }
  if (st.cls == null) {
    return `<span class="al-pending ${st.kind === "noline" ? "al-noline"
      : st.kind === "nofinal" ? "al-nofinal" : ""}">${st.word}</span>`;
  }
  const t = (v) => (v == null || !isFinite(v)) ? "–" : v.toFixed(1);
  const word = st.word;
  const line = (rec.triggered_line != null)
    ? rec.triggered_line : oc.trigger_total;
  const fin = (oc.final_total == null) ? ""
    : ` <span class="al-result">(final ${t(oc.final_total)}`
      + ` vs triggered ${t(line)})</span>`;
  return `<span class="al-outcome">${word}</span>${fin}`;
}

function loadAlertHistory() {
  try {
    const arr = JSON.parse(localStorage.getItem(ALERT_HISTORY_KEY) || "[]");
    const list = Array.isArray(arr) ? arr : [];
    // ONE trigger record per identity (game_id|checkpoint), ever — stores
    // polluted by the pre-2026-09-13 duplicate bug are collapsed here:
    // the EARLIEST record per id IS the original trigger; later duplicates
    // are discarded, never re-created.
    const first = new Map();
    for (const r of list) {
      const prev = first.get(r.id);
      if (!prev || Date.parse(r.triggered_at || 0)
        < Date.parse(prev.triggered_at || 0)) first.set(r.id, r);
    }
    const deduped = Array.from(first.values());
    if (deduped.length !== list.length) {
      try { localStorage.setItem(ALERT_HISTORY_KEY,
        JSON.stringify(deduped.slice(-ALERT_HISTORY_MAX))); }
      catch (_) { /* storage unavailable — the in-memory list still holds */ }
    }
    UNDER_ALERTS.history = deduped;
  } catch (_) { UNDER_ALERTS.history = []; }
}
function saveAlertHistory() {
  try {
    localStorage.setItem(ALERT_HISTORY_KEY,
      JSON.stringify(UNDER_ALERTS.history.slice(-ALERT_HISTORY_MAX)));
  } catch (_) { /* storage unavailable — history stays in memory */ }
}

/* ── the cooling-off clock — DERIVED, never stored separately ─────────
   The cooldown needs no state of its own: the record already persists its
   last activation (triggered_at, then last_refire_at per re-fire), so the
   window is a pure function of the history record.  That is why it survives
   a dashboard reload and a browser restart for free — loadAlertHistory()
   restores those timestamps with the rest of the record. */
// the LAST ACTUAL ACTIVATION — first trigger, or the most recent re-fire.
// Deliberately NOT resolved_at: resolving is not an activation.
function underAlertLastActivationMs(rec) {
  if (!rec) return null;
  const t = Date.parse(rec.last_refire_at || rec.triggered_at || "");
  return isFinite(t) ? t : null;
}
// ms of cooling-off left for an identity; 0 means a re-fire is ALLOWED.
// Only a RESOLVED record can be in cooldown — an unresolved one is standing,
// not re-firing, and is never suppressed.  A record with no readable
// activation time is not suppressed either (fail open: never lose an alert
// to an unparseable timestamp).
function underAlertCooldownRemainingMs(id, now) {
  const rec = UNDER_ALERTS.history.find((r) => r.id === id);
  if (!rec || !rec.resolved_at) return 0;
  const last = underAlertLastActivationMs(rec);
  if (last == null) return 0;
  const left = UNDER_ALERT_REFIRES_COOLDOWN_MS - (now - last);
  return left > 0 ? left : 0;
}
// is the cue for THIS game's standing UNDER identity cooling off?  The
// identity is the same one reconcileUnderAlerts uses, so the cue and the
// store can never disagree about which alert is being suppressed.
function underAlertRefireCooling(g) {
  const ua = (g && g.under_alert) || {};
  if (ua.checkpoint == null) return false;
  return underAlertCooldownRemainingMs(
    underAlertId(g.game_id, ua.checkpoint), Date.now()) > 0;
}

/* ── THE TRIGGERED LINE — the live market line the alert fired against ──
   The line an alert displays is the live bookmaker O/U line the game was
   carrying when the alert's checkpoint was REACHED — i.e. the exact market
   value in force at the trigger, captured once and then IMMUTABLE.

   Its authority is the backend's own immutable trigger line — carried on
   the LIVE ALERT itself (`under_alert.trigger_line`) and, identically, on
   the per-checkpoint settlement block
   (`under_alert_outcome.by_checkpoint[checkpoint].trigger_total`); they are
   the SAME value the final result is settled against, so the line on screen
   and the verdict behind it can never disagree.  The alert's own field is
   preferred (it is one source), the settlement block is the fallback.  It
   is a live-market
   capture: the opening line, the closing line, the CURRENT live line, a
   league/state average and every calculated or reference value are NEVER
   substituted for it, and the browser never re-selects it from a line
   series of its own.

   Sealing: the first provable value wins and is never rewritten, so a line
   that moves after the trigger (187.5 → 189.5) cannot change what the
   record shows.  A record whose line the backend cannot yet prove stays
   null (rendered "–") and is filled only if it later becomes provable —
   never fabricated, never replaced by a later market value. */
const UNDER_ALERT_MARKET = "MatchTotal (O/U)";

function triggeredLineOf(one) {
  if (!one) return null;
  const v = (one.triggered_line != null) ? one.triggered_line : one.trigger_total;
  return (v == null || !isFinite(v)) ? null : v;
}
function triggeredLineFrom(g, checkpoint) {
  // the LIVE ALERT's own frozen trigger line is the authority when the
  // server reports it for THIS checkpoint — it is the same value the
  // settlement block compares the final against, carried on the alert
  // itself so the panel never has to reach for a second source
  const ua = (g && g.under_alert) || {};
  if (ua.checkpoint === checkpoint && ua.trigger_line != null
    && isFinite(ua.trigger_line)) return ua.trigger_line;
  // fallback: the backend's immutable per-checkpoint settlement block
  const oc = (g && g.under_alert_outcome) || {};
  const per = oc.by_checkpoint || null;
  return triggeredLineOf(per ? per[checkpoint] : oc);
}
function sealTriggeredLine(rec, candidate) {
  if (!rec || rec.triggered_line != null) return false;
  if (candidate == null || !isFinite(candidate)) return false;
  rec.triggered_line = candidate;
  return true;
}

/* ── THE RESULT is sealed exactly like the line it settles against ──
   A record's outcome is written ONCE from the backend's settled block and
   is then IMMUTABLE: a later poll — a re-render, a reopened record, a
   payload that (wrongly) reports a different verdict — can never rewrite
   it.  An UNSETTLED block (no status: served while the game is still
   running) is not a verdict, so it stays upgradeable and is settled from
   the payload as soon as the backend proves a final.  The ACTIVE row and
   the HISTORY row are served from this ONE sealed value, so the two can
   never disagree about the same alert. */
function sealOutcome(rec, candidate) {
  if (!rec) return false;
  if (rec.outcome && rec.outcome.status != null) return false;   // sealed
  if (!candidate || typeof candidate !== "object") return false;
  rec.outcome = Object.assign({}, candidate);
  return true;
}

/* ── AUTHORITATIVE FINAL-RESULT CORRECTION — the ONE controlled update ──
   Normal settlement is WRITE-ONCE: sealOutcome refuses every later write,
   so ordinary live polling cannot restate a settled verdict.  A verified /
   corrected game final is a DIFFERENT event and takes this explicit path —
   the only writer permitted to revise an existing settlement.

   It is deliberately narrow, and every clause is load-bearing:

     * AUTHORITATIVE ONLY — the block must come from the backend's
       game-final record of record (the scorecard's settled `game_results`
       row, `authoritative === true`).  A verdict derived from a terminal
       OBSERVATION, or any ordinary poll, is refused: polling cannot
       invoke this path.
     * REVISION ONLY — the record must ALREADY be settled.  A first
       settlement is still written once, by sealOutcome; this path never
       performs one.
     * CHANGE ONLY — an unchanged verdict is not a correction.
     * THE LINE NEVER MOVES — the corrected block must settle against the
       record's OWN immutable triggered line, and must name it.  A block
       that restates the line (or omits it) is refused outright, so a
       correction can never be used to re-point an alert at another line.
     * SAME RECORD — it revises the record in place, so no second alert
       is ever created and ACTIVE / HISTORY keep reading one sealed value.

   The verdict is the backend's (`corrected final_total` vs the immutable
   line, by the single settlement rule); the browser consumes the corrected
   status verbatim and only maps it to a colour — it never compares lines. */
function correctOutcome(rec, cand) {
  if (!rec || !cand) return false;
  if (cand.authoritative !== true) return false;              // polling can't
  if (cand.status == null || cand.final_total == null) return false;
  const prior = rec.outcome;
  if (!prior || prior.status == null) return false;           // first seal wins
  if (prior.status === cand.status
      && prior.final_total === cand.final_total) return false;  // not a revision
  const line = triggeredLineOf(cand);
  if (line == null || line !== rec.triggered_line) return false;  // same line
  rec.outcome = Object.assign({}, cand);
  rec.outcome_corrected = true;        // normal settlement vs correction
  return true;
}

/* ── ONE authority for the sealed values ──────────────────────────────
   Whatever a poll refreshed onto an ACTIVE row, its triggered line and its
   verdict belong to the HISTORY record — the same sealed values the result
   was settled from.  Called once per poll, after every writer has run, so
   the two surfaces can never disagree and a correction published onto the
   record is picked up by the active row in the SAME poll. */
function syncActiveSealed() {
  for (const [id, act] of UNDER_ALERTS.active) {
    const rec = UNDER_ALERTS.history.find((r) => r.id === id);
    if (!rec) continue;
    if (act.triggered_line !== rec.triggered_line) {
      act.triggered_line = rec.triggered_line == null
        ? null : rec.triggered_line;
    }
    if (act.outcome !== rec.outcome) act.outcome = rec.outcome || null;
  }
}

/* ═══════════════════════════════════════════════════════════════════
   Q3 BREAK UNDER ALERT (directive 2026-09-18) — a SECOND checkpoint kind.
   The Q3/Q4 break sits at exactly 75.0% progress; the backend evaluates
   the SAME production condition there (required = (frozen line − Q3-end
   score) / one quarter, STRICTLY above the game's own league average ×
   1.04) and serves it per game as `under_alert_q3_break`.  The browser
   consumes that verdict verbatim — it NEVER re-derives the condition.

   The store is deliberately SEPARATE from UNDER_ALERTS: the production
   sweep closes an active record when the checkpoint passed (75 → beyond
   75), which for the break is one tick later — same numbers, different
   identity.  Q3 records carry checkpoint "Q3_BREAK" (a string), their own
   rule stamp, their own localStorage key, and are reconciled by the same
   lifecycle (INACTIVE → ACTIVE → RESOLVED, one record per identity,
   FALSE→TRUE opens, TRUE→TRUE refreshes, TRUE→FALSE resolves, never
   deleted, never duplicated).
   ═══════════════════════════════════════════════════════════════════ */
const Q3B_ALERT_RULE_ID = "q3-break-margin-2026-09-18";
const Q3B_ALERT_HISTORY_KEY = "pz.underAlertHistoryQ3Break";
const Q3B_ALERTS = { active: new Map(), history: [] };
const q3bAlertId = (gameId) => `${gameId}|Q3_BREAK`;

function loadQ3BreakHistory() {
  try {
    const arr = JSON.parse(localStorage.getItem(Q3B_ALERT_HISTORY_KEY) || "[]");
    const list = Array.isArray(arr) ? arr : [];
    const first = new Map();
    for (const r of list) {
      const prev = first.get(r.id);
      if (!prev || Date.parse(r.triggered_at || 0)
        < Date.parse(prev.triggered_at || 0)) first.set(r.id, r);
    }
    Q3B_ALERTS.history = Array.from(first.values());
  } catch (_) { Q3B_ALERTS.history = []; }
}
function saveQ3BreakHistory() {
  try {
    localStorage.setItem(Q3B_ALERT_HISTORY_KEY,
      JSON.stringify(Q3B_ALERTS.history.slice(-ALERT_HISTORY_MAX)));
  } catch (_) { /* storage unavailable — history stays in memory */ }
}

function q3BreakValues(g, qb, labels) {
  return {
    checkpoint: qb.checkpoint,
    league: (labels && labels[g.competition_slug]) || g.competition_slug || "—",
    competition_slug: g.competition_slug || null,
    home_team: g.home_team || "",
    away_team: g.away_team || "",
    // the condition's OWN numbers, served by the backend and consumed
    // verbatim — never recomputed here
    score_at_trigger: qb.score_at_trigger,
    triggered_line: qb.triggered_line,
    remaining_minutes: qb.remaining_minutes,
    required_pts_per_min: qb.required_pts_per_min,
    league_average_pace: qb.league_average_pace,
    pace_gap: qb.gap,
    required_vs_league_avg_pct: qb.league_average_pace
      ? (qb.required_pts_per_min - qb.league_average_pace)
        / qb.league_average_pace * 100 : null,
    trigger_progress: qb.trigger_progress,
    trigger_captured_at: qb.trigger_captured_at,
    outcome: ((g.under_alert_outcome || {}).by_checkpoint || {})["Q3_BREAK"]
      || null,
  };
}

function reconcileQ3BreakAlerts(games, labels) {
  const now = Date.now();
  const trueNow = new Set();
  // game-over lifecycle reconciliation — the SAME audit §9 shape as the
  // production store: consumes the backend's authoritative state verdict,
  // can only CLOSE, never decides eligibility.
  const gameOverIds = new Set();
  for (const g of games || []) {
    const reason = String((g && g.live_reason) || "");
    const over = (g && (g.status === "ended" || g.live === false
      || reason === "game_finished" || reason.startsWith("terminal_")));
    if (over) gameOverIds.add(g.game_id);
  }
  for (const [id, act] of Array.from(Q3B_ALERTS.active)) {
    if (!gameOverIds.has(act.game_id)) continue;
    q3Close(id, act, { live: false, reason: "game_finished" }, now);
  }
  for (const g of games || []) {
    const qb = g.under_alert_q3_break || {};
    const gameOver = gameOverIds.has(g.game_id);
    const ok = qb.checkpoint === "Q3_BREAK" && qb.active === true && !gameOver;
    if (!ok) continue;
    const id = q3bAlertId(g.game_id);
    trueNow.add(id);
    const vals = q3BreakValues(g, qb, labels);
    const act = Q3B_ALERTS.active.get(id);
    if (act) {
      // TRUE → TRUE — refresh the ACTIVE display values only; the history
      // record keeps its original trigger snapshot untouched
      Object.assign(act, vals);
      act.updated_at = new Date(now).toISOString();
      continue;
    }
    // FALSE → TRUE — ONE record per identity, EVER: reopen resolved ones,
    // open only brand-new identities (sealed line, sealed verdict)
    let rec = Q3B_ALERTS.history.find((r) => r.id === id);
    if (!rec) {
      rec = Object.assign({
        id, game_id: g.game_id,
        triggered_at: new Date(now).toISOString(),
        triggered_line: null,
        resolved_at: null, duration_ms: null, resolved_reason: null,
        alert_rule: Q3B_ALERT_RULE_ID,
      }, vals);
      sealTriggeredLine(rec, vals.triggered_line);
      sealOutcome(rec, vals.outcome);
      Q3B_ALERTS.history.push(rec);
      saveQ3BreakHistory();
    } else if (rec.resolved_at) {
      // RE-FIRE TAG (policy 2026-09-20): same rule as the 75% records —
      // a re-armed Q3 break is counted on the SAME record, never a new one.
      rec.refire_count = (rec.refire_count || 0) + 1;
      rec.last_refire_at = new Date(now).toISOString();
      rec.resolved_at = null;
      rec.duration_ms = null;
      rec.resolved_reason = null;
      saveQ3BreakHistory();
    }
    sealTriggeredLine(rec, vals.triggered_line);
    sealOutcome(rec, vals.outcome);
    Q3B_ALERTS.active.set(id, Object.assign({
      id, game_id: g.game_id, triggered_at: rec.triggered_at,
      updated_at: new Date(now).toISOString(),
    }, vals, {
      triggered_line: rec.triggered_line == null ? null : rec.triggered_line,
      outcome: rec.outcome || null,
    }));
  }
  // TRUE → FALSE — resolve; history is never removed
  for (const [id, act] of Array.from(Q3B_ALERTS.active)) {
    if (trueNow.has(id)) continue;
    q3Close(id, act, null, now);
  }
  q3SyncActiveSealed();
}

function q3SyncActiveSealed() {
  for (const [id, act] of Q3B_ALERTS.active) {
    const rec = Q3B_ALERTS.history.find((r) => r.id === id);
    if (!rec) continue;
    if (act.triggered_line !== rec.triggered_line) {
      act.triggered_line = rec.triggered_line == null
        ? null : rec.triggered_line;
    }
    if (act.outcome !== rec.outcome) act.outcome = rec.outcome || null;
  }
}

function q3Close(id, act, game, now) {
  Q3B_ALERTS.active.delete(id);
  const rec = Q3B_ALERTS.history.find((r) => r.id === id && !r.resolved_at);
  if (!rec) return;
  let reason = "condition_false";
  if (!game) reason = "no_longer_monitored";
  else if (!game.live) reason = game.reason || "not_live";
  rec.resolved_at = new Date(now).toISOString();
  rec.duration_ms = now - Date.parse(act.triggered_at);
  rec.resolved_reason = reason;
  let oc = act.outcome || null;
  if (oc) {
    if (oc.final_total == null && oc.status != null) {
      oc = Object.assign({}, oc, {
        resolved_at: rec.resolved_at, duration_ms: rec.duration_ms });
    } else if (oc.duration_ms == null) {
      oc = Object.assign({}, oc, { duration_ms: rec.duration_ms });
    }
  }
  sealOutcome(rec, oc);
  sealTriggeredLine(rec, act.triggered_line != null
    ? act.triggered_line : triggeredLineOf(oc));
  saveQ3BreakHistory();
}

/* FINAL OUTCOME delivery for Q3 BREAK records — the SAME seal, the SAME
   per-checkpoint authority (by_checkpoint["Q3_BREAK"]), consumed from the
   same poll and the same out-of-window hydration. */
function applyQ3BreakOutcomes(games) {
  let changed = false;
  for (const g of games || []) {
    const ocBlock = g.under_alert_outcome;
    if (!ocBlock) continue;
    const one = (ocBlock.by_checkpoint || {})["Q3_BREAK"];
    if (!one) continue;
    const auth = ocBlock.authoritative === true;
    for (const r of Q3B_ALERTS.history) {
      if (r.game_id !== g.game_id) continue;
      if (sealTriggeredLine(r, triggeredLineOf(one))) changed = true;
      if (one.status == null) continue;
      const merged = Object.assign({}, one, { authoritative: auth },
        (r.duration_ms != null && one.duration_ms == null)
          ? { duration_ms: r.duration_ms } : {});
      if (sealOutcome(r, merged)) changed = true;
      if (correctOutcome(r, merged)) changed = true;
    }
  }
  if (changed) saveQ3BreakHistory();
}

function q3ActiveRowHTML(a) {
  const ocClass = alertOutcomeClass(a.outcome);
  return `
    <li class="al-row${ocClass ? " " + ocClass : ""}"
        data-game-id="${esc(a.game_id)}" role="button" tabindex="0"
        title="Reveal this game's card">
      <div class="al-headline">🔥 UNDER ALERT — Q3 BREAK${a.triggered_at ? `<span class="alc-ts">${fmtTime(a.triggered_at)}</span>` : ""}</div>
      <div class="al-ident">${a.home_team || a.away_team
        ? `${esc(a.home_team)} vs ${esc(a.away_team)}` : alertIdent(a)}</div>
      ${alertGameMetaHTML(a)}
      <div class="alc-facts">
        <span class="alc-fact">Triggered Line: <span class="al-trigger-line">${num1(a.triggered_line)}</span></span>
        <span class="alc-fact">Triggered: <span class="al-num">${fmtTime(a.triggered_at)}</span></span>
        <span class="alc-fact">Score at Trigger: <span class="al-num">${num1(a.score_at_trigger)}</span></span>
        <span class="alc-fact">Required: <span class="al-num">${num2(a.required_pts_per_min)}</span></span>
        <span class="alc-fact">Gap: <span class="al-neg">${num2(a.pace_gap)}</span></span>
      </div>
      <div class="al-line">Result: ${alertResultHTML(a)}</div>
      <details class="alc-more"><summary>DETAILS ▸</summary>
        <div class="al-line">League: <span class="al-num">${esc(a.league)}</span> | Market: <span class="al-num">${UNDER_ALERT_MARKET}</span> | State: <span class="al-num">ACTIVE</span></div>
        <div class="al-line">League Avg: <span class="al-num">${num2(a.league_average_pace)}</span> <span class="muted">· required ${num1(a.required_vs_league_avg_pct)}% above league avg</span></div>
      </details>
    </li>`;
}

function q3HistoryRowHTML(rec) {
  const running = !rec.resolved_at;
  const dur = running ? (Date.now() - Date.parse(rec.triggered_at)) : rec.duration_ms;
  const ocClass = alertOutcomeClass(rec.outcome);
  return `
    <li class="al-row${running ? "" : " al-resolved"}${ocClass ? " " + ocClass : ""}">
      <div class="al-ident">[Q3 BREAK] ${esc(rec.league)} | Game ${gameIdLinkHTML(rec.game_id, gameSourceUrl(rec.game_id))}${rec.triggered_at ? ` <span class="alc-ts">${fmtTime(rec.triggered_at)}</span>` : ""}</div>
      ${(rec.home_team || rec.away_team)
        ? `<div class="al-ident al-teams">${esc(rec.home_team)} vs ${esc(rec.away_team)}</div>` : ""}
      ${rec.alert_rule !== Q3B_ALERT_RULE_ID
        ? `<div class="al-audit">AUDIT · triggered under the superseded condition — not a validated alert under the current rule</div>` : ""}
      ${(rec.refire_count)
        ? `<div class="al-refire">RE-FIRED ×${rec.refire_count}${rec.last_refire_at ? ` · last ${fmtTime(rec.last_refire_at)}` : ""} · re-arms are monitoring events — the bet and its settle line stay pinned to the FIRST trigger</div>` : ""}
      <div class="al-times">
        <span>Triggered: ${fmtTime(rec.triggered_at)}</span>
        <span>Ended: ${running ? "—" : fmtTime(rec.resolved_at)}</span>
        <span>Duration: ${fmtDuration(dur)}${running ? ` <span class="al-running">(still active)</span>` : ""}</span>
      </div>
      <div class="al-line">Score at Trigger: <span class="al-num">${num1(rec.score_at_trigger)}</span> | Required: <span class="al-num">${num2(rec.required_pts_per_min)}</span> | Avg: <span class="al-num">${num2(rec.league_average_pace)}</span></div>
      <div class="al-line">Strength: <span class="al-num">${esc(marginBand(rec.required_pts_per_min, rec.league_average_pace) || "–")}</span> <span class="muted">· required vs league-avg band (higher = stronger condition)</span></div>
      ${alertOutcomeLine(rec)}
    </li>`;
}

// Every value comes from the authoritative /live payload — the game's own
// `under_alert` block, evaluated server-side.  Nothing is scraped back out
// of the rendered page, nothing is recalculated here, and the condition is
// never re-derived: `pace_gap` in particular is the server's own field, so
// the gap on screen and the verdict behind it come from one computation.
function underAlertValues(g, ua, labels) {
  const actual = ua.actual_pace;
  const required = ua.required_pace;
  const avg = ua.league_average_pace;
  return {
    checkpoint: ua.checkpoint,
    league: (labels && labels[g.competition_slug]) || g.competition_slug || "—",
    competition_slug: g.competition_slug || null,
    // canonical team names (already normalized upstream — never touched here)
    home_team: g.home_team || "",
    away_team: g.away_team || "",
    actual_pace: actual,
    required_pace: required,
    league_average_pace: avg,
    league_reference_games: ua.league_reference_games,
    pace_gap: ua.pace_gap,
    required_vs_league_avg_pct: avg ? (required - avg) / avg * 100 : null,
    actual_vs_required_pct: required ? (actual - required) / required * 100 : null,
    progress_pct: (g.projector || {}).progress_pct,
    // the FROZEN trigger line the server reports on the alert itself — the
    // market total in force at the trigger, refreshed never (sealed via
    // sealTriggeredLine).  Null while the backend cannot prove it.
    trigger_line: (ua.trigger_line != null && isFinite(ua.trigger_line))
      ? ua.trigger_line : null,
    trigger_progress: ua.trigger_progress,
    trigger_captured_at: ua.trigger_captured_at,
    // the CURRENT live market line — explicitly a SEPARATE, moving value,
    // never substituted for the trigger line
    current_line: (g.market && g.market.total_line != null
      && isFinite(g.market.total_line)) ? g.market.total_line : null,
    // per-checkpoint final-outcome block, consumed verbatim (see
    // alertOutcomeClass) — null while the game has no final result
    outcome: (g.under_alert_outcome || {}).by_checkpoint
      ? (g.under_alert_outcome.by_checkpoint[ua.checkpoint] || null)
      : (g.under_alert_outcome || null),
    // HISTORICAL_UNDER_FINGERPRINT_C5 (authorization 2026-09-21) — the
    // backend's three-state verdict (TRUE / FALSE / UNAVAILABLE) consumed
    // verbatim: an ENRICHMENT LABEL on this alert, never part of the
    // condition, never a second alert source.  Sealed onto the history
    // record with the rest of the trigger snapshot by Object.assign.
    fingerprint: g.under_alert_fingerprint || null,
  };
}

/* HISTORICAL UNDER FINGERPRINT LINES (authorization 2026-09-21) — the
   approved context set C1..C6 + R2, consumed verbatim from the backend's
   three-state evaluation.  The fired fingerprints are listed beside the
   alert (HISTORICAL FINGERPRINTS: N, one ✓ per fired key); a fingerprint
   with unprovable data renders UNAVAILABLE honestly, never as a pass.
   Pure display: the layer never creates, suppresses or re-fires an alert
   and fingerprint_count is never a threshold here. */
const FINGERPRINT_KEYS = ["C1", "C3", "C5", "R2"];
const FINGERPRINT_LABELS = {
  C1: "Required pace 1.10–1.20x league avg",
  C3: "Required pace >1.04x + Q3 below average",
  C5: "Required pace >1.10x + Q3 below average",
  R2: "Q3 <0.90x league Q3 average",
};

function fingerprintLineHTML(fp) {
  if (!fp) return "";
  const xx = (x) => (x == null || !isFinite(x)) ? "–" : `${x.toFixed(2)}x`;
  // LEGACY records — history snapshots sealed before the layer shipped
  // carry only the C5 block.  Render that shape as it was served; it is
  // never re-derived and never upgraded in place.
  if (fp.fingerprint_count == null) {
    const st = fp.fingerprint_c5 || "UNAVAILABLE";
    return `<div class="al-line al-fingerprint">Historical Fingerprint: <span class="al-num">C5</span>` +
      ` <span class="muted">(${esc(st)})</span>` +
      ` | Required/Avg: <span class="al-num">${xx(fp.fingerprint_c5_req_ratio)}</span>` +
      ` <span class="muted">(req ${num2(fp.required_pts_per_min)} vs avg ${num2(fp.league_average_pace)})</span>` +
      ` | Q3 Ratio: <span class="al-num">${xx(fp.fingerprint_c5_q3_ratio)}</span>` +
      ` <span class="muted">(Q3 ${num2(fp.q3_ppm)} vs league ${num2(fp.q3_league_avg)} pts/min)</span></div>`;
  }
  // the layer block — count + the exact fired fingerprints
  const fired = Array.isArray(fp.fingerprints_fired) ? fp.fingerprints_fired : [];
  const unavailable = FINGERPRINT_KEYS
    .filter((k) => fp[`fingerprint_${k.toLowerCase()}`] === "UNAVAILABLE");
  const firedHTML = fired.map((k) =>
    `<div class="al-line al-fingerprint al-fp-fired">✓ ${esc(k)} — ${esc(FINGERPRINT_LABELS[k] || k)}</div>`).join("");
  // unprovable data is REPORTED, never silently absorbed into the count
  const unavailHTML = unavailable.length
    ? `<div class="al-line al-fingerprint muted">UNAVAILABLE: ${unavailable.map((k) => esc(k)).join(", ")} <span class="muted">· operands missing — never treated as TRUE</span></div>`
    : "";
  return `<div class="al-line al-fingerprint">HISTORICAL FINGERPRINTS: <span class="al-num">${fp.fingerprint_count}</span></div>` +
    firedHTML + unavailHTML +
    `<div class="al-line al-fingerprint muted">Required/Avg: <span class="al-num">${xx(fp.req_ratio)}</span>` +
    ` | Q3 Ratio: <span class="al-num">${xx(fp.q3_ratio)}</span>` +
    ` | Recent-3min vs Game: <span class="al-num">${fp.recent3_minus_act == null ? "–" : num2(fp.recent3_minus_act)}</span> pts/min</div>`;
}

function reconcileUnderAlerts(games, labels) {
  const now = Date.now();
  const held = new Map();     // game_id -> this poll's live/phase verdict
  const trueNow = new Set();  // identities whose condition is TRUE now

  // AUTHORITATIVE GAME OVER (audit 2026-09-16 §9): a game the payload
  // itself marks finished can never host a standing alert, whatever a
  // delayed alert verdict says.  Collect the ids whose authoritative
  // state is over — status ended, backend live flag false with a
  // terminal reason, or game absent from this poll's live set — and
  // close their ACTIVE records BEFORE the verdict-based pass.
  // RECONCILIATION with requirement N (2026-09-14): this is NOT a second
  // eligibility gate — N forbids re-deciding ELIGIBILITY (gate/market
  // conditions) in the browser; game-over LIFECYCLE reconciliation
  // consumes only the backend's own authoritative state verdict
  // (g.status / g.live / g.live_reason), can only ever CLOSE (never
  // open or suppress a live game's alert), and is exactly what §9
  // directs: an ended alert must stop rendering as ACTIVE even when the
  // verdict flip has not yet been delivered by a later poll.
  const gameOverIds = new Set();
  for (const g of games || []) {
    const reason = String((g && g.live_reason) || "");
    const over = (g && (g.status === "ended" || g.live === false
      || reason === "game_finished" || reason.startsWith("terminal_")));
    if (over) gameOverIds.add(g.game_id);
  }
  for (const [id, act] of Array.from(UNDER_ALERTS.active)) {
    if (!gameOverIds.has(act.game_id)) continue;
    closeUnderAlert(id, act, { live: false, reason: "game_finished" }, now);
  }

  for (const g of games || []) {
    // the server's verdict for this poll, consumed verbatim
    const ua = g.under_alert || {};
    const cp = ua.checkpoint;
    // THE ONE AUTHORISED RULE (directive 2026-09-14): an already-computed
    // authoritative under_alert.active decides everything.  The browser does
    // NOT re-derive eligibility and does NOT consult the separate backend
    // _alert_gate — the alert engine has already folded the genuinely-live
    // and LIVE-market gates into `active`, so a second decision here could
    // only ever SUPPRESS a real alert.  A null checkpoint means the game has
    // not reached the 75% trigger yet (or has no resolvable progress), so
    // there is nothing to attribute.
    // EXCEPTION (audit 2026-09-16 §9): a game the authoritative state marks
    // OVER is never re-opened by an alert verdict — the pass above closed it
    // and the per-game loop below must not resurrect it.  This is lifecycle
    // reconciliation, not a second eligibility decision: it consumes only
    // the backend's authoritative live/state verdict and can only CLOSE.
    const gameOver = gameOverIds.has(g.game_id);
    const ok = cp != null && ua.active === true && !gameOver;
    held.set(g.game_id, {
      live: ok,
      // Why the record is not standing RIGHT NOW — the server's own
      // vocabulary (live / market reasons), else the condition simply not
      // being true.  REPORTING ONLY: it never gates the decision above.
      reason: ok ? null
        : (g.live_reason
           || (g.under_alert_eligibility && g.under_alert_eligibility.reason)
           || "condition_false"),
      checkpoint: cp,
      ok,
    });
    if (!ok) continue;

    const id = underAlertId(g.game_id, cp);
    const act = UNDER_ALERTS.active.get(id);
    // RE-FIRE COOLING-OFF (policy 2026-09-20).  A record that is RESOLVED
    // and whose last activation is inside the cooldown stays resolved: no
    // reopen, no refire_count, no last_refire_at, no cue, no new record.
    // The condition may keep reading TRUE on every later poll and the
    // suppression simply re-evaluates until the window elapses.  This is NOT
    // a second eligibility decision — `ok` above already consumed the
    // backend's authoritative verdict verbatim, and this only decides WHEN a
    // repeat of a decision already made may be shown again.  A standing
    // alert (act) and a first activation (no record) are never suppressed.
    if (!act && underAlertCooldownRemainingMs(id, now) > 0) continue;
    trueNow.add(id);
    const vals = underAlertValues(g, ua, labels);
    // the trigger line this poll reports for THIS record's own checkpoint —
    // sealed onto the record, never refreshed by a later poll (see
    // sealTriggeredLine)
    const lineNow = triggeredLineFrom(g, cp);
    if (act) {
      // TRUE → TRUE — refresh what the ACTIVE panel shows.  The history
      // record keeps its original trigger snapshot untouched; the sealed
      // line and verdict are re-published from it by syncActiveSealed()
      // once every writer for this poll has run.
      Object.assign(act, vals);
      act.updated_at = new Date(now).toISOString();
      continue;
    }
    // FALSE → TRUE — ONE trigger record per identity (game_id|checkpoint),
    // EVER.  Resume the existing record whether it is unresolved (reload,
    // missed poll) or resolved (a transient flicker inside the same
    // checkpoint — a gate flutter, a progress-boundary jitter — must never
    // stack a second, third, fourth record onto the first).  Only a
    // brand-new identity opens a record, stamped with the rule that
    // created it.  The original trigger snapshot (triggered_at, paces,
    // team names, rule stamp, triggered line) is never rewritten by a
    // reopen.
    let rec = UNDER_ALERTS.history.find((r) => r.id === id);
    if (!rec) {
      rec = Object.assign({
        id, game_id: g.game_id,
        triggered_at: new Date(now).toISOString(),
        // present-but-null until the backend can prove it — never absent,
        // so "unprovable" is distinguishable from "not tracked"
        triggered_line: null,
        resolved_at: null, duration_ms: null, resolved_reason: null,
        alert_rule: ALERT_RULE_ID,
      }, vals);
      // the line and the verdict are captured with the SAME trigger
      // snapshot as the paces — sealed here, sealed for the record's life
      sealTriggeredLine(rec, lineNow);
      sealOutcome(rec, vals.outcome);
      UNDER_ALERTS.history.push(rec);
      saveAlertHistory();
    } else if (rec.resolved_at) {
      // same identity re-firing: reopen the SAME record — the checkpoint
      // itself never drifts, and no duplicate history is created.
      // RE-FIRE TAG (policy 2026-09-20): a re-armed activation is a
      // monitoring event, never a second bet — count it and stamp when,
      // so the panel shows which records re-fired without inventing a
      // second record or a second settle line.
      rec.refire_count = (rec.refire_count || 0) + 1;
      rec.last_refire_at = new Date(now).toISOString();
      rec.resolved_at = null;
      rec.duration_ms = null;
      rec.resolved_reason = null;
      saveAlertHistory();
    }
    sealTriggeredLine(rec, lineNow);
    sealOutcome(rec, vals.outcome);
    UNDER_ALERTS.active.set(id, Object.assign({
      id, game_id: g.game_id, triggered_at: rec.triggered_at,
      updated_at: new Date(now).toISOString(),
    }, vals, {
      // the two sealed values are the RECORD's — the active row consumes
      // them, never this poll's copy of them
      triggered_line: rec.triggered_line == null ? null : rec.triggered_line,
      outcome: rec.outcome || null,
    }));
  }

  // TRUE → FALSE — anything whose condition is not TRUE on THIS poll
  // leaves the active store; its history record is marked RESOLVED and
  // is never removed.
  for (const [id, act] of Array.from(UNDER_ALERTS.active)) {
    if (trueNow.has(id)) continue;
    closeUnderAlert(id, act, held.get(act.game_id), now);
  }
  backfillTeamNames(games);
  applyFinalOutcomes(games);
  // ...and finally hand every ACTIVE row the RECORD's sealed values, so the
  // two surfaces read one authority for this poll
  syncActiveSealed();
}

/* LEGACY records — records created before team names were captured at
   trigger time carry no home/away.  Names are FROZEN in the trigger
   snapshot for every record that has them; a record WITHOUT them may be
   filled exactly once from the backend's canonical identity for that
   EXACT game_id (the same canonical data the live payload serves, already
   Betual-normalized upstream).  Never guessed, never overwritten, never
   re-derived later: once set, the record is as self-contained as any new
   one.  A record the backend cannot safely resolve keeps no names and
   renders the Game <id> fallback. */
function backfillTeamNames(games) {
  let changed = false;
  for (const g of games || []) {
    if (!g || !g.game_id) continue;
    const h = g.home_team || "", a = g.away_team || "";
    if (!h && !a) continue;
    for (const r of UNDER_ALERTS.history) {
      if (r.game_id !== g.game_id) continue;
      if (r.home_team || r.away_team) continue;   // frozen — never touched
      r.home_team = h;
      r.away_team = a;
      changed = true;
    }
  }
  if (changed) saveAlertHistory();
}

/* FINAL OUTCOME delivery — backend-computed, trigger snapshot untouched.
   A game's alert can resolve (condition false) while the game continues;
   the final result only exists once the game finishes.  A record whose
   outcome is still UNSETTLED (no status: the per-checkpoint block served
   while the game was live, or a block sealed at resolution while the game
   had no final yet) is settled from the payload as soon as the backend
   proves a final — that is how every alert that closes before its game
   ends still reaches its verdict.  Once SETTLED, ordinary polling can no
   longer touch the verdict; the ONLY later writer is correctOutcome, the
   controlled correction path, and it fires solely on the backend's
   authoritative final.  The trigger snapshot fields (actual/required/
   pace/line values) are never touched by either. */
function applyFinalOutcomes(games) {
  let changed = false;
  for (const g of games || []) {
    const ocBlock = g.under_alert_outcome;
    if (!ocBlock) continue;
    const per = ocBlock.by_checkpoint || null;
    // the block's own provenance — carried top-level, shared by every
    // checkpoint (it describes the FINAL, not a line)
    const auth = ocBlock.authoritative === true;
    for (const r of UNDER_ALERTS.history) {
      if (r.game_id !== g.game_id) continue;
      const one = per ? per[r.checkpoint] : ocBlock;
      if (!one) continue;
      // the trigger line is provable the moment the block carries it, so it
      // is sealed here whether or not a verdict exists yet — once, never
      // rewritten
      if (sealTriggeredLine(r, triggeredLineOf(one))) changed = true;
      if (one.status == null) continue;
      const merged = Object.assign({}, one,
        { authoritative: auth },
        (r.duration_ms != null && one.duration_ms == null)
          ? { duration_ms: r.duration_ms } : {});
      // the ONE seal: a settled verdict is never recomputed or overwritten;
      // an unsettled record is settled here as soon as the backend proves a
      // final (that is how an alert that closed before its game ended still
      // reaches its verdict)
      if (sealOutcome(r, merged)) changed = true;
      // ...and the ONE controlled revision, for a verified/corrected final
      if (correctOutcome(r, merged)) changed = true;
    }
  }
  if (changed) saveAlertHistory();
}

function closeUnderAlert(id, act, game, now) {
  UNDER_ALERTS.active.delete(id);
  const rec = UNDER_ALERTS.history.find((r) => r.id === id && !r.resolved_at);
  if (!rec) return;
  let reason = "condition_false";
  if (!game) reason = "no_longer_monitored";
  else if (!game.live) reason = game.reason || "not_live";
  else if (game.checkpoint != null && game.checkpoint > act.checkpoint) {
    reason = "checkpoint_passed";
  }
  rec.resolved_at = new Date(now).toISOString();
  rec.duration_ms = now - Date.parse(act.triggered_at);
  rec.resolved_reason = reason;
  // optional resolution values — the trigger snapshot above is never
  // overwritten by them.
  rec.final_actual_pace = act.actual_pace;
  rec.final_required_pace = act.required_pace;
  rec.final_pace_gap = act.pace_gap;
  // FINAL OUTCOME — sealed once at resolution, never recomputed.  If the
  // backend already computed the final verdict (game finished between
  // polls) it is kept verbatim and only the local duration is filled in;
  // a trigger-only block (game vanished before a final existed) is
  // stamped with the local resolution time.  A null status renders as
  // the legacy look, never as a colored outcome — and is upgraded to the
  // real verdict later, by the same seal, once the backend proves it.
  let oc = act.outcome || null;
  if (oc) {
    if (oc.final_total == null && oc.status != null) {
      oc = Object.assign({}, oc, {
        resolved_at: rec.resolved_at, duration_ms: rec.duration_ms });
    } else if (oc.duration_ms == null) {
      oc = Object.assign({}, oc, { duration_ms: rec.duration_ms });
    }
  }
  sealOutcome(rec, oc);
  // the trigger line travels with the settled record exactly as the trigger
  // snapshot does — sealed at the first provable value, never rewritten
  sealTriggeredLine(rec, act.triggered_line != null
    ? act.triggered_line : triggeredLineOf(oc));
  saveAlertHistory();
}

// ---- clickable game id -------------------------------------------------------
// Link only when the live payload has this fixture's canonical PokerBet URL.
// Constructing an event URL from the numeric id alone needs the correct
// competition path too; a hardcoded path can silently open a different fixture.
function gameUrlFor(gameId, sourceUrl) {
  const u = String(sourceUrl || "").trim();
  if (!/^https?:\/\//i.test(u)) return "";
  return u;
}
function gameIdLinkHTML(gameId, sourceUrl, label) {
  const text = label == null ? String(gameId == null ? "" : gameId) : String(label);
  const url = gameUrlFor(gameId, sourceUrl);
  if (!url) return esc(text);
  return `<a class="gid-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer"`
    + ` title="open game ${esc(String(gameId == null ? "" : gameId))} on PokerBet">${esc(text)}</a>`;
}
// the live game object for an alert/ledger record (source_url lives there)
function gameSourceUrl(gameId) {
  try {
    const g = typeof alertGameLookup === "function" ? alertGameLookup({ game_id: gameId }) : null;
    return g && g.source_url ? g.source_url : "";
  } catch (e) { return ""; }
}
const alertIdent = (r) => `${esc(r.league)} | Game ${gameIdLinkHTML(r.game_id, gameSourceUrl(r.game_id))}`;

/* ── LIVE ALERTS — compact rows ─────────────────────────────────────────
   The panel answers "what is firing NOW" and sits directly above the game
   grid, so a row carries ONLY what the operator needs to triage it: the
   alert's own sealed values, plus the CURRENT score / period / clock of the
   game it belongs to.  Those three are read from the SAME live payload the
   cards render from, matched by CANONICAL game_id (never team names), and a
   field the payload does not carry is omitted — never invented.

   Everything else the alert knows (league, market, current line, trigger
   time, actual pace, strength band, fingerprints) stays available under the
   row's own DETAILS ▸ disclosure: the panel is compact by default and deep
   when opened, and no analytical information is deleted.

   Clicking a row reveals that game's card in the grid (scroll + emphasis).
   It never navigates, never reloads, and never touches a data stream. */
let ALERT_GAME_INDEX = Object.create(null);
function indexGamesById(games) {
  const map = Object.create(null);
  for (const g of games || []) {
    if (g && g.game_id != null) map[String(g.game_id)] = g;
  }
  return map;
}
function alertGameOf(rec) {
  return (rec && rec.game_id != null)
    ? ALERT_GAME_INDEX[String(rec.game_id)] || null : null;
}
/* score / period / clock for an alert row — from the game, else "" */
function alertGameMetaHTML(rec) {
  const g = alertGameOf(rec);
  if (!g) return "";
  const score = (g.home_score != null && g.away_score != null)
    ? `<span class="alc-score"><b>${g.home_score}</b> — <b>${g.away_score}</b></span>`
    : "";
  const period = g.period_label || (g.quarter ? "Q" + g.quarter : "");
  const qc = [period, g.clock].filter(Boolean).join(" ");
  const clock = qc ? `<span class="alc-clock">${esc(qc)}</span>` : "";
  if (!score && !clock) return "";
  return `<div class="alc-meta">${score}${clock}</div>`;
}

/* one compact alert row — the SHARED anatomy for both checkpoint kinds, so
   the panel always reads as a single list. */

function activeAlertsHTML() {
  const rows = Array.from(UNDER_ALERTS.active.values())
    .sort((a, b) => b.checkpoint - a.checkpoint);
  // Q3 BREAK records (directive 2026-09-18) render in the SAME panel — the
  // actionable surface is one panel, with one row anatomy per checkpoint
  // kind.  An empty Q3 store changes nothing for the existing rows.
  const q3rows = Array.from(Q3B_ALERTS.active.values())
    .sort((a, b) => String(a.triggered_at).localeCompare(String(b.triggered_at)));
  if (!rows.length && !q3rows.length) {
    return `<div class="alerts-empty">No active UNDER alerts</div>`;
  }
  // The verdict word and its colour come from alertResultHTML (the ONE
  // result renderer, shared with the history line), so a row is coloured
  // ONLY by a SETTLED result and reads its line from the record's own
  // sealed triggered_line — an unresolved alert keeps the default look.
  return `<ul class="al-list">` + rows.map((a) => {
    const ocClass = alertOutcomeClass(a.outcome);
    return `
    <li class="al-row${ocClass ? " " + ocClass : ""}"
        data-game-id="${esc(a.game_id)}" role="button" tabindex="0"
        title="Reveal this game's card">
      <div class="al-headline">🔥 UNDER ALERT — ${a.checkpoint}%${a.triggered_at ? `<span class="alc-ts">${fmtTime(a.triggered_at)}</span>` : ""}</div>
      <div class="al-ident">${a.home_team || a.away_team
        ? `${esc(a.home_team)} vs ${esc(a.away_team)}` : alertIdent(a)}</div>
      ${alertGameMetaHTML(a)}
      <div class="alc-facts">
        <span class="alc-fact">Triggered Line: <span class="al-trigger-line">${num1(a.triggered_line)}</span></span>
        <span class="alc-fact">Actual: <span class="al-num">${num2(a.actual_pace)}</span></span>
        <span class="alc-fact">Required: <span class="al-num">${num2(a.required_pace)}</span></span>
        <span class="alc-fact">League Avg: <span class="al-num">${num2(a.league_average_pace)}</span></span>
        <span class="alc-fact">Gap: <span class="al-neg">${num2(a.pace_gap)}</span></span>
      </div>
      ${paceMetricsHTML(a)}
      <div class="al-line">Result: ${alertResultHTML(a)}</div>
      <details class="alc-more"><summary>DETAILS ▸</summary>
        <div class="al-line">League: <span class="al-num">${esc(a.league)}</span> | Market: <span class="al-num">${UNDER_ALERT_MARKET}</span></div>
        <div class="al-line">Triggered: <span class="al-num">${fmtTime(a.triggered_at)}</span> | State: <span class="al-num">ACTIVE</span></div>
        ${a.current_line != null
          ? `<div class="al-line">Current Line: <span class="al-num">${num1(a.current_line)}</span> <span class="muted">· live market now (may move)</span></div>`
          : ""}
        <div class="al-line">Strength: <span class="al-num">${esc(marginBand(a.required_pace, a.league_average_pace) || "–")}</span> <span class="muted">· required vs league-avg band</span></div>
        <div class="al-line">Gap detail: <span class="muted">${num1(a.actual_vs_required_pct)}% vs required · ${num1(a.required_vs_league_avg_pct)}% vs avg</span></div>
        ${fingerprintLineHTML(a.fingerprint)}
      </details>
    </li>`;
  }).join("") + q3rows.map(q3ActiveRowHTML).join("") + `</ul>`;
}

/* Trigger strength — the required/league-avg margin reduced to the four
   audited bands (analysis_filter_backtest_euro_autopsy_2026-09-20 §A): the
   descriptive outcome concentrates monotonically in the higher bands, so
   the band is the single most informative number on the row.  Pure. */
function marginBand(required, avg) {
  if (required == null || avg == null || !isFinite(required)
    || !isFinite(avg) || avg <= 0) return null;
  const m = required / avg;
  if (m >= 1.35) return "≥1.35";
  if (m >= 1.20) return "1.20–1.35";
  if (m >= 1.10) return "1.10–1.20";
  return "<1.10";
}

/* The verdict glyph — a NON-COLOUR indication of the SAME verdict the row
   already carries, so a result state never depends on colour alone
   (directive §23).  It is derived from the ONE classifier that colours the
   row, so glyph and colour can never disagree; an unsettled or neutral
   verdict claims nothing. */
function outcomeGlyph(oc) {
  const cls = alertOutcomeClass(oc);
  return cls === "al-under" ? "✓" : cls === "al-over" ? "✕" : "";
}

/* A RESULTS row is COMPACT by default: the settled verdict (word + glyph,
   coloured by the row's own class), the game, and the verdict's own
   triggered line against its final total.  Everything the record also
   carries — timings, actual/required/avg, strength band, post-trigger
   movement, fingerprints — stays under the row's own DETAILS ▸ disclosure,
   so nothing is dropped from the review surface. */
function historyRowHTML(rec) {
  const running = !rec.resolved_at;
  const dur = running ? (Date.now() - Date.parse(rec.triggered_at)) : rec.duration_ms;
  // final values are shown only when they actually moved after the trigger
  const moved = !running && (rec.final_actual_pace !== rec.actual_pace
    || rec.final_required_pace !== rec.required_pace);
  const ocClass = alertOutcomeClass(rec.outcome);
  const st = alertVerdictState(rec.outcome || null);
  return `
    <li class="al-row${running ? "" : " al-resolved"}${ocClass ? " " + ocClass : ""}">
      <div class="alc-result-head">
        <span class="alc-verdict">${esc(st.word)}${outcomeGlyph(rec.outcome)}</span>
        ${(rec.home_team || rec.away_team)
          ? `<span class="al-teams">${esc(rec.home_team)} vs ${esc(rec.away_team)}</span>` : ""}
        ${rec.triggered_at ? `<span class="alc-ts">${fmtTime(rec.triggered_at)}</span>` : ""}
      </div>
      <div class="al-ident">[${rec.checkpoint}%] ${esc(rec.league)} | Game ${gameIdLinkHTML(rec.game_id, gameSourceUrl(rec.game_id))}</div>
      ${rec.alert_rule !== ALERT_RULE_ID
        ? `<div class="al-audit">AUDIT · triggered under the superseded condition — not a validated alert under the current rule</div>` : ""}
      ${(rec.refire_count)
        ? `<div class="al-refire">RE-FIRED ×${rec.refire_count}${rec.last_refire_at ? ` · last ${fmtTime(rec.last_refire_at)}` : ""} · re-arms are monitoring events — the bet and its settle line stay pinned to the FIRST trigger</div>` : ""}
      ${rec.outcome_corrected
        ? `<div class="al-corrected">AUTHORITATIVE FINAL-RESULT CORRECTION · the settled final was revised by the backend's verified game result — the triggered line is unchanged</div>` : ""}
      ${alertOutcomeLine(rec)}
      <details class="alc-more"><summary>DETAILS ▸</summary>
        <div class="al-times">
          <span>Triggered: ${fmtTime(rec.triggered_at)}</span>
          <span>Ended: ${running ? "—" : fmtTime(rec.resolved_at)}</span>
          <span>Duration: ${fmtDuration(dur)}${running ? ` <span class="al-running">(still active)</span>` : ""}</span>
        </div>
        <div class="al-line">Actual: <span class="al-num">${num2(rec.actual_pace)}</span> | Required: <span class="al-num">${num2(rec.required_pace)}</span> | Avg: <span class="al-num">${num2(rec.league_average_pace)}</span></div>
        <div class="al-line">Strength: <span class="al-num">${esc(marginBand(rec.required_pace, rec.league_average_pace) || "–")}</span> <span class="muted">· required vs league-avg band (higher = stronger condition)</span></div>
        ${moved ? `<div class="al-line">Final: <span class="al-num">${num2(rec.final_actual_pace)}</span> | <span class="al-num">${num2(rec.final_required_pace)}</span></div>` : ""}
        ${fingerprintLineHTML(rec.fingerprint)}
      </details>
    </li>`;
}

/* ── RESULTED-PANEL FILTERS — display state only, never a data filter ──
   The filters select which RESULTED rows are SHOWN; they never touch the
   stores, the settlement path (applyFinalOutcomes / sealOutcome /
   correctOutcome) or the alert condition — a hidden row is still stored,
   still settled, still persisted, and restoring the filter restores every
   row.  Filter state lives in module state (not localStorage): a reload
   resets to unfiltered.
     league   — the record's own competition slug ('' = all)
     date     — YYYY-MM-DD in UTC, matched against the record's TRIGGER time
                (the alert's own timestamp — the one the row displays)
     time     — HH:MM window in UTC on top of the date (records that fired
                entirely outside a [from, to] window are hidden; '' = open)
     result   — the verdict class computed by the SAME classifier the rows
                render with (alertVerdictStateFor): UNDER / OVER / PUSH map
                to the settled statuses; NO LINE / RESULT PENDING map to the
                explicit unprovable kinds; PENDING covers everything still
                awaiting settlement; ALL disables the filter.
   A record LACKING the compared field (e.g. no triggered_at) fails the
   date/time match and is hidden while that filter is active — a filter
   narrows strictly, and clearing it restores every record. */
const RESULT_FILTER_STATES = ["under", "over", "push", "noline", "nofinal",
  "pending"];
const resultFilters = { league: "", date: "", timeFrom: "", timeTo: "",
  result: "" };
/* HOW MANY — the newest-N cap ('Show last').  Like the filters above it is
   DISPLAY ONLY: it caps how many of the NEWEST rows the panel renders and
   never touches the stores or settlement.  0 = ALL (the default; a reload
   resets to it).  It composes with the other filters: they narrow the set,
   the cap then keeps the newest N OF THAT SET. */
const RESULT_LAST_N_CHOICES = [10, 20, 50, 100, 200];
const RESULT_LAST_N_ALL = 0;
const resultLimit = { last: RESULT_LAST_N_ALL };

/* A record's filter-identity — computed ONCE from the record itself, with
   the SAME verdict-state function the rendered row uses, so what the filter
   matches is exactly what the row shows.  Pure: no mutation. */
function resultedRowFilterFacts(rec) {
  const st = alertVerdictStateFor(rec.outcome || null,
    { resolved: !!rec.resolved_at, rec, onUnprovable: () => {} });
  return {
    league: rec.competition_slug || "",
    date: (rec.triggered_at ? String(rec.triggered_at) : "").slice(0, 10),
    minutes: triggeredMinutesUTC(rec.triggered_at),
    result: st.kind || (st.cls == null ? "pending"
      : normalizedResultStatus((rec.outcome || {}).status)),
  };
}

/* A record's trigger time as minutes-after-midnight UTC, or null when the
   record carries no provable trigger timestamp. */
function triggeredMinutesUTC(iso) {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (!isFinite(t)) return null;
  return Math.floor(t / 60000) % 1440;
}

/* The ONE row-visibility predicate.  A row is shown only when every active
   filter matches; an undecidable record is never hidden by the filters that
   need its missing fields. */
function resultedRowVisible(rec, f) {
  const facts = resultedRowFilterFacts(rec);
  if (f.league && facts.league !== f.league) return false;
  if (f.date && facts.date !== f.date) return false;
  if (f.result && facts.result !== f.result) return false;
  if ((f.timeFrom || f.timeTo) && facts.minutes == null) return false;
  if (f.timeFrom) {
    const from = timeWindowMinutes(f.timeFrom);
    if (from != null && facts.minutes < from) return false;
  }
  if (f.timeTo) {
    const to = timeWindowMinutes(f.timeTo);
    if (to != null && facts.minutes > to) return false;
  }
  return true;
}

/* "HH:MM" → minutes-after-midnight (UTC — the same clock every timestamp
   on the panel is rendered in), or null when unparseable. */
function timeWindowMinutes(hhmm) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm || "").trim());
  if (!m) return null;
  const h = +m[1], min = +m[2];
  if (h > 23 || min > 59) return null;
  return h * 60 + min;
}

function anyResultFilterActive(f) {
  return !!(f.league || f.date || f.timeFrom || f.timeTo || f.result)
    || anyResultLimitActive(resultLimit);
}

function clearResultFilters() {
  resultFilters.league = "";
  resultFilters.date = "";
  resultFilters.timeFrom = "";
  resultFilters.timeTo = "";
  resultFilters.result = "";
  clearResultLimit();
}

/* Pure filter application — returns the rows to RENDER.  The stores are
   never sliced, never reordered, never rewritten: filtering re-derives the
   visible subset on each repaint from the FULL history. */
function filterResultedRows(rows, f) {
  if (!anyResultFilterActive(f)) return rows;
  return rows.filter((r) => resultedRowVisible(r, f));
}

/* Pure newest-N cap — the 'Show last' control.  Keeps the FIRST n of an
   already-newest-first list (the newest N) and everything after it is
   hidden, never dropped: the stores keep every record and clearing the cap
   restores every row.  n = 0 (ALL) returns the list unchanged. */
function limitResultedRows(rows, n) {
  if (!n || n <= 0) return rows;
  return rows.slice(0, n);
}

function anyResultLimitActive(l) {
  return !!(l && l.last && l.last > 0);
}

function clearResultLimit() {
  resultLimit.last = RESULT_LAST_N_ALL;
}

/* The ONE newest-first merge across BOTH alert families, each record kept
   with its own row renderer.  A record lacking a usable trigger timestamp
   (defensive; none is created without one) sorts after every timestamped
   row.

   TIES fall back to newest-INSERTED first (``seq``, the record's own
   position in its append-ordered store).  This is load-bearing, not
   cosmetic: the settlement colour contract renders the newest record at
   the top, so two records sharing a trigger instant — or the
   timestamp-less case — must still come out newest-first.  A plain
   stable 0-return would leave them in oldest-first store order and
   invert the panel (the settle-worker colour regression, 2026-09-28).

   Extracted so EVERY consumer — the panel render, the header count, a
   future pager — walks the SAME list: the 'Show last N' cap keeps the
   newest N of exactly the list the header counts. */
function mergedNewestFirst() {
  const merged = [
    ...UNDER_ALERTS.history.map((rec, i) => ({ rec, rowHTML: historyRowHTML,
                                               seq: i })),
    ...Q3B_ALERTS.history.map((rec, i) => ({
      rec, rowHTML: q3HistoryRowHTML, seq: UNDER_ALERTS.history.length + i })),
  ];
  for (const item of merged) {
    const t = Date.parse(item.rec && item.rec.triggered_at);
    item.ts = isFinite(t) ? t : NaN;
  }
  merged.sort((a, b) => {
    if (isFinite(a.ts) && isFinite(b.ts) && a.ts !== b.ts) return b.ts - a.ts;
    if (isFinite(a.ts) !== isFinite(b.ts)) return isFinite(a.ts) ? -1 : 1;
    return b.seq - a.seq;   // equal / absent timestamps: newest-inserted first
  });
  return merged;
}

function resultedFilterBarHTML() {
  const leagues = Array.from(new Set(UNDER_ALERTS.history
    .concat(Q3B_ALERTS.history)
    .map((r) => r.competition_slug || "")))
    .filter(Boolean).sort();
  const opts = (list, cur, all) => [`<option value="">${all}</option>`]
    .concat(list.map((v) => `<option value="${esc(v)}"${
      v === cur ? " selected" : ""}>${esc(v)}</option>`)).join("");
  const stateOpts = RESULT_FILTER_STATES.map((s) =>
    `<option value="${s}"${resultFilters.result === s ? " selected" : ""}>
      ${s.toUpperCase()}</option>`).join("");
  return `
    <div class="rf-bar" id="resultedFilters">
      <label class="rf-item">League
        <select id="rfLeague">${opts(leagues, resultFilters.league,
          "All leagues")}</select></label>
      <label class="rf-item">Date (UTC)
        <input type="date" id="rfDate" value="${esc(resultFilters.date)}">
      </label>
      <label class="rf-item">Time from
        <input type="time" id="rfTimeFrom"
          value="${esc(resultFilters.timeFrom)}"></label>
      <label class="rf-item">Time to
        <input type="time" id="rfTimeTo"
          value="${esc(resultFilters.timeTo)}"></label>
      <label class="rf-item">Result
        <select id="rfResult">
          <option value="">ALL RESULTS</option>${stateOpts}</select></label>
      <label class="rf-item">Show last
        <select id="rfLast">${opts(RESULT_LAST_N_CHOICES.map(String),
          resultLimit.last === RESULT_LAST_N_ALL ? "" : String(resultLimit.last),
          "ALL")}</select></label>
      <button class="rf-clear" id="rfClear"${
        anyResultFilterActive(resultFilters) ? "" : " hidden"
      }>Clear filters</button>
      <span class="rf-note muted">UTC · trigger-time based · display only</span>
    </div>`;
}

function historyAlertsHTML() {
  const f = resultFilters;
  if (!UNDER_ALERTS.history.length && !Q3B_ALERTS.history.length) {
    return `<div class="alerts-empty">No alerts triggered</div>`;
  }
  const merged = mergedNewestFirst();
  // the filters narrow, then the 'Show last' cap keeps the newest N of
  // THAT SET — both pure steps over the same merged list
  const rows = limitResultedRows(
    filterResultedRows(merged.map((item) => item.rec), f),
    resultLimit.last);
  const visible = new Set(rows.map((r) => r.id == null ? r : r.id));
  const shown = merged.filter((item) => visible.has(
    item.rec.id == null ? item.rec : item.rec.id));
  const bar = resultedFilterBarHTML();
  if (!shown.length) {
    return bar
      + `<div class="alerts-empty">No alerts match the active filters</div>`;
  }
  return bar + `<ul>`
    + shown.map((item) => item.rowHTML(item.rec)).join("") + `</ul>`;
}

function paintAlerts(elId, html) {
  const el = $(elId);
  if (el && el.innerHTML !== html) el.innerHTML = html;
}

/* ── RESULTS BEYOND THE LIVE WINDOW ──────────────────────────────────
   /live serves the 100 most recent games.  An alert record whose game has
   since dropped out of that window can never be settled from the poll, so
   its RESULTED ALERTS row would keep rendering with no verdict and no
   verdict colour — however the game actually finished.  Those records are
   settled from the outcome block served by id (API_ALERT_OUTCOMES) through
   the SAME seal the poll uses (applyFinalOutcomes): one settlement rule, one
   authority, one history record.  This DELIVERS a verdict the poll can no
   longer reach; it decides nothing itself. */
const OUTCOME_PROBE_MIN_MS = 5 * 60 * 1000;   // per-record re-ask throttle

/* The game ids worth asking about: in history, NOT covered by this poll, and
   not yet settled — skipping any we asked about too recently, so a record
   whose game has no provable final (an INVALID result) cannot become a
   per-poll request storm.  Pure: no fetching, no mutation. */
function pendingOutcomeProbe(liveGameIds, now) {
  const live = liveGameIds || new Set();
  const out = [];
  for (const r of UNDER_ALERTS.history) {
    if (live.has(r.game_id)) continue;                 // this poll covers it
    if (r.outcome && r.outcome.status != null) continue;  // already settled
    if (r.outcome_probe_at
        && (now - r.outcome_probe_at) < OUTCOME_PROBE_MIN_MS) continue;
    if (out.indexOf(r.game_id) === -1) out.push(r.game_id);
  }
  // Q3 BREAK records settled from the SAME out-of-window route
  for (const r of Q3B_ALERTS.history) {
    if (live.has(r.game_id)) continue;
    if (r.outcome && r.outcome.status != null) continue;
    if (r.outcome_probe_at
        && (now - r.outcome_probe_at) < OUTCOME_PROBE_MIN_MS) continue;
    if (out.indexOf(r.game_id) === -1) out.push(r.game_id);
  }
  return out.slice(0, 200);
}

/* Best-effort: a failed probe leaves the panel exactly as it was.  Returns
   true when a verdict actually landed (so the caller repaints).  The ask is
   stamped BEFORE it is made, so a route that errors or 500s backs off onto
   the slow cadence instead of retrying every uncovered record each poll. */
async function hydrateResultedOutcomes(liveGameIds) {
  const now = Date.now();
  const ids = pendingOutcomeProbe(liveGameIds, now);
  if (!ids.length) return false;
  for (const r of UNDER_ALERTS.history) {
    if (ids.indexOf(r.game_id) !== -1) r.outcome_probe_at = now;
  }
  for (const r of Q3B_ALERTS.history) {
    if (ids.indexOf(r.game_id) !== -1) r.outcome_probe_at = now;
  }
  saveAlertHistory();                    // the throttle survives a reload
  saveQ3BreakHistory();
  let data = null;
  try {
    const resp = await fetch(API_ALERT_OUTCOMES(ids));
    if (!resp.ok) return false;
    data = await resp.json();
  } catch (err) {
    return false;
  }
  const games = [];
  const blocks = (data && data.outcomes) || {};
  for (const gid of Object.keys(blocks)) {
    if (blocks[gid]) {
      games.push({ game_id: gid, under_alert_outcome: blocks[gid] });
    }
  }    if (games.length) {
      applyFinalOutcomes(games);        // the SAME seal
      applyQ3BreakOutcomes(games);      // ...for the Q3 BREAK records too
    }
  return games.length > 0;
}

/* How many rows the panel is currently SHOWING: the merged list, narrowed
   by the filters, then capped by 'Show last'.  Same pure steps, same order
   as the render — the header can never disagree with the panel. */
function limitShownCount() {
  return limitResultedRows(
    filterResultedRows(
      mergedNewestFirst().map((item) => item.rec), resultFilters),
    resultLimit.last).length;
}

/* ONE painter for the RESULTED ALERTS panel — used by the poll and by the
   out-of-window hydration, so both surfaces always show the same rows. */
function paintResultedPanel() {
  paintAlerts("alertHistory", historyAlertsHTML());
  const hc = $("alertHistoryCount");
  if (hc) {
    const shown = filterResultedRows(
      UNDER_ALERTS.history, resultFilters).length
      + filterResultedRows(Q3B_ALERTS.history, resultFilters).length;
    const shownN = limitShownCount();
    const total = UNDER_ALERTS.history.length + Q3B_ALERTS.history.length;
    hc.textContent = total
      ? (anyResultFilterActive(resultFilters)
        ? `${shownN} of ${total} shown · filters active`
        : (resultLimit.last > 0
          ? `${shownN} of ${total} shown · last ${resultLimit.last}`
          : `${total} triggered · ${
            UNDER_ALERTS.history.filter((r) => !r.resolved_at).length
            + Q3B_ALERTS.history.filter((r) => !r.resolved_at).length
            } still active`))
      : "";
  }
  bindResultedFilters();
}

/* Wire the filter bar AFTER each repaint (paintAlerts replaces the nodes).
   Every control writes ONLY its own field of resultFilters and triggers a
   repaint of the panel — it never touches the stores, settlement or the
   alert condition.  Clear restores the complete unfiltered panel. */
function bindResultedFilters() {
  const bar = $("resultedFilters");
  if (!bar) return;    const repaint = () => {
    paintAlerts("alertHistory", historyAlertsHTML());
    bindResultedFilters();
    const hc = $("alertHistoryCount");
    if (hc) {
      const shownN = limitShownCount();
      const total = UNDER_ALERTS.history.length + Q3B_ALERTS.history.length;
      hc.textContent = total
        ? (anyResultFilterActive(resultFilters)
          ? `${shownN} of ${total} shown · filters active`
          : (resultLimit.last > 0
            ? `${shownN} of ${total} shown · last ${resultLimit.last}`
            : `${total} triggered`))
        : "";
    }
  };
  const bind = (id, key) => {
    const el = $(id);
    if (el && typeof el.addEventListener === "function"
        && !el.dataset.bound) {
      el.dataset.bound = "1";
      el.addEventListener("change", () => {
        resultFilters[key] = el.value;
        repaint();
      });
    }
  };
  bind("rfLeague", "league");
  bind("rfDate", "date");
  bind("rfTimeFrom", "timeFrom");
  bind("rfTimeTo", "timeTo");
  bind("rfResult", "result");
  const last = $("rfLast");
  if (last && typeof last.addEventListener === "function"
      && !last.dataset.bound) {
    last.dataset.bound = "1";
    last.addEventListener("change", () => {
      resultLimit.last = parseInt(last.value, 10) || RESULT_LAST_N_ALL;
      repaint();
    });
  }
  const clear = $("rfClear");
  if (clear && typeof clear.addEventListener === "function"
      && !clear.dataset.bound) {
    clear.dataset.bound = "1";
    clear.addEventListener("click", () => {
      clearResultFilters();
      repaint();
    });
  }
}

// Single entry point, called once per poll from refresh() with the SAME
// payload the cards were rendered from.
function renderUnderAlerts(games, labels) {
  reconcileUnderAlerts(games, labels || LEAGUE_LABELS);
  // Q3 BREAK checkpoint (directive 2026-09-18) — reconciled from the SAME
  // payload in the SAME poll, painted into the SAME panels.
  reconcileQ3BreakAlerts(games, labels || LEAGUE_LABELS);
  // the alert rows read score / period / clock from the SAME payload the
  // cards were just rendered from — indexed by canonical game_id
  ALERT_GAME_INDEX = indexGamesById(games);
  paintAlerts("activeAlerts", activeAlertsHTML());
  paintResultedPanel();
  const ac = $("activeAlertsCount");
  if (ac) ac.textContent = UNDER_ALERTS.active.size
    ? `${UNDER_ALERTS.active.size} active` : "";
}
/* __ALERT_STORE_END__ */

/* ── AUDIO alerts — sound ONLY on an alert ENTRY or ESCALATION ──
   A short cue sounds exactly when the UNDER condition RISES: the
   transition the existing alertEscalation() already defines (none→Lx
   entry, or Lx→Ly escalation with a higher rank).  A steady condition,
   a repeat of an unchanged level and every downgrade stay SILENT, so
   the cue can never fire on a 5-second poll or a plain re-render.

   Cues are synthesised with the Web Audio API — no audio files, no CDN,
   no network request, no asset that can go missing.  Three clearly
   distinguishable cues: base = one tone, strong = two, high = three.

   Browser autoplay policy is respected, never bypassed: the shared
   AudioContext is built lazily on the dashboard's first user gesture
   (or when AUDIO is switched on) and is never retried on a poll.  AUDIO
   defaults to OFF and only plays once explicitly enabled; the visual
   alert is completely independent of it. */
/* __PURE_AUDIO_BEGIN__ */
const ALERT_CUES = {
  // 2026-11-02: the money and the moment — neither can be mistaken for an
  // alert cue (bet is LOW and rising, tradable is HIGH and short).
  "pace-state": [523.25, 659.25, 783.99, 1046.5],  // four tones, top priority
  base:   [523.25],                       // one tone
  strong: [659.25, 880],                  // two tones
  high:   [783.99, 987.77, 1318.51],      // three tones, highest priority
  bet:      [392.0, 523.25, 659.25],
  tradable: [880.0, 1174.66],
};
// One poll can enter/escalate several games at once.  Sound at most one
// cue per coalescing window — the first rise, plus any higher rise inside
// it — then hold silence for the rest of the window, so a burst of
// simultaneous entries can never stack into a continuous alarm while
// every genuine rise still sounds.
const AUDIO_COALESCE_MS = 400;
// pure decision: (window, level, now, rank) → { play, win }
//   play = level to sound (or null to stay silent)
//   win  = the coalescing window to remember for the next call
function audioWindowUpdate(win, level, now, rank) {
  const r = rank[level] || 0;
  if (!r) return { play: null, win };
  if (win && now < win.until && r <= win.best) return { play: null, win };
  return { play: level, win: { until: now + AUDIO_COALESCE_MS, best: r } };
}
/* __PURE_AUDIO_END__ */

let audioCtx = null;
let audioReady = false;      // context running — unlocked by a user gesture
let audioWindow = null;      // coalescing window state

// shared AudioContext, built lazily: a context created before any gesture
// stays suspended anyway, so it is never constructed at page load
function audioContext() {
  if (audioCtx) return audioCtx;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  try { audioCtx = new AC(); } catch (_) { audioCtx = null; }
  return audioCtx;
}
// resume the context — only ever called from a user gesture, never a poll
function unlockAudio() {
  const ctx = audioContext();
  if (!ctx) { audioReady = false; return; }
  if (ctx.state === "running") { audioReady = true; return; }
  ctx.resume().then(
    () => { audioReady = audioCtx.state === "running"; syncAudioButton(); },
    () => { audioReady = false; syncAudioButton(); });
}
function audioEnabled() {
  try { return localStorage.getItem(PREF.ALERT_AUDIO) === "1"; } catch (_) { return false; }
}
// synthesise one cue — short tones with a click-free gain envelope
function playAlertCue(level) {
  const ctx = audioContext();
  if (!ctx || ctx.state !== "running") return;   // locked → silent, no retry
  const tones = ALERT_CUES[level];
  if (!tones) return;
  let t = ctx.currentTime + 0.02;
  for (const freq of tones) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(freq, t);
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.2, t + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t);
    osc.stop(t + 0.18);
    t += 0.2;
  }
}
// the SINGLE entry point, called wherever alertEscalation() returns a
// level (card badge and modal panel) — the transition source of truth
function alertAudio(level) {
  if (!level || !audioEnabled()) return;
  const upd = audioWindowUpdate(audioWindow, level, Date.now(), ALERT_RANK);
  audioWindow = upd.win;
  if (upd.play) playAlertCue(upd.play);
}
function syncAudioButton() {
  const btn = $("audioToggle");
  if (!btn) return;
  const on = audioEnabled();
  const locked = on && !audioReady;
  btn.classList.toggle("on", on);
  btn.classList.toggle("locked", locked);
  btn.dataset.audio = on ? "on" : "off";
  btn.textContent = !on ? "AUDIO OFF" : (locked ? "AUDIO · CLICK" : "AUDIO ON");
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = !on ? "Alert audio off — click to enable"
    : locked ? "Alert audio on — click anywhere to activate sound"
    : "Alert audio on — click to silence";
}

const hasChart = () => typeof Chart !== "undefined";
const ChartColor = {
  home: "rgba(34,211,238,1)", away: "rgba(251,191,36,1)",
  market: "rgba(251,191,36,1)", grid: "rgba(30,42,58,.6)", tick: "#6b7a90",
};
const Z_COLOR = "#a78bfa";

/* ── Header / status ─────────────────────────────────────── */

function renderStatus(payload) {
  const now = Date.now();
  const gen = payload.generated_at ? new Date(payload.generated_at).getTime() : 0;
  const fresh = now - gen < 15000;
  const livePill = $("livePill"), dot = $("liveDot");
  if (fresh) {
    livePill.className = "pill live-pill ok";
    $("liveLabel").textContent = "LIVE";
  } else {
    livePill.className = "pill live-pill bad";
    $("liveLabel").textContent = "STALE";
  }
  // API-response age (the poll loop's own health) and GAME-STATE age are
  // DIFFERENT conditions (temporal-state audit 2026-09-16 §8): a fresh JSON
  // response can carry a minutes-old game state.  The state-age pill renders
  // the backend's game_state_freshness metadata (per-payload freshest
  // accepted state across the live collection) — never the generation time.
  const statePill = $("stateAgePill");
  if (statePill) {
    const gs = payload.game_state_freshness || {};
    const sa = gs.state_age_seconds;
    if (sa == null) {
      statePill.textContent = "state --";
      statePill.style.color = "";
    } else {
      statePill.textContent = `state ${fmtAgeExact(sa)} old`;
      statePill.style.color = sa <= 60 ? "var(--green)"
        : sa <= 300 ? "var(--orange)" : "var(--red)";
    }
  }
  // COLLECTOR HEALTH IS OWNED ELSEWHERE (directive 2026-10-01).  The
  // collector pill and banner are written ONLY by the dedicated /status
  // channel (paintCollectorStatus), which polls the cheap collector-state
  // route on its own cadence.  renderStatus used to write the pill from
  // this payload too — so the two channels raced, and a /live payload that
  // was slow, cached or failed could overwrite a healthy verdict.  Keeping
  // one writer is what makes collector health independent of the /live
  // analysis.  (The payload still carries `collector` for provenance.)
  $("lastUpdatePill").textContent = `update ${fmtTime(payload.generated_at)}`;
  // live count comes from the SAME predicate the cards use, so the header
  // can never advertise a live game the grid refuses to render (or vice
  // versa) — the backend `totals.live` is derived identically.
  const liveNow = (payload.games || []).filter(isActuallyLive).length;
  $("gamesMonitoredPill").textContent =
    `${liveNow} live / ${(payload.games || []).length} games`;
}

function renderSummary(payload) {
  const games = payload.games || [];
  const per = { CYBER_2K26: { n: 0, live: 0 }, BETUAL_NBA: { n: 0, live: 0 } };
  let snaps = 0, live = 0;
  for (const g of games) {
    if (per[g.classification]) {
      per[g.classification].n++;
      if (isActuallyLive(g)) per[g.classification].live++;
    }
    if (isActuallyLive(g)) live++;
    snaps += g.snapshot_count || 0;
  }
  $("sumCyber").textContent = per.CYBER_2K26.n || 0;
  $("sumCyber").className = "sum-value cyber";
  $("sumCyberSub").textContent = `${per.CYBER_2K26.live} live`;
  $("sumBetual").textContent = per.BETUAL_NBA.n || 0;
  $("sumBetual").className = "sum-value betual";
  $("sumBetualSub").textContent = `${per.BETUAL_NBA.live} live`;
  $("sumLive").textContent = live;
  $("sumSnaps").textContent = snaps;
  let newest = null;
  for (const g of games) {
    const t = g.last_update ? new Date(g.last_update).getTime() : 0;
    if (t > (newest || 0)) newest = t;
  }
  $("sumAge").textContent = newest ? fmtAge((Date.now() - newest) / 1000) : "--";
  $("sumAgeSub").textContent = newest ? fmtTime(new Date(newest).toISOString()) : "--";
}

/* ── Game cards ──────────────────────────────────────────── */

// Regulation duration for elapsed/remaining/progress display
// (CYBER 2K26 = 48 min, BETUAL NBA = 40 min).
const fullMin = (g) => g.classification === "CYBER_2K26" ? 48 : 40;

// GAME STATE — observed score, period, clock, elapsed / remaining /
// progress minutes.  Measurements only.
function gameStateHTML(g) {
  const p = g.projector || {};
  const full = fullMin(g);
  const bits = [];
  if (p.elapsed_game_minutes != null) bits.push(`${num(p.elapsed_game_minutes, 1)}/${full.toFixed(0)} min`);
  if (p.remaining_game_minutes != null) bits.push(`${num(p.remaining_game_minutes, 1)} left`);
  if (p.progress_pct != null) bits.push(`${num(p.progress_pct, 0)}%`);
  const extra = bits.length ? `<span class="muted">· ${bits.join(" · ")}</span>` : "";
  return `<div class="game-meta">
    <span class="period">${esc(g.period_label || (g.quarter ? "Q" + g.quarter : "–"))}</span>
    <span>${esc(g.clock || "–")}</span>
    <span>${g.snapshot_count} snaps</span>
    ${extra}
  </div>`;
}

// LIVE MARKET — the observed market total line with its freshness state
// (LIVE/STALE/MISSING at the 300s threshold, exact age).  A line is
// presented as CURRENT only when the game is live AND the observation is
// fresh; otherwise the last observed line is labeled as such (ENDED/STALE)
// and is never presented as current.  Observed market state only.
function liveMarketHTML(g) {
  const m = g.market || {};
  const p = g.projector || {};
  const isLive = isActuallyLive(g);
  const line = p.live_total_line != null ? p.live_total_line : m.total_line;
  const age = p.market_age_seconds != null ? p.market_age_seconds : m.total_line_age_s;
  const mstatus = p.market_status || mktStatusWord(age, line != null);
  const liveLine = isLive && mstatus === "LIVE" ? line : null;
  const lastObs = liveLine == null && line != null ? line : null;
  const statusWord = g.status === "ended" ? "ENDED" : "STALE";
  const freshTxt = mstatus == null ? "" : `${mstatus} ${mstatus === "MISSING" ? "—" : fmtAgeExact(age)}`;
  const lastMeta = lastObs != null
    ? ` @ ${((m.total_line_at || p.market_captured_at) || "").slice(11, 19)}Z · ${statusWord}`
    : "";
  const src = m.market_source ? ` · ${m.market_source}` : "";
  return `<div class="live-market">
    <div class="live-market-label">Live Market</div>
    <div class="live-market-row">
      <span class="lm-line">${liveLine != null ? `LIVE TOTAL <b>${num(liveLine, 1)}</b>`
        : lastObs != null ? `LAST OBSERVED <b>${num(lastObs, 1)}</b>`
        : "LIVE TOTAL <b>–</b>"}</span>
      <span class="lm-fresh">${freshTxt ? `<span class="st ${mstatus === "LIVE" ? "st-live" : mstatus === "STALE" ? "st-stale" : "st-missing"}">${esc(freshTxt)}</span>` : ""}</span>
      <span class="muted">${src}</span>
    </div>
    ${lastMeta ? `<div class="lm-sub muted">${lastMeta}</div>` : ""}
  </div>`;
}

// PACE STATE — deterministic state on LIVE cards: actual Pts/Min vs the
// pace required to reach the live total line (gap = required − actual).
// Measurements only — observed scoring rate against the observed line.
function paceStripHTML(g) {
  const p = g.projector;
  if (!p) return "";
  const ap = p.actual_pts_per_min, rp = p.required_pts_per_min;
  if (ap == null && rp == null) return "";
  const gap = p.pace_gap;
  const gapCls = gap > 0 ? "pos" : gap < 0 ? "neg" : "";
  const signed = (v) => v == null ? "–" : (v > 0 ? "+" : "") + num(v, 2);
  return `<div class="pace-strip" title="Current scoring pace vs pace required to reach the live total line — observed state">
    <span class="pace-item"><b>PACE ${num(ap, 2)}</b> <span class="muted">pts/min</span></span>
    <span class="pace-item muted">req ${num(rp, 2)}</span>
    <span class="pace-item">gap <b class="${gapCls}">${signed(gap)}</b></span>
  </div>
  ${paceMetricsHTML({
    required_pace: rp, actual_pace: ap,
    league_average_pace: (g.under_alert || {}).league_average_pace,
    pace_gap: gap,
    under_price: (g.under_alert || {}).under_price != null
      ? (g.under_alert || {}).under_price : (g.market || {}).under_odds,
    rungs_moved: (g.under_alert_rung || {}).rungs_moved,
    rung_size: (g.under_alert_rung || {}).rung_size,
  })}`;
}

/* ── PACE METRIC STRIP (operator request 2026-12-10) ──────────────────
   Req / Act / Avg / Req÷Avg (gate) / Act÷Avg / To rung / Gap / P.
   Pure display: it decides no alert, no stake and no bet.  "To rung" is
   computed server-side by the canonical rung rule; this layer never
   re-derives it. */
const REQUIRED_RATIO_GATE = 1.04;

function paceMetricsHTML(v) {
  const req = v.required_pace != null ? v.required_pace : v.required_pts_per_min;
  const act = v.actual_pace != null ? v.actual_pace : v.actual_pts_per_min;
  const avg = v.league_average_pace;
  const ratio = (req != null && avg != null && avg > 0) ? req / avg : null;
  const actRatio = (act != null && avg != null && avg > 0) ? act / avg : null;
  const gateOk = ratio != null ? ratio > REQUIRED_RATIO_GATE : null;
  const price = v.under_price != null ? v.under_price
    : (v.under_odds != null ? v.under_odds : null);
  const rungs = v.rungs_moved;
  const rungSize = v.rung_size;
  const signed = (x) => x == null ? "–" : (x > 0 ? "+" : "") + num(x, 2);
  const item = (label, value, cls, title) =>
    `<span class="pm-item${cls ? " " + cls : ""}"${title ? ` title="${esc(title)}"` : ""}>${esc(label)} <b>${value}</b></span>`;
  const rungTxt = rungs == null ? "–"
    : `${signed(rungs)}${rungSize != null ? ` @${num(rungSize, 2)}` : ""}`;
  return `<div class="pace-metrics">
    ${item("Req", num2(req))}
    ${item("Act", num2(act))}
    ${item("Avg", num2(avg))}
    ${item("Req÷Avg", ratio == null ? "–" : num2(ratio),
      gateOk == null ? "" : (gateOk ? "pm-pass" : "pm-fail"),
      `Gate: required pace must exceed the competition average × ${REQUIRED_RATIO_GATE}`)}
    ${item("Act÷Avg", num2(actRatio))}
    ${item("To rung", rungTxt, "", "Live line vs the frozen trigger line, in the market's own rungs (server-computed)")}
    ${item("Gap", signed(v.pace_gap))}
    ${item("P", price == null ? "–" : num(price, 2))}
  </div>`;
}

// FINAL RESULT — the settled result of an ENDED game, shown on its own card.
// DELIBERATELY independent of under_alert.active: the live alert decides
// whether a game currently qualifies for a trading alert, this shows how the
// game actually finished.  Rendered only once the backend has established a
// final (`final_result.status` — the same final-vs-line comparison the
// settlement uses), so an unfinished game is never coloured and an ended
// game with a valid final is never left uncoloured.  The status is consumed
// verbatim; the word comes from the SAME vocabulary map as the alert
// surfaces and the colour from the SAME resultColorClass mapping, so the
// card cannot disagree with the alert panels about a verdict.
function finalResultHTML(g) {
  const fr = g && g.final_result;
  if (!fr || fr.status == null) return "";
  const cls = resultColorClass(fr.status);
  if (!cls) return "";
  const word = ALERT_RESULT_WORDS[fr.status] || String(fr.status).toUpperCase();
  const vs = (fr.line != null)
    ? ` <span class="muted">· final ${num1(fr.final_total)} vs line ${num1(fr.line)}</span>`
    : ` <span class="muted">· final ${num1(fr.final_total)}</span>`;
  const prov = fr.authoritative ? "settled"
    : (fr.final_source === "observation" ? "from final observation" : "");
  return `<div class="card-result ${cls}">
      <span class="cr-word">RESULT ${word}</span>${vs}${prov
      ? ` <span class="cr-prov muted">· ${prov}</span>` : ""}
    </div>`;
}

/* The card ELEMENT's own result class — a coloured accent for a settled
   game, removed the moment the game has no settled result (never a stale
   colour).  '' when there is nothing to colour. */
function finalResultCardClass(g) {
  const fr = g && g.final_result;
  const cls = (fr && fr.status != null) ? resultColorClass(fr.status) : null;
  return cls ? cls.replace("al-", "card-result-") : "";
}

// Analytically INVALID games: the backend quality gate excluded them from
// every aggregate.  The card marks them EXCLUDED (data-quality state).
function gatedNoteHTML(g) {
  const reason = g.quality_reason || "quality gate failed";
  return `<div class="gated-note">INVALID — EXCLUDED FROM ANALYTICS
    <span class="muted">· ${esc(reason)} · historical rows retained for diagnostics</span></div>`;
}

/* ── BLM ALERT STATE ROW — explicit direction, checkpoint, line on card face ──
   Shows the current BLM alert state for this game:
   direction (UNDER/OVER/—), checkpoint (25/50/75/Q3_BREAK), trigger line.
   Consumes under_alert and under_alert_q3_break verbatim from the API.
   Direction is explicit; Trap/Under status is labelled directly. */
// ── TRADABLE: ONE definition, shared by the badge and the audible cue ──────
function isBettable(g) {
  const elig = (g && g.under_alert_eligibility) || {};
  const win = (g && g.under_alert_execution_window) || {};
  return elig.eligible === true && win.in_window === true;
}

function blmAlertStateRowHTML(g) {
  const ua = g.under_alert || {};
  const q3 = g.under_alert_q3_break || {};
  const alertOn = !!(ua.active || q3.active);
  // pick the active alert block (prefer standard over q3break if both active)
  const alertBlock = ua.active ? ua : (q3.active ? q3 : null);
  // BLM direction from exec if available, else from alert
  const exec = (state.betting && state.betting.recent || []).find(
    (r) => String(r.game_id) === String(g.game_id));
  let direction = "—";
  let dirCls = "blm-sig-direction-none";
  if (exec && exec.selection) {
    const sel = String(exec.selection).toUpperCase();
    direction = sel;
    dirCls = sel === "UNDER" ? "blm-sig-direction-under"
      : sel === "OVER" ? "blm-sig-direction-over" : "blm-sig-direction-none";
  } else if (alertOn) {
    direction = "UNDER";
    dirCls = "blm-sig-direction-under";
  }
  const cp = alertBlock ? (alertBlock.checkpoint != null ? alertBlock.checkpoint : "–") : "–";
  const cpLabel = cp === "–" ? "–" : (String(cp) === "Q3_BREAK" ? "Q3 BREAK" : `@${cp}%`);
  const trigLine = alertBlock ? (alertBlock.trigger_line != null ? num1(alertBlock.trigger_line) : "–") : "–";
  // Trap/Under badge: label direction from active alert or execution direction
  let trapCls = "trap-none", trapTxt = "—";
  if (alertOn) { trapCls = "trap-under"; trapTxt = "UNDER"; }
  else if (exec && exec.selection && String(exec.selection).toUpperCase() === "OVER") {
    trapCls = "trap-over"; trapTxt = "OVER";
  }
  const sigCls = alertOn ? "blm-sig-active" : "blm-sig-inactive";
  const sigTxt = alertOn ? "BLM ACTIVE" : "BLM —";
  // BETTABLE vs NON-ACTIONABLE — EXACTLY the Auto-Bet executor's gate: an
  // actionable opportunity is an ELIGIBLE game (genuinely live + LIVE
  // market) INSIDE the trade execution window
  // (75% — the alert's own floor — up to 92%, armed at the relaxed execution
  // pace bar, only once 70+ points are on the board, AND at a price above the
  // band's break-even).  Outside the window PokerBet has closed the total market and the
  // engine does not attempt the bet.  Visible-but-non-actionable
  // alerts carry the reason on hover, so a shown alert is never mistaken
  // for a bet the engine will actually take.  The window verdict is served
  // by the API from the ONE definition the executor gate also uses.
  const elig = g.under_alert_eligibility || {};
  const win = g.under_alert_execution_window || {};
  const inWindow = win.in_window === true;
  // The engine trades on the RELAXED execution bar, NOT on the on-screen
  // alert (which stays at the alert's own 1.04 class).  This badge mirrors
  // the ENGINE, so it keys on eligibility + the served window verdict —
  // and that verdict already folds in the armed pace bar, the score floor
  // and the price floor, so the two cannot disagree.
  const bettable = isBettable(g);
  const btTxt = bettable ? "BETTABLE" : "NON-ACTIONABLE";
  const btCls = bettable ? "blm-bt-yes" : "blm-bt-no";
  const btWhy = bettable
    ? "eligible AND inside the execution window (pace armed at the relaxed bar) — Auto-Bet will take the UNDER"
    : (!inWindow ? (win.reason || "outside the execution window")
       : (elig.reason || "not eligible"));
  return `<div class="blm-signal-row">
    <span class="blm-sig-label">SIGNAL</span>
    <span class="${sigCls}">${sigTxt}</span>
    <span class="blm-sig-label">DIR</span>
    <span class="${dirCls}">${esc(direction)}</span>
    <span class="blm-sig-label">CP</span>
    <span class="blm-sig-checkpoint">${esc(cpLabel)}</span>
    <span class="blm-sig-label">LINE</span>
    <span class="blm-sig-line">${esc(trigLine)}</span>
    <span class="blm-sig-trap ${trapCls}">${trapTxt}</span>
    <span class="blm-sig-bettable ${btCls}" title="${esc(btWhy)}">${btTxt}</span>
  </div>`;
}

/* ── EXECUTION TRACE ROW — alert → bet traceability ─────────────────────
   Shows the alert ID, checkpoint, execution ID, provider reference, and
   status/reason for any execution bound to this game.
   Every value is from the API — nothing fabricated. */
function execTraceHTML(exec) {
  if (!exec) return "";
  const statusRaw = String(exec.execution_state || exec.status || "UNKNOWN").toUpperCase();
  let statusCls = "et-val";
  if (statusRaw === "ACCEPTED") statusCls = "et-accepted";
  else if (statusRaw === "REJECTED") statusCls = "et-rejected";
  else if (statusRaw === "BLOCKED") statusCls = "et-blocked";
  else if (statusRaw === "PENDING" || statusRaw === "SUBMITTING" || statusRaw === "SUBMITTED") statusCls = "et-pending";
  else if (statusRaw === "WOULD_BET") statusCls = "et-pending";
  const reason = exec.error_message || exec.error_code;
  return `<div class="exec-trace">
    <span><span class="et-label">ALERT </span><span class="et-alert">${esc(exec.alert_id || "–")}</span></span>
    <span><span class="et-label">CP </span><span class="et-val">${esc(exec.checkpoint != null ? `@${exec.checkpoint}%` : "–")}</span></span>
    <span><span class="et-label">SEL </span><span class="et-val">${esc(exec.selection || "–")}</span></span>
    <span><span class="et-label">LINE </span><span class="et-val">${exec.price != null ? num1(exec.price) : "–"}</span></span>
    <span><span class="et-label">STAKE </span><span class="et-val">${exec.stake_amount != null ? money(exec.stake_amount) : "–"}</span></span>
    <span><span class="et-label">STATUS </span><span class="${statusCls}">${esc(statusRaw)}</span></span>
    ${exec.provider_ref ? `<span><span class="et-label">REF </span><span class="et-ref">${esc(exec.provider_ref)}</span></span>` : ""}
    ${exec.execution_id ? `<span><span class="et-label">EXEC </span><span class="et-val">${esc(exec.execution_id)}</span></span>` : ""}
    ${reason ? `<span><span class="et-label">REASON </span><span class="et-reason">${esc(reason)}</span></span>`
      : (exec.rejection_reason ? `<span><span class="et-label">REASON </span><span class="et-reason">${esc(exec.rejection_reason)}</span></span>` : "")}
  </div>`;
}
/* __CARD_ALERT_BEGIN__ */
/* ── ACTIVE ALERT CARD STATE (directive 2026-09-28) ───────────────────
   YELLOW BORDER = an ACTIVE BLM alert on THIS game (matched by canonical
   game_id from the backend's alert block — never team names).  It must
   never mean that a bet was placed.  Explicit card states:
     NORMAL        no alert
     ACTIVE_ALERT  yellow border + 🟡 badge + alert info + [ PLACE BET ]
     RESULTED      settled verdict lives in RESULTED ALERTS (no border)
   The [ PLACE BET ] action submits ONLY values the backend serves for
   this game (game_id / market / side / sealed triggered line) plus the
   user's stake, through the SAME validated manual-wager endpoint as
   the manual form — the backend revalidates market availability, the
   current line, stake, unit config and the kill switch, and rejects a
   stale line with 409.  It never constructs identity from stale
   frontend state and it never arms the automated wager worker. */
function cardAlertState(g) {
  const ua = (g && g.under_alert) || {};
  const q3 = (g && g.under_alert_q3_break) || {};
  if (ua.active || q3.active) return "ACTIVE_ALERT";
  // RESULTED: the alert's game has ended / its outcome block carries a
  // settled verdict — the yellow border is REMOVED and the verdict lives
  // in the RESULTED ALERTS panel (underlying data is never deleted).
  const oc = (g && g.under_alert_outcome) || {};
  if ((g && g.status === "ended") || oc.status != null) return "RESULTED";
  return "NORMAL";
}

function cardAlertBadgeHTML(g) {
  if (cardAlertState(g) !== "ACTIVE_ALERT") return "";
  const ua = (g && g.under_alert) || {};
  const q3 = (g && g.under_alert_q3_break) || {};
  const alertBlock = ua.active ? ua : q3;
  const side = "UNDER";                  // both BLM alert families are UNDER
  const cp = alertBlock.checkpoint;
  const cpLabel = (String(cp) === "Q3_BREAK") ? "Q3"
    : (cp != null ? `Q${cp}` : "–");
  const line = alertBlock.trigger_line != null ? num1(alertBlock.trigger_line) : "–";
  return `
    <div class="card-alert-banner">
      <span class="card-alert-badge">🟡 ${side} ALERT</span>
      <span class="card-alert-info">${esc(cpLabel)} · Triggered Line: ${esc(line)}${alertBlock.triggered_at ? ` · ${fmtTime(alertBlock.triggered_at)}` : ""}</span>
      <button type="button" class="card-place-bet" data-game-id="${esc(g.game_id)}" data-side="${side}" data-line="${alertBlock.trigger_line != null ? esc(alertBlock.trigger_line) : ""}">PLACE BET</button>
    </div>`;
}
/* __CARD_ALERT_END__ */

function cardHTML(g, ui, alertEnter) {
  const invalid = g.quality_status === "INVALID";
  const liveNow = isActuallyLive(g);
  const liveCls = invalid ? "chip-excluded"
    : (liveNow ? "chip-live" : (g.status === "ended" ? "chip-ended" : "chip-stale"));
  const liveTxt = invalid ? "EXCLUDED" : (liveNow ? "LIVE" : g.status === "ended" ? "ENDED" : "STALE");
  const score = (v) => (v == null ? "–" : v);
  const m = g.market || {};
  const p = g.projector || {};
  const cz = state.cardZ.get(g.game_id);
  const currentLine = p.live_total_line ?? m.total_line;
  const currentLineLive = liveNow && (p.market_status || m.market_status) === "LIVE";
  const exec = (state.betting && state.betting.recent || []).find(
    (r) => String(r.game_id) === String(g.game_id));
  const ua = g.under_alert || {};
  const q3 = g.under_alert_q3_break || {};
  const alertOn = !!(ua.active || q3.active);
  const gameControls = state.betting && state.betting.game_controls || {};
  const gameAutoBet = Object.prototype.hasOwnProperty.call(gameControls, String(g.game_id))
    ? gameControls[String(g.game_id)] !== false : true;
  const autoState = state.betting == null ? "UNKNOWN"
    : !(state.betting.enabled && gameAutoBet) ? "BLOCKED"
      : alertOn ? "ARMED" : "IDLE";
  const executionState = exec ? String(exec.execution_state || exec.status || "UNKNOWN").toUpperCase() : autoState;
  const direction = exec && exec.selection ? String(exec.selection).toUpperCase()
    : (alertOn ? "UNDER" : "–");
  const detOpen = !!(ui && ui.detOpen);
  const chartsOpen = !!(ui && ui.chartsOpen);
  // opening / current / closing line movement indicator
  const openLine = m.opening_line;
  const currLine = (g.projector || {}).live_total_line ?? m.total_line;
  const closeLine = m.closing_line;
  const lineChangeDir = (openLine != null && currLine != null)
    ? (currLine > openLine ? "\u25b2" : currLine < openLine ? "\u25bc" : "=") : "";
  return `
    <div class="card-head">
      <span class="cat-badge ${esc(g.classification)}">${esc(g.classification)}</span>
      <span class="comp-name">${esc(g.competition_slug || g.competition || "")}</span>
      <span class="${liveCls}">${liveTxt}</span>
    </div>
    <div class="card-alert-slot">${cardAlertBadgeHTML(g)}</div>
    <div class="scoreboard">
      <div class="team"><div class="team-name">${esc(g.home_team)}</div>
        <div class="team-score home">${score(g.home_score)}</div></div>
      <div class="vs">vs</div>
      <div class="team away"><div class="team-name">${esc(g.away_team)}</div>
        <div class="team-score away">${score(g.away_score)}</div></div>
    </div>
    ${gameStateHTML(g)}
    ${finalResultHTML(g)}
    ${paceStripHTML(g)}
    <div class="card-z" id="cardZ_${esc(g.game_id)}">pace Z: <b>${cz && cz.pending ? "…" : zDisplay(cz ? cz.z : null)}</b>${cz && !cz.pending && cz.n != null ? ` <span class="muted">(N=${cz.n})</span>` : ""}</div>
    ${liveMarketHTML(g)}
    ${blmAlertStateRowHTML(g)}
    <form class="manual-bet" data-game-id="${esc(g.game_id)}" data-line="${currentLineLive ? esc(currentLine ?? "") : ""}">
      <span>MANUAL TOTAL</span><select name="direction" aria-label="Manual wager direction"><option value="UNDER">UNDER</option><option value="OVER">OVER</option></select>
      <label>Stake <input name="stake" type="number" min="0.01" step="0.01" value="${state.betting && state.betting.unit_price != null ? esc(state.betting.unit_price) : ""}" aria-label="Stake amount"></label>
      <span>LINE ${currentLineLive ? num(currentLine, 1) : "–"}</span>
      <button type="submit" ${!(state.betting && state.betting.enabled && currentLineLive && currentLine != null) ? "disabled" : ""}>BET</button>
    </form>
    <div class="market-compact">
      <span title="Opening total line">OPEN <b>${num(openLine, 1)}</b></span>
      <span title="Current live total line">${lineChangeDir} CURRENT <b>${num(currLine, 1)}</b></span>
      <span title="Closing total line">CLOSE <b>${num(closeLine, 1)}</b></span>
    </div>
    <div class="card-state-pill ${gameMatchesGameState(g, "live") ? "csp-live" : "csp-off"}">STATE ${esc((() => {
      if (g.quality_status === "INVALID") return "INVALID";
      if (gameMatchesGameState(g, "live")) return "LIVE";
      return g.status === "ended" ? "ENDED" : "STALE";
    })())}</div>
    <div class="trade-state">
      <span class="trade-alert ${alertOn ? "is-active" : ""}">BLM ${alertOn ? "ACTIVE" : "\u2014"}</span>
      <span class="trade-direction">${esc(direction)}</span>
      <span class="trade-execution exec-${esc(executionState.toLowerCase())}" title="Execution state">${esc(executionState)}</span>
    </div>
    ${execTraceHTML(exec)}
    <div class="auto-game-state">AUTO BET ${esc(autoState)} <span class="muted">· global ${state.betting && state.betting.enabled ? "ON" : "OFF"}</span>
      <button type="button" class="game-auto-toggle" data-game-id="${esc(g.game_id)}" data-enabled="${gameAutoBet ? "true" : "false"}" ${!liveNow ? "disabled" : ""}>GAME ${gameAutoBet ? "ON" : "OFF"}</button></div>
    ${histBadgeHTML(g, alertEnter || null)}
    ${invalid ? gatedNoteHTML(g) : ""}
    <details class="card-charts" ${chartsOpen ? "open" : ""}>
      <summary data-label="CHARTS">CHARTS ${chartsOpen ? "▾" : "▸"}</summary>
      <div class="spark"><canvas></canvas></div>
    </details>
    <details class="card-details" ${detOpen ? "open" : ""}>
      <summary data-label="DETAILS">DETAILS ${detOpen ? "▾" : "▸"}</summary>
      <div class="cd-grid">
        <div class="cd-item"><span class="cd-k">Opening line</span><span class="cd-v">${num(m.opening_line, 1)}${m.opening_line_at ? ` <span class="muted">@ ${(m.opening_line_at || "").slice(11, 19)}Z</span>` : ""}</span></div>
        <div class="cd-item"><span class="cd-k">Closing line</span><span class="cd-v">${num(m.closing_line, 1)}${m.closing_line_at ? ` <span class="muted">@ ${(m.closing_line_at || "").slice(11, 19)}Z</span>` : ""}</span></div>
        <div class="cd-item"><span class="cd-k">Market source</span><span class="cd-v">${esc(m.market_source || "–")}</span></div>
        <div class="cd-item"><span class="cd-k">Quality</span><span class="cd-v">${esc(g.quality_status || "OK")}</span></div>
        <div class="cd-item"><span class="cd-k">Snapshots</span><span class="cd-v">${g.snapshot_count || 0}</span></div>
        <div class="cd-item"><span class="cd-k">Status</span><span class="cd-v">${esc(g.status || "–")}</span></div>
      </div>
    </details>
    <div class="card-foot">
      <span>${fmtTime(g.last_update)}</span>
      <span>id ${esc(g.game_id)}</span>
    </div>`;
}

function makeSpark(canvas, g) {
  if (!hasChart()) return null;
  const ctx = canvas.getContext("2d");
  const chart = new Chart(ctx, {
    type: "line",
    data: { labels: [], datasets: [
      { label: g.home_team, data: [], borderColor: ChartColor.home, borderWidth: 1.6, pointRadius: 0, tension: .25 },
      { label: g.away_team, data: [], borderColor: ChartColor.away, borderWidth: 1.6, pointRadius: 0, tension: .25 },
    ]},
    options: {
      responsive: true, maintainAspectRatio: false,
      animation: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: { display: false },
        y: { display: false, suggestedMin: 0 },
      },
    },
  });
  updateSpark(chart, g);
  return chart;
}

function updateSpark(chart, g) {
  if (!chart) return;
  const h = g.history || [];
  chart.data.labels = h.map((s) => fmtTime(s.t));
  chart.data.datasets[0].data = h.map((s) => s.home);
  chart.data.datasets[1].data = h.map((s) => s.away);
  chart.update("none");
}

/* bind a card's collapsible CHARTS / DETAILS sections.  Each card keeps
   its own open state across the 5s re-renders (independent per card; the
   persisted prefs only seed brand-new cards). */
function bindCardSections(el, card) {
  const det = el.querySelector("details.card-details");
  if (det) det.addEventListener("toggle", () => {
    setSectionLabel(det);
    if (card) card.detOpen = det.open;
  });
  const ch = el.querySelector("details.card-charts");
  if (ch) ch.addEventListener("toggle", () => {
    setSectionLabel(ch);
    if (card) card.chartsOpen = ch.open;
  });
  el.querySelectorAll("details").forEach(setSectionLabel);
}

function ensureCardZ(g) {
  const id = g.game_id;
  if (state.cardZ.has(id)) return;          // cached or already in flight
  state.cardZ.set(id, { pending: true });   // mark in flight (prevents duplicate fetches)
  fetch(API_GAME_PACE_Z(id))
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      state.cardZ.set(id, d || { z: null, n: null });
      const el = document.getElementById("cardZ_" + id);
      if (el) {
        const z = d ? d.z : null;
        const n = d ? d.n : null;
        el.innerHTML = `pace Z: <b>${zDisplay(z)}</b>${n != null ? ` <span class="muted">(N=${n})</span>` : ""}`;
      }
    })
    .catch(() => { state.cardZ.set(id, { z: null, n: null }); });
}

function renderCards(payload) {
  const grid = $("grid");
  // keyed on the FULL payload so the cue fires even in a filtered view
  alertTradableArmed(payload.games || []);
  // Competition filter operates on the CANONICAL competition identifier
  // carried by each game record (competition_slug from the authoritative
  // source metadata), never a display alias.  The button's data-filter
  // value is that identifier; empty = ALL (no filter).  No competition
  // slug is hard-coded here — the comparison is generic.
  let games = (payload.games || []).filter(
    (g) => !state.filter || g.competition_slug === state.filter,
  );
  // COHORT VIEW (operator directive 2026-11-01): display ONLY the games inside the
  // execution window — the set Auto-Bet can actually take.  Usually empty between
  // triggers; that is the honest state, not a discovery failure.  The verdict is the
  // API's own under_alert_execution_window, the same one the executor gates on.
  const preWindowCount = games.length;
  if (state.windowOnly) {
    games = games.filter((g) => (g.under_alert_execution_window || {}).in_window === true);
  }
  games = games.filter((g) => {
    const a = g.under_alert || {}, q = g.under_alert_q3_break || {};
    const active = !!(a.active || q.active);
    const cp = a.checkpoint ?? q.checkpoint;
    const execForGame = (state.betting && state.betting.recent || []).find(
      (r) => String(r.game_id) === String(g.game_id));
    // Direction: UNDER from active alert; OVER from execution selection if present;
    // also from under_alert_outcome direction if the alert resolved as OVER.
    let dir = active ? "UNDER" : "";
    if (!dir && execForGame && execForGame.selection) {
      const sel = String(execForGame.selection).toUpperCase();
      if (sel === "OVER" || sel === "UNDER") dir = sel;
    }
    const hasExec = !!execForGame;
    return (!state.checkpointFilter || String(cp) === state.checkpointFilter)
      && (!state.directionFilter || dir === state.directionFilter)
      && (!state.alertStateFilter || (state.alertStateFilter === "ACTIVE") === active)
      && (!state.betStateFilter || (state.betStateFilter === "EXECUTED") === hasExec)
      && gameMatchesGameState(g, state.gameStateFilter)
      && gameMatchesSearch(g, state.search);
  });
  const visible = state.hideNonLive
    ? games.filter(isActuallyLive)
    : games;
  syncLiveToggle(games.length, visible.length);
  if (state.windowOnly) {
    const cnt = $("liveCount");
    if (cnt) cnt.textContent =
      `${visible.length} in execution window · ${preWindowCount - visible.length} outside`;
  }
  const seen = new Set();
  for (const g of visible) {
    seen.add(g.game_id);
    ensureCardZ(g);
    let card = state.cards.get(g.game_id);
    if (!card) {
      const el = document.createElement("div");
      el.className = "card";
      const ui = {
        detOpen: !prefGet(PREF.GAME_DETAILS, true),   // DETAILS collapsed by default
        chartsOpen: !prefGet(PREF.CHARTS, false),     // CHARTS visible by default
      };
      el.innerHTML = cardHTML(g, ui);
      el.addEventListener("click", (ev) => {
        if (ev.target.closest(".manual-bet")) return;
        if (ev.target.closest(".card-place-bet")) return;   // bet action, not modal
        // clicks inside the CHARTS / DETAILS sections only toggle the
        // section — they never open the detail modal
        if (ev.target.closest("details")) return;
        openModal(g.game_id);
      });
      grid.appendChild(el);
      const canvas = el.querySelector(".spark canvas");
      const spark = makeSpark(canvas, g);
      state.cards.set(g.game_id, { el, spark, lastScore: null, detOpen: ui.detOpen, chartsOpen: ui.chartsOpen });
      card = state.cards.get(g.game_id);
      bindCardSections(el, card);
    }
    // score change → flash
    const nowScore = `${g.home_score}|${g.away_score}`;
    if (card.lastScore && card.lastScore !== nowScore) {
      card.el.classList.remove("flash");
      void card.el.offsetWidth;
      card.el.classList.add("flash");
    }
    card.lastScore = nowScore;
    // ── ACTIVE ALERT card state (directive 2026-09-28): the yellow
    // border marks an ACTIVE BLM alert on THIS canonical game_id —
    // matched from the backend's own alert block, never team names, and
    // NEVER a placed bet.  Only ACTIVE_ALERT gets the border; a settled
    // game (border removed) hands its verdict to RESULTED ALERTS.
    const alertState = cardAlertState(g);
    card.el.classList.toggle("card-alert-active", alertState === "ACTIVE_ALERT");
    card.el.classList.toggle("card-alert-resulted", alertState === "RESULTED");
    // repaint the alert banner (badge/info/bet) without rebuilding the
    // card; the wager action itself is never armed automatically
    const bannerHost = card.el.querySelector(".card-alert-slot");
    if (bannerHost) {
      const bannerHTML = cardAlertBadgeHTML(g);
      if (bannerHost.innerHTML !== bannerHTML) bannerHost.innerHTML = bannerHTML;
    }
    // the card ELEMENT carries the settled result's accent class — applied
    // for an ended+settled game, removed otherwise (never a stale colour)
    const frCls = finalResultCardClass(g);
    for (const c of ["card-result-under", "card-result-over",
                     "card-result-push"]) {
      card.el.classList.toggle(c, c === frCls);
    }
    // historical-condition entry tracking: pulse ONLY on level entry /
    // escalation (null→base→strong), never on steady 5s refreshes and
    // never on downgrades (strong→base renders the weaker badge silently).
    // The pace-state level (primary condition) outranks the legacy tiers;
    // it consumes the authoritative /historical-context payload only.
    const legacyLvl = liveAlertOf(g);
    const ctxLvl = paceStateLevel(g.historical_context);
    // backend alert gate: an ineligible game yields NO level, so its pulse
    // and cue state reset to null and it cannot fire from a stale state.
    const alLvl = alertEligible(g) ? (ctxLvl || legacyLvl) : null;
    const entered = alertEscalation(card.prevAlert, alLvl);
    card.prevAlert = alLvl;
    // the cue obeys the re-fire cooling-off: a suppressed re-fire is silent.
    // The badge and its pulse are untouched — they report the live condition,
    // which is exactly what stays true during a cooldown.
    if (entered && !underAlertRefireCooling(g)) alertAudio(entered);
    // re-render while preserving each card's CHARTS / DETAILS state
    card.el.innerHTML = cardHTML(g, { detOpen: card.detOpen, chartsOpen: card.chartsOpen }, entered);
    bindCardSections(card.el, card);
    if (card.spark) {
      const holder = card.el.querySelector(".spark");
      holder.innerHTML = "";
      holder.appendChild(card.spark.canvas);
      updateSpark(card.spark, g);
    } else {
      const canvas = card.el.querySelector(".spark canvas");
      card.spark = makeSpark(canvas, g);
    }
  }
  for (const [gid, card] of state.cards) {
    if (!seen.has(gid)) {
      card.el.remove();
      if (card.spark) card.spark.destroy();
      state.cards.delete(gid);
    }
  }
  $("empty").style.display = games.length ? "none" : "block";
}

/* ── Detail modal ────────────────────────────────────────── */

function openModal(gameId) {
  if (!$("modalBackdrop").hidden) return; // already open — keep current view
  state.modalGameId = gameId;
  state.modalDetailOk = null;
  state.modalZText = null; // fresh game — readout awaits its own fetch
  state.modalGapText = null; // fresh game — gap readout awaits its own fetch
  state.modalZMeta = null; // fresh game — authoritative Z payload awaits its fetch
  state.modalAlertLevel = null; // fresh game — alert pulse state resets
  $("modalBackdrop").hidden = false;
  document.body.style.overflow = "hidden";
  // render immediately from the live payload (never an empty overlay)
  const live = state.games.find((g) => g.game_id === gameId);
  if (live) renderModal(live);
  else $("modalBody").innerHTML = `<div class="empty">Loading…</div>`;
  loadModalDetail(gameId);
}

function closeModal() {
  $("modalBackdrop").hidden = true;
  document.body.style.overflow = "";
  state.modalGameId = null;
  state.modalDetailOk = null;
  state.modalAlertLevel = null;
  for (const k in state.modalCharts) {
    if (state.modalCharts[k]) state.modalCharts[k].destroy();
  }
  state.modalCharts = {};
}

function modalPanel(title, inner) {
  return `<div class="m-panel"><h4>${title}</h4>${inner}</div>`;
}

// authoritative PACE Z display: the value is the API z formatted to 2dp
// (sign-explicit).  Formatting only — never recomputed in the browser.
function zDisplay(z) {
  return z == null ? "n/a" : (z > 0 ? "+" : "") + num(z, 2);
}

/* ── Historical under-condition presentation ──────────────────
   Builders below compare CURRENT authoritative state (game payload
   projector fields + the /pace-z payload) against the FIXED archive
   findings and render badges/panels.  Pure state→level selection
   lives in histAlertLevel() above; these functions only format. */

// canonical period Q1..Q4 from the stored period label ("4th Quarter"),
// numeric quarter fallback; null for Half End / non-quarter states
function periodQOf(g) {
  const pl = String(g.period_label || "");
  const m = /^\s*([1-4])/.exec(pl);
  if (m) return "Q" + m[1];
  if (g.quarter != null && g.quarter >= 1 && g.quarter <= 4) return "Q" + g.quarter;
  return null;
}

function isCyberGame(g) {
  return /^CYBER/i.test(String(g.classification || ""))
    || g.provider === "CYBER"
    || /cyber/i.test(String(g.competition_slug || ""));
}

// observed market line + freshness classification (LIVE/STALE/MISSING
// at the 300s backend threshold) — never re-derived differently
function liveLineState(g) {
  const p = g.projector || {}, m = g.market || {};
  const line = p.live_total_line != null ? p.live_total_line : m.total_line;
  const age = p.market_age_seconds != null ? p.market_age_seconds : m.total_line_age_s;
  const mstatus = p.market_status || mktStatusWord(age, line != null);
  return { line, age, mstatus };
}

function signedNum(v, d = 2) {
  return v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(d);
}

// card-level condition level — the /live list carries no z, so this
// never escalates past "strong"; the modal re-evaluates with the
// authoritative stored z from the /pace-z payload.
function liveAlertOf(g) {
  if (!g || !isActuallyLive(g) || g.quality_status === "INVALID") return null;
  const p = g.projector || {};
  const st = liveLineState(g);
  if (st.line == null) return null;
  return histAlertLevel({ hasLine: true, periodQ: periodQOf(g),
    progressPct: p.progress_pct, paceGap: p.pace_gap, z: null });
}

function marketChipHTML(mstatus) {
  if (mstatus === "STALE") return '<span class="al-chip al-stale">MARKET STALE</span>';
  if (mstatus === "LIVE") return '<span class="al-chip al-live">MARKET: LIVE</span>';
  return "";
}

function cyberNoteHTML(compact) {
  const note = `CYBER HISTORICAL CONTEXT — observation UNDER ${CYBER_HIST.obs} · `
    + `equal-game ${CYBER_HIST.game} · settled games ${CYBER_HIST.n}`;
  return compact
    ? `${note} · <span class="al-limited">LIMITED SAMPLE</span>`
    : `${note}<br><span class="al-limited">LIMITED SAMPLE — ${CYBER_HIST.n} SETTLED GAMES</span>`;
}

// RELATIVE PACE — HISTORICAL STATE.  The operator reads, explicitly: the
// benchmark IDENTITY, the HISTORICAL N of the relative-pace benchmark, the
// HISTORICAL MEAN, both pace values with their direction against that mean,
// and each relationship as its own literal TRUE/FALSE.
//
// EVERY value comes from the authoritative /historical-context payload.  The
// browser recomputes NOTHING: the directions are server-evaluated labels and
// the verdicts are payload booleans.
//
// The N shown here is the RELATIVE-PACE benchmark N (state_mean_n) — a
// SEPARATE calculation from the Z-score benchmark N, which is rendered only
// in the PACE Z-SCORE panel.  The two are never presented as one population.
function relPaceHTML(ctx) {
  if (!ctx || ctx.status !== "matched") return "";
  const ident = (k, v) =>
    `<div class="rp-ident"><span class="k">${k}</span>`
    + `<span class="v">${esc(v == null ? "–" : v)}</span></div>`;
  const pace = (k, v, dir) =>
    `<div class="rp-pace">`
    + `<div class="al-row"><span class="k">${k}</span>`
    + `<span class="v">${num(v, 3)} <span class="u">pts/min</span></span></div>`
    + `<div class="al-row rp-cmp"><span class="k">vs mean</span>`
    + `<span class="v">${esc(dir == null ? "–" : dir)}</span></div></div>`;
  const mu = ctx.state_mean_pace == null ? "–"
    : Number(ctx.state_mean_pace).toFixed(3) + " pts/min";
  return `<div class="rp-block">`
    + `<div class="rp-title">RELATIVE PACE — HISTORICAL STATE</div>`
    + ident("Provider", ctx.state_mean_provider)
    + ident("Competition", ctx.state_mean_competition)
    + ident("Period", ctx.state_mean_period)
    + ident("State", ctx.state_mean_state)
    + ident("Historical N", ctx.state_mean_n != null
        ? Number(ctx.state_mean_n).toLocaleString("en-US") : "–")
    + ident("Historical μ", mu)
    + pace("ACTUAL PACE", ctx.actual_pace, ctx.actual_vs_state_mean)
    + pace("REQUIRED PACE", ctx.required_pace, ctx.required_vs_state_mean)
    + paceStateHTML(ctx)
    + `</div>`;
}

// The three relationships, each its OWN literal TRUE/FALSE — no quadrant of
// the 2x2 can be hidden.  The verdicts are authoritative payload booleans
// rendered verbatim; the operator never infers a relationship from the z
// value, the pace gap, a colour or the raw numbers.
function paceStateHTML(ctx) {
  if (!ctx || ctx.status !== "matched") return "";
  const line = (label, ok) =>
    `<div class="rp-state-line ${ok ? "rp-true" : "rp-false"}">`
    + `${label} — TRUE/FALSE → <b>${ok ? "TRUE" : "FALSE"}</b></div>`;
  const actualBelow = ctx.actual_below_state_mean === true;
  const reqAtOrAbove = ctx.required_ge_state_mean === true;
  const both = ctx.both_conditions_true === true;
  return `<div class="rp-state">`
    + line("ACTUAL &lt; MEAN", actualBelow)
    + line("REQUIRED &ge; MEAN", reqAtOrAbove)
    + line("BOTH CONDITIONS TRUE", both)
    + `</div>`;
}

// HISTORICAL CONTEXT block — shown when BOTH conditions are TRUE: the
// frozen whole-archive QUALIFYING-cell rates (the primary-cell population
// the forensic audit froze on 2026-09-11), with the archive baseline
// alongside.  Server-served display constants, never browser arithmetic,
// and explicitly labelled historical / descriptive: these are NOT the
// current game's rate and NOT a forward claim.
function histContextHTML(ctx) {
  if (!ctx || ctx.status !== "matched" || !ctx.both_conditions_true) return "";
  const fmt = (v, d = 2) => (v == null ? "–" : Number(v).toFixed(d) + "%");
  const ni = (v) => (v == null ? "–" : Number(v).toLocaleString("en-US"));
  return `<div class="hc-block">`
    + `<div class="rp-title">HISTORICAL CONTEXT</div>`
    + `<span class="al-line"><b>${fmt(ctx.qualifying_under_pct)} UNDER</b> — observation rate</span>`
    + `<span class="al-line"><b>${fmt(ctx.qualifying_equal_game_under_pct)} UNDER</b> — equal-game rate</span>`
    + `<span class="al-line"><b>${ni(ctx.qualifying_games)}</b> qualifying games</span>`
    + `<span class="al-line"><b>${ni(ctx.qualifying_observations)}</b> qualifying observations</span>`
    + `<span class="al-line"><b>${fmt(ctx.archive_baseline_under_pct)}</b> archive baseline</span>`
    + `<span class="al-line muted">Frozen whole-archive figures `
    + `(${esc(ctx.frozen_audit_utc || "2026-09-11")} audit) — historical / `
    + `descriptive only, not this game's rate and not a forward claim.</span>`
    + `</div>`;
}

// compact card badge — shown while the condition holds, removed the
// moment it ceases; z is unknown here so only base/strong can appear.
// The pace-state (primary) level outranks the legacy pace-gap tiers.
function histBadgeHTML(g, entered) {
  if (!g || !isActuallyLive(g) || g.quality_status === "INVALID") return "";
  const p = g.projector || {};
  const st = liveLineState(g);
  if (st.line == null) return "";                     // missing line → no alert
  const lvl = alertEligible(g)
    ? (paceStateLevel(g.historical_context) || liveAlertOf(g)) : null;
  const cyber = isCyberGame(g);
  if (!lvl && !cyber) return "";
  const meta = lvl ? HIST_ALERTS[lvl] : null;
  const flash = entered ? " al-in" : "";
  const head = meta
    ? `<span class="hb-title al-${lvl}">${meta.label}</span>`
    : `<span class="hb-title hb-title-ctx">CYBER HISTORICAL CONTEXT</span>`;
  const stateLine = [];
  const ctx = g.historical_context;
  if (lvl === "pace-state" && ctx && ctx.status === "matched") {
    // primary condition: the two league/state-relative relationships shown
    // as explicit TRUE/FALSE chips (never inferred from the raw numbers)
    stateLine.push(`actual &lt; mean: ${ctx.actual_below_state_mean === true ? "TRUE" : "FALSE"}`);
    stateLine.push(`required &ge; mean: ${ctx.required_ge_state_mean === true ? "TRUE" : "FALSE"}`);
  } else {
    if (p.pace_gap != null) stateLine.push(`pace gap ${signedNum(p.pace_gap, 2)}`);
  }
  const q = periodQOf(g);
  if (q && p.progress_pct != null) stateLine.push(`${q} ${num(p.progress_pct, 0)}%`);
  const histLine = meta
    ? `<span class="hb-hist">${meta.obs} obs UNDER · ${meta.game} equal-game · N=${meta.n}</span>`
    : "";
  const cy = cyber ? `<div class="hb-cyber">${cyberNoteHTML(true)}</div>` : "";
  return `<div class="hist-badge${lvl ? " al-" + lvl : " al-ctx"}${flash}">`
    + `<div class="hb-head">${head}${marketChipHTML(st.mstatus)}</div>`
    + (stateLine.length ? `<div class="hb-state">${stateLine.join(" · ")}</div>` : "")
    + (histLine ? `<div class="hb-hist">${histLine}</div>` : "")
    + cy
    + `</div>`;
}

// full modal UNDER panel — the prominent, unmistakable presentation:
// every CURRENT authoritative live indicator (pace gap, pace Z, period,
// progress), the canonical competition, the matched level's fixed archive
// statistics and the market freshness marker.  UNDER only.
function histPanelHTML(g) {
  if (!g || !isActuallyLive(g) || g.quality_status === "INVALID") return "";
  const p = g.projector || {};
  const st = liveLineState(g);
  if (st.line == null) return "";                     // missing line → no alert
  const zm = state.modalZMeta || {};
  const ctx = g.historical_context;
  const lvl = alertEligible(g)
    ? (paceStateLevel(ctx)
       || histAlertLevel({ hasLine: true, periodQ: periodQOf(g),
         progressPct: p.progress_pct, paceGap: p.pace_gap, z: zm.z }))
    : null;
  const meta = lvl ? HIST_ALERTS[lvl] : null;
  const cyber = isCyberGame(g);
  const matched = ctx && ctx.status === "matched";
  if (!meta && !cyber && !matched) return "";
  const q = periodQOf(g);
  const score = (g.home_score != null && g.away_score != null)
    ? g.home_score + g.away_score : null;
  const slg = (score != null && st.line != null)
    ? Number((score - st.line).toFixed(1)) : null;
  // every current indicator, from authoritative values only (never recomputed)
  const rows = [];
  rows.push(`<div class="al-row"><span class="k">Live line</span><span class="v">${num(st.line, 1)}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Score</span><span class="v">${score != null ? score : "–"}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Score − line</span><span class="v">${signedNum(slg, 1)}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Actual pace</span><span class="v">${num(p.actual_pts_per_min, 2)} <span class="u">pts/min</span></span></div>`);
  if (ctx && ctx.status !== "matched") {
    rows.push(`<div class="al-row"><span class="k">Historical context</span><span class="v">NO MATURE HISTORICAL CONTEXT</span></div>`);
  }
  rows.push(`<div class="al-row"><span class="k">Required pace</span><span class="v">${num(p.required_pts_per_min, 2)} <span class="u">pts/min</span></span></div>`);
  rows.push(`<div class="al-row"><span class="k">Pace gap</span><span class="v">${signedNum(p.pace_gap, 2)} <span class="u">pts/min</span></span></div>`);
  rows.push(`<div class="al-row"><span class="k">Pace Z</span><span class="v">${zDisplay(zm.z)}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Period</span><span class="v">${esc(q || g.period_label || "–")}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Q4</span><span class="v">${q === "Q4" ? "YES" : "NO"}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Progress</span><span class="v">${p.progress_pct != null ? num(p.progress_pct, 1) + "%" : "–"}</span></div>`);
  rows.push(`<div class="al-row"><span class="k">Competition</span><span class="v">${esc(g.competition_slug || g.competition || "–")}</span></div>`);
  const head = meta
    ? `<span class="al-title">${meta.label}</span>`
    : '<span class="al-title al-title-ctx">RELATIVE-PACE STATE</span>';
  // RELATIVE-PACE CONTEXT (four values + the two evaluated comparisons +
  // benchmark identity) and the prominent state indicator — the primary
  // presentation.  When BOTH conditions are TRUE, the frozen whole-archive
  // qualifying rates follow (API-served constants, never browser arithmetic).
  const rp = relPaceHTML(ctx);
  const hc = histContextHTML(ctx);
  // legacy pace-gap tier statistics keep their fixed-constant block; the
  // pace-state level presents its rates through hc above (one headline).
  const legacyHist = meta && lvl !== "pace-state"
    ? `<div class="al-hist"><span class="al-big">HISTORICAL UNDER CONDITION</span>`
      + `<span class="al-line"><b>${meta.obs}</b> observation UNDER rate</span>`
      + `<span class="al-line"><b>${meta.game}</b> mean per-game UNDER rate</span>`
      + `<span class="al-line"><b>${meta.n}</b> settled games</span></div>`
    : "";
  // matched-key settled-population frequencies — explicitly labelled
  // MATCHED-KEY HINDSIGHT (whole settled population of this benchmark key,
  // including this game); always secondary, never a substitute for the
  // frozen qualifying-cell rates above
  const kh = (matched && ctx.key_hindsight_under_pct != null)
    ? `<div class="al-note muted">MATCHED-KEY HINDSIGHT — settled population `
      + `of this provider · competition · period · progress key: `
      + `${num(ctx.key_hindsight_under_pct, 2)}% UNDER observations · `
      + `${num(ctx.key_hindsight_equal_game_under_pct, 2)}% equal-game · `
      + `${ctx.key_hindsight_obs != null
          ? Number(ctx.key_hindsight_obs).toLocaleString("en-US") : "–"} obs</div>`
    : "";
  const cy = cyber ? `<div class="al-cyber">${cyberNoteHTML(false)}</div>` : "";
  const note = '<div class="al-note muted">Historical outcome = final total below this live line in the archive. Observed association only — no forward claim. Benchmark identity is this game\'s own provider · competition · period · progress state — never a league-wide average.</div>';
  return `<div class="hist-panel hist-alert${lvl ? " al-" + lvl : " al-ctx"}">`
    + `<div class="al-head">${head}${marketChipHTML(st.mstatus)}</div>`
    + (rows.length ? `<div class="al-rows">${rows.join("")}</div>` : "")
    + rp + hc + legacyHist + kh + cy + note
    + `</div>`;
}

// idempotent render into the single modal container; one-shot pulse on
// level entry/escalation only (never on steady-state refreshes)
function refreshHistAlert(g) {
  const box = document.getElementById("histAlertBox");
  if (!box || !g) return;
  const html = histPanelHTML(g);
  const zm = state.modalZMeta || {};
  const p = g.projector || {};
  const ctxLvl = paceStateLevel(g.historical_context);
  const legacyLvl = histAlertLevel({ hasLine: liveLineState(g).line != null,
    periodQ: periodQOf(g), progressPct: p.progress_pct,
    paceGap: p.pace_gap, z: zm.z });
  const lvl = alertEligible(g) ? (ctxLvl || legacyLvl) : null;
  const priorLevel = state.modalAlertLevel;
  state.modalAlertLevel = lvl;
  if (box.innerHTML === html) return;                 // stable during refresh
  box.innerHTML = html;
  const panel = box.firstElementChild;
  const rose = alertEscalation(priorLevel, lvl);
  if (panel && rose) {
    panel.classList.remove("al-in");
    void panel.offsetWidth;                            // restart the one-shot pulse
    panel.classList.add("al-in");
  }
  if (rose && !underAlertRefireCooling(g)) {
    alertAudio(rose);                     // same transition → same cue,
  }                                       // silenced while cooling off
}

// explicit no-context panel — shown when the live state is eligible but
// no mature own-league/state population exists (never a fallback, never
// a hidden game).  Pure presentation of the authoritative payload.
function noContextPanelHTML(g) {
  if (!g || !isActuallyLive(g) || g.quality_status === "INVALID") return "";
  const ctx = g.historical_context;
  if (!ctx || ctx.status !== "no_mature_historical_context") return "";
  if (ctx.reason === "below_analytical_eligibility") return ""; // <2.5 min: quiet, excluded
  const reason = {
    no_clean_observation: "no clean observation yet",
    competition_unresolved: "competition identity unresolved",
    insufficient_mature_population: `benchmark N=${ctx.benchmark_n} < 30 at ${ctx.benchmark_key || "own key"}`,
  }[ctx.reason] || ctx.reason || "no matching mature population";
  return `<div class="hist-panel hist-alert al-ctx">`
    + `<div class="al-head"><span class="al-title al-title-ctx">NO MATURE HISTORICAL CONTEXT</span></div>`
    + `<div class="al-note muted">No mature historical population (N &lt; 30) at this game's own ` 
    + `provider · competition · period · progress state. ${esc(reason)}. `
    + `No fallback average is ever substituted.</div>`
    + `</div>`;
}

function renderModal(g) {
  const mkt = g.market || {}, p = g.projector || {};
  const invalid = g.quality_status === "INVALID";
  if (state.modalGapText === undefined) state.modalGapText = null;
  const full = fullMin(g);
  const isLive = isActuallyLive(g);
  const chartsOpen = !prefGet(PREF.CHARTS, false);
  const detailsOpen = !prefGet(PREF.GAME_DETAILS, true);
  // Observed market line + freshness (clean metrics row preferred,
  // API market block as fallback).  A line is current only when the game
  // is live AND fresh; otherwise it is labeled "Last observed".
  const line = p.live_total_line != null ? p.live_total_line : mkt.total_line;
  const age = p.market_age_seconds != null ? p.market_age_seconds : mkt.total_line_age_s;
  const mstatus = p.market_status || mktStatusWord(age, line != null);
  const liveLine = isLive && mstatus === "LIVE" ? line : null;
  const lastObs = liveLine == null && line != null ? line : null;
  const statusWord = g.status === "ended" ? "ENDED" : "STALE";
  // LIVE score-vs-line gap: current combined score − observed live line.
  // Pure arithmetic on two OBSERVED values; the API's market.score_line_gap
  // is the same simple difference (used as fallback).
  const liveScore = (g.home_score != null && g.away_score != null)
    ? g.home_score + g.away_score : null;
  const gapVal = (liveLine != null && liveScore != null)
    ? Number((liveScore - liveLine).toFixed(1)) : (liveScore != null ? mkt.score_line_gap : null);
  const gapTxt = (gapVal != null && (liveLine != null || mkt.score_line_gap != null))
    ? `${gapVal > 0 ? "+" : ""}${num(gapVal, 1)}` : "–";
  const freshTxt = mstatus == null ? "" : `${mstatus} ${mstatus === "MISSING" ? "—" : fmtAgeExact(age)}`;
  const signed = (v) => v == null ? "–" : (v > 0 ? "+" : "") + num(v, 2);
  // Z panel content — authoritative /pace-z payload, refreshed by
  // renderModalCharts each poll; placeholders until the first fetch lands.
  const zm = state.modalZMeta || {};
  const zVal = zm.z;
  const stateBits = [];
  if (p.elapsed_game_minutes != null) stateBits.push(`${num(p.elapsed_game_minutes, 1)}/${full.toFixed(0)} min elapsed`);
  if (p.remaining_game_minutes != null) stateBits.push(`${num(p.remaining_game_minutes, 1)} min remaining`);
  if (p.progress_pct != null) stateBits.push(`${num(p.progress_pct, 1)}% progress`);

  $("mCat").textContent = g.classification || "–";
  $("mCat").className = `cat-badge ${esc(g.classification)}`;
  $("mTitle").textContent = `${g.home_team || "–"} vs ${g.away_team || "–"}`;

  // Preserve chart canvases across re-renders: re-attaching the SAME canvas
  // node keeps the Chart.js instances alive so the 5-second refresh updates
  // the series in place instead of rebuilding.
  const prevCanvas = !invalid ? document.getElementById("mcTotal") : null;
  const prevZCanvas = !invalid ? document.getElementById("mcZ") : null;
  $("modalBody").innerHTML = `
    ${g.data_quality === "LEGACY" ? `<div class="legacy-banner">LEGACY / PRE-CLEAN GAME — started before the clean-data epoch (${esc(String(g.data_epoch || "").slice(0, 19))}Z). Current state below uses post-epoch observations only.</div>` : ""}
    <div class="m-hero">
      <div class="m-score">
        <div><div class="team-name">${esc(g.home_team)}</div>
          <div class="team-score home">${g.home_score ?? "–"}</div></div>
        <div style="font-size:20px;color:var(--dim)">vs</div>
        <div><div class="team-name">${esc(g.away_team)}</div>
          <div class="team-score away">${g.away_score ?? "–"}</div></div>
      </div>
      <div style="text-align:right">
        <div class="period" style="font-family:var(--mono)">${esc(g.period_label || "")} ${esc(g.clock || "")}</div>
        <div class="muted" style="margin-top:4px">${g.snapshot_count || 0} snapshots · last ${fmtAge(g.age_s)}</div>
        ${stateBits.length ? `<div class="muted" style="margin-top:2px">${stateBits.join(" · ")}</div>` : ""}
      </div>
    </div>
    ${invalid ? gatedNoteHTML(g) : ""}
    <div class="m-panels">
      ${modalPanel("Game State", `
        <div class="m-row"><span class="k">Provider</span><span class="v">${esc(g.provider || "–")}</span></div>
        <div class="m-row"><span class="k">Competition</span><span class="v">${esc(g.competition_slug || "–")}</span></div>
        <div class="m-row"><span class="k">Score</span><span class="v">${g.home_score ?? "–"} – ${g.away_score ?? "–"}</span></div>
        <div class="m-row"><span class="k">Period</span><span class="v">${esc(g.period_label || (g.quarter ? "Q" + g.quarter : "–"))}</span></div>
        <div class="m-row"><span class="k">Clock</span><span class="v">${esc(g.clock || "–")}</span></div>
        <div class="m-row"><span class="k">Elapsed</span><span class="v">${p.elapsed_game_minutes != null ? num(p.elapsed_game_minutes, 1) + " min" : "–"}</span></div>
        <div class="m-row"><span class="k">Remaining</span><span class="v">${p.remaining_game_minutes != null ? num(p.remaining_game_minutes, 1) + " min" : "–"}</span></div>
        <div class="m-row"><span class="k">Progress</span><span class="v">${p.progress_pct != null ? num(p.progress_pct, 1) + "%" : "–"}</span></div>
      `)}
      ${modalPanel("Market State", `
        <div class="m-row"><span class="k">${liveLine != null ? "Live total" : (lastObs != null ? "Last observed" : "Live total")}</span><span class="v">${num(line, 1)}${lastObs != null ? ` <span class="muted" style="font-size:10px">@ ${((mkt.total_line_at || p.market_captured_at) || "").slice(11, 19)}Z · ${statusWord}</span>` : ""}</span></div>
        <div class="m-row"><span class="k">Score − line</span><span class="v ${gapVal > 0 ? "pos" : gapVal < 0 ? "neg" : ""}">SCORE ${liveScore != null ? liveScore : "–"} − LINE ${line != null ? num(line, 1) : "–"} = ${gapTxt}</span></div>
        <div class="m-row"><span class="k">Line freshness</span><span class="v">${freshTxt ? `<span class="st ${mstatus === "LIVE" ? "st-live" : mstatus === "STALE" ? "st-stale" : "st-missing"}">${esc(freshTxt)}</span>` : "–"}</span></div>
        <div class="m-row"><span class="k">Line age</span><span class="v">${age != null ? fmtAgeExact(age) : "–"}</span></div>
        <div class="m-row"><span class="k">Market source</span><span class="v">${esc(mkt.market_source || "–")}</span></div>
      `)}
      ${modalPanel("Pace State", `
        <div class="m-row"><span class="k">Actual Pts/Min</span><span class="v">${num(p.actual_pts_per_min, 2)}</span></div>
        <div class="m-row"><span class="k">Required Pts/Min (vs live line)</span><span class="v">${num(p.required_pts_per_min, 2)}</span></div>
        <div class="m-row"><span class="k">Pace gap (required − actual)</span><span class="v ${(p.pace_gap ?? 0) > 0 ? "pos" : (p.pace_gap ?? 0) < 0 ? "neg" : ""}">${signed(p.pace_gap)}</span></div>
        <div class="muted" style="font-size:10px;margin-top:6px">Observed scoring rate vs the rate the live line implies — descriptive state only.</div>
      `)}
    </div>
    <div class="m-panel zpanel">
      <div class="zpanel-head">
        <h4>PACE Z-SCORE DEVIATION</h4>
        <div class="z-big" id="zPanelReadout">${esc(state.modalZText || "z = n/a")}</div>
      </div>
      <div class="z-grid">
        <div class="z-cell"><span class="z-k">CURRENT ACTUAL PACE</span><span class="z-v" id="zStatPace">${num(zm.actual_pace != null ? zm.actual_pace : p.actual_pts_per_min, 3)}</span><span class="z-u">pts/min</span></div>
        <div class="z-cell"><span class="z-k">Z-SCORE HISTORICAL N</span><span class="z-v" id="zStatN">${zm.n != null ? zm.n : "–"}</span><span class="z-u">prior observations</span></div>
        <div class="z-cell"><span class="z-k">HISTORICAL MEAN PACE</span><span class="z-v" id="zStatMu">${num(zm.mean_pace, 3)}</span><span class="z-u">μ pts/min</span></div>
        <div class="z-cell"><span class="z-k">HISTORICAL STD DEV</span><span class="z-v" id="zStatSigma">${num(zm.std_pace, 3)}</span><span class="z-u">σ</span></div>
      </div>
      <div class="z-key muted" id="zStatKey">${zm.benchmark_key ? esc(zm.benchmark_key) : "benchmark: provider|competition|period|progress — prior observations only"}${zm.status ? ` · ${esc(zm.status)}` : ""}</div>
      <div class="z-note muted">z = (actual pace − historical mean) ÷ historical σ — how the current scoring pace compares with the prior actual-pace distribution at the same provider · competition · period · progress state. Descriptive only; the observation never defines its own benchmark. <b>Z-SCORE HISTORICAL N is the Z-score benchmark population — a SEPARATE calculation from the RELATIVE PACE — HISTORICAL STATE N</b>, which uses its own cutoff observation and may legitimately differ.</div>
    </div>
    <div id="histAlertBox" class="hist-alert-box"></div>
    <div id="histNoCtxBox" class="hist-alert-box">${noContextPanelHTML(g)}</div>
    ${invalid ? "" : `<details class="m-chart-toggle" ${chartsOpen ? "open" : ""}>
      <summary data-label="CHARTS">CHARTS ${chartsOpen ? "▾" : "▸"}</summary>
      <div class="m-charts">
        <div class="m-chart m-chart-full"><div class="m-chart-head"><h4>SCORE vs LIVE LINE — MARKET MOVEMENT</h4><div class="z-readout" id="gapReadout">${esc(state.modalGapText || "SCORE − LINE = –")}</div></div><div class="chart-box"><canvas id="mcTotal"></canvas></div></div>
        <div class="m-chart m-chart-z"><div class="m-chart-head"><h4>PACE Z-SCORE</h4><div class="z-readout" id="zPanelChartReadout">${esc(state.modalZText || "z = n/a")}</div></div><div class="chart-box chart-box-z"><canvas id="mcZ"></canvas></div></div>
      </div>
    </details>`}
    <details class="m-details" ${detailsOpen ? "open" : ""}>
      <summary data-label="DETAILS">DETAILS ${detailsOpen ? "▾" : "▸"}</summary>
      <div class="m-panel m-wide">
        <h4>Game Info / Data Quality</h4>
        <div class="m-rows">
          <div class="m-row"><span class="k">Classification</span><span class="v">${esc(g.classification)}</span></div>
          <div class="m-row"><span class="k">Competition</span><span class="v">${esc(g.competition_slug || g.competition || "–")}</span></div>
          <div class="m-row"><span class="k">Event ID</span><span class="v">${esc(g.game_id)}</span></div>
          <div class="m-row"><span class="k">Region</span><span class="v">${esc(g.region)}</span></div>
          <div class="m-row"><span class="k">Status</span><span class="v">${esc(g.status)}</span></div>
          <div class="m-row"><span class="k">Quality</span><span class="v">${esc(g.quality_status || "OK")}${g.quality_reason ? ` · ${esc(g.quality_reason)}` : ""}</span></div>
          <div class="m-row"><span class="k">W1 / W2 odds</span><span class="v">${num(mkt.w1_odds, 2)} / ${num(mkt.w2_odds, 2)}</span></div>
          <div class="m-row"><span class="k">Team totals</span><span class="v">${num(mkt.home_total_line, 1)} / ${num(mkt.away_total_line, 1)}</span></div>
          <div class="m-row"><span class="k">Source</span><span class="v">${esc(g.source)}</span></div>
          ${g.data_epoch ? `<div class="m-row"><span class="k">Clean epoch</span><span class="v">${esc(String(g.data_epoch).slice(0, 19))}Z</span></div>` : ""}
        </div>
      </div>
    </details>
    ${g.raw ? `<details class="tech-raw"><summary>Technical / Raw Data</summary><pre>${esc(typeof g.raw === "string" ? g.raw : JSON.stringify(g.raw, null, 2))}</pre></details>` : ""}`;

  if (prevCanvas) {
    const box = $("modalBody").querySelector(".chart-box");
    if (box) {
      const fresh = box.querySelector("canvas");
      if (fresh) fresh.replaceWith(prevCanvas);
    }
  }
  if (prevZCanvas) {
    const zBox = $("modalBody").querySelector(".chart-box-z");
    if (zBox) {
      const freshZ = zBox.querySelector("canvas");
      if (freshZ) freshZ.replaceWith(prevZCanvas);
    }
  }
  bindCollapsible($("modalBody").querySelector(".m-chart-toggle"), PREF.CHARTS);
  bindCollapsible($("modalBody").querySelector(".m-details"), PREF.GAME_DETAILS);
  // Historical-condition panel: immediate render from cached state, then
  // again once the authoritative /pace-z payload lands (charts fetch it).
  refreshHistAlert(g);
  // Fire-and-forget is fine, but failures must surface — a silent no-chart
  // state is exactly the bug class this view must never ship again.
  renderModalCharts(invalid ? null : g)
    .then(() => {
      if (state.modalGameId === g.game_id) refreshHistAlert(g);
    })
    .catch((err) =>
      console.error("[PZ] chart render failed:", err));
}

function baseChartOpts(yLabel) {
  return {
    responsive: true, maintainAspectRatio: false,
    animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { labels: { color: ChartColor.tick, font: { size: 10, family: "monospace" } } },
      tooltip: { backgroundColor: "#0d1420", borderColor: "#26374d", borderWidth: 1,
        titleColor: "#eaf2ff", bodyColor: "#d7e1f0" },
    },
    scales: {
      x: { ticks: { color: ChartColor.tick, maxTicksLimit: 8, font: { size: 9, family: "monospace" } },
        grid: { color: ChartColor.grid } },
      y: { ticks: { color: ChartColor.tick, font: { size: 9, family: "monospace" } },
        grid: { color: ChartColor.grid }, title: { display: true, text: yLabel, color: ChartColor.tick, font: { size: 9 } } },
    },
  };
}

// Draws the Z=0 reference line across the plot area — the neutral marker
// that makes signed Z movement (toward/away from zero) readable.  An
// inline plugin (not grid ticks) so the zero line is always drawn,
// regardless of tick generation.
const zZeroLine = {
  id: "zZeroLine",
  afterDatasetsDraw(chart) {
    const s = chart.scales.y; // Z panel uses its own default y scale
    if (!s) return;
    const y = s.getPixelForValue(0);
    if (!Number.isFinite(y)) return;
    const { left, right } = chart.chartArea;
    const ctx = chart.ctx;
    ctx.save();
    ctx.strokeStyle = "rgba(167,139,250,.5)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
    ctx.stroke();
    ctx.restore();
  },
};

async function renderModalCharts(g) {
  // INVALID games render no charts — gated (null) by renderModal.
  if (!g) {
    for (const k in state.modalCharts) {
      if (state.modalCharts[k]) state.modalCharts[k].destroy();
    }
    state.modalCharts = {};
    return;
  }
  if (!hasChart()) {
    document.querySelectorAll(".m-chart canvas").forEach((c) => {
      c.replaceWith(Object.assign(document.createElement("div"),
        { textContent: "Chart.js unavailable — CDN blocked" }));
    });
    return;
  }
  // ONE primary chart: SCORE vs LIVE LINE — MARKET MOVEMENT.
  // Two series only — the actual cumulative score and the observed live
  // O/U line history.  No frontend Z computation, no interpolation, no
  // fabricated lines: gaps stay gaps (spanGaps:false), stale/missing
  // lines never substitute for live ones.
  const h = g.history || [];
  // Score-vs-line readout computed IMMEDIATELY from the detail payload's
  // history — BEFORE the async series fetches — so the header shows the
  // gap the moment the modal opens.  Current combined score minus the
  // freshest observed line: pure arithmetic, no derived value enters it.
  const scoreSeries = h.map((s) => s.combined).filter((v) => v != null);
  const curScore = scoreSeries.length ? scoreSeries[scoreSeries.length - 1] : null;
  const lineSeriesVals = h.map((s) => s.total_line).filter((v) => v != null);
  const curLine = lineSeriesVals.length
    ? lineSeriesVals[lineSeriesVals.length - 1] : null;
  const gapVal = (curScore != null && curLine != null)
    ? Number((curScore - curLine).toFixed(1)) : null;
  state.modalGapText = (curScore != null && curLine != null)
    ? `SCORE ${curScore} − LINE ${num(curLine, 1)} = ${gapVal > 0 ? "+" : ""}${num(gapVal, 1)}`
    : "SCORE − LINE = –";
  const gapEl = document.getElementById("gapReadout");
  if (gapEl) gapEl.textContent = state.modalGapText;
  let pz = null, lines = null, hctx = null;
  // All three series are fetched in parallel — the PACE Z store, the
  // observed market-line history, and the league/state historical context
  // are independent authoritative sources.
  const [pzRes, linesRes, ctxRes] = await Promise.allSettled([
    fetch(API_GAME_PACE_Z(g.game_id)).then((r) => (r.ok ? r.json() : null)),
    fetch(API_GAME_LINES(g.game_id)).then((r) => (r.ok ? r.json() : null)),
    fetch(API_GAME_HIST_CTX(g.game_id)).then((r) => (r.ok ? r.json() : null)),
  ]);
  if (pzRes.status === "fulfilled") pz = pzRes.value;
  if (linesRes.status === "fulfilled") lines = linesRes.value;
  if (ctxRes.status === "fulfilled") hctx = ctxRes.value;
  if (hctx) {
    g.historical_context = hctx;              // authoritative payload, verbatim
    const nc = document.getElementById("histNoCtxBox");
    if (nc) {
      const nch = noContextPanelHTML(g);
      if (nc.innerHTML !== nch) nc.innerHTML = nch;   // idempotent
    }
  }
  // a failed fetch is not fatal — the chart renders from history alone
  if (state.modalGameId !== g.game_id) return; // modal switched games mid-fetch
  const series = (pz && pz.series) || [];
  const lineObs = (lines && lines.observations) || [];
  // epoch-ms x placement; unparseable timestamps are dropped (never guessed)
  const tMs = (iso) => { const ms = Date.parse(iso); return Number.isFinite(ms) ? ms : null; };
  // Live-line series: every valid observed line at its exact observation
  // timestamp — movement is drawn only from real observations, never
  // interpolated.  A genuine observation gap becomes an explicit null-y
  // break placed at the PREVIOUS observation's own timestamp.
  const lineData = [];
  let prevT = null;
  for (const o of lineObs) {
    const x = tMs(o.captured_at);
    if (x == null || o.line_value == null) continue;
    if (!o.adjacent) lineData.push({ x: prevT != null ? prevT : x, y: null });
    lineData.push({ x, y: o.line_value });
    prevT = x;
  }
  // PACE Z-SCORE panel series — the authoritative STORED pace z from the
  // benchmark layer (GET /pace-z): actual pace vs the strictly-prior
  // historical population at (provider, competition, period, progress).
  // The frontend never computes z.  EVERY kept point is preceded by an
  // explicit null break when a previous point exists: non-adjacent stored
  // observations render as visible gaps — nothing is carried forward,
  // interpolated, or substituted.
  const zData = [];
  {
    let zPrevT = null;
    for (const s of series) {
      const x = tMs(s.captured_at);
      if (x == null || s.z == null) continue;
      if (zPrevT != null && x !== zPrevT) zData.push({ x: zPrevT, y: null });
      zData.push({ x, y: s.z });
      zPrevT = x;
    }
  }
  const lastZ = series.map((s) => s.z).filter((z) => z != null).pop();
  const zTxt = (lastZ != null
    ? `z = ${lastZ > 0 ? "+" : ""}${num(lastZ, 2)}`
    : "z = n/a");
  // benchmark provenance — read straight from the authoritative payload
  // (sample size, historical mean/σ, provider/competition partition)
  const zMeta = (pz && pz.n != null)
    ? `Z-SCORE N=${pz.n}` +
      (pz.mean_pace != null ? ` · μ=${num(pz.mean_pace, 3)} pts/min` : "") +
      (pz.std_pace != null ? ` · σ=${num(pz.std_pace, 3)}` : "") +
      (pz.provider && pz.competition ? ` · ${pz.provider}/${pz.competition}` : "")
    : null;
  const zReadout = zMeta ? `${zTxt} · ${zMeta}` : zTxt;
  // cache the authoritative block for the Z panel (re-renders between polls)
  state.modalZMeta = {
    z: (pz ? pz.z : null),
    actual_pace: (pz && pz.actual_pace != null ? pz.actual_pace
                  : (pz && pz.series && pz.series.length
                     ? pz.series[pz.series.length - 1].actual_pace : null)),
    n: (pz ? pz.n : null),
    mean_pace: (pz ? pz.mean_pace : null),
    std_pace: (pz ? pz.std_pace : null),
    benchmark_key: (pz ? pz.benchmark_key : null),
    status: (pz ? pz.benchmark_status : null),
  };
  const zEl = document.getElementById("zPanelReadout");
  if (zEl) zEl.textContent = zReadout;
  const zcEl = document.getElementById("zPanelChartReadout");
  if (zcEl) zcEl.textContent = zReadout;
  state.modalZText = zReadout;
  // live-update the Z panel stat cells without waiting for the next poll
  const setCell = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };
  const mz = state.modalZMeta;
  setCell("zStatPace", mz.actual_pace != null ? num(mz.actual_pace, 3) : "–");
  setCell("zStatN", mz.n != null ? String(mz.n) : "–");
  setCell("zStatMu", mz.mean_pace != null ? num(mz.mean_pace, 3) : "–");
  setCell("zStatSigma", mz.std_pace != null ? num(mz.std_pace, 3) : "–");
  setCell("zStatKey", mz.benchmark_key
    ? `${mz.benchmark_key} · ${mz.status || "prior observations only"}`
    : "benchmark: provider|competition|period|progress — prior observations only");
  const opts = baseChartOpts("Points / line");
  // Wall-clock x axis WITHOUT the Chart.js time scale: no date adapter is
  // loaded (CDN core only), so a type:"time" scale would throw.  A linear
  // epoch-ms axis with clock-formatted ticks shows the same timestamps.
  opts.interaction = { mode: "nearest", intersect: false };
  opts.scales.x = {
    type: "linear",
    ticks: { color: ChartColor.tick, maxTicksLimit: 8, font: { size: 9, family: "monospace" },
      callback: (v) => fmtTime(new Date(v).toISOString()) },
    grid: { color: ChartColor.grid },
  };
  const mk = (id) => document.getElementById(id);
  const scoreData = h.map((s) => { const x = tMs(s.t); return x == null ? null : { x, y: s.combined }; });
  // Z-SCORE panel options — its OWN compact chart (never a hidden dataset
  // on the score/line chart): symmetric Y around the zero reference,
  // sign-explicit ticks, bounds from the stored z values (presentation
  // range only; no z math here), same game-time axis as the primary chart.
  const zAbs = zData.map((p) => Math.abs(p.y)).filter(Number.isFinite);
  const zBound = Math.max(1, (zAbs.length ? Math.max(...zAbs) : 1) * 1.1);
  const zOpts = {
    responsive: true, maintainAspectRatio: false,
    animation: false,
    interaction: { mode: "nearest", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: { backgroundColor: "#0d1420", borderColor: "#26374d", borderWidth: 1,
        titleColor: "#eaf2ff", bodyColor: "#d7e1f0" },
    },
    scales: {
      x: { type: "linear",
        ticks: { color: ChartColor.tick, maxTicksLimit: 8, font: { size: 9, family: "monospace" },
          callback: (v) => fmtTime(new Date(v).toISOString()) },
        grid: { color: ChartColor.grid } },
      y: { min: -zBound, max: zBound,
        title: { display: true, text: "PACE Z", color: Z_COLOR, font: { size: 9 } },
        ticks: { color: Z_COLOR, font: { size: 9, family: "monospace" }, maxTicksLimit: 5,
          callback: (v) => (v > 0 ? "+" : "") + Number(v).toFixed(1) },
        grid: { color: ChartColor.grid },
        border: { display: false } },
    },
  };
  // Fast path — renderModal re-attaches the same canvas node, so a live
  // chart for this game is updated in place: the plotted series refresh
  // and the chart never blinks out during the fetch window.
  const prev = state.modalCharts.total;
  if (prev && prev.$gameId === g.game_id && prev.canvas && prev.canvas.isConnected) {
    prev.data.datasets[0].data = scoreData;
    prev.data.datasets[1].data = lineData;
    prev.update("none");
    const prevZ = state.modalCharts.z;
    if (prevZ && prevZ.$gameId === g.game_id && prevZ.canvas && prevZ.canvas.isConnected) {
      prevZ.data.datasets[0].data = zData;
      prevZ.options.scales.y.min = -zBound;
      prevZ.options.scales.y.max = zBound;
      prevZ.update("none");
    } else {
      // Z canvas lost (first render or node replaced) — rebuild it from
      // the already-fetched series; never leave the panel dark.
      if (prevZ) { try { prevZ.destroy(); } catch (_) {} }
      const zCanvasNow = mk("mcZ");
      if (zCanvasNow) {
        const staleZ = Chart.getChart(zCanvasNow);
        if (staleZ) staleZ.destroy();
        state.modalCharts.z = new Chart(zCanvasNow, {
          type: "line",
          plugins: [zZeroLine],
          data: { datasets: [
            { label: "PACE Z (stored benchmark)", data: zData,
              borderColor: Z_COLOR, borderWidth: 2, pointRadius: 2,
              pointHoverRadius: 4, tension: .15, spanGaps: false },
          ]},
          options: zOpts,
        });
        state.modalCharts.z.$gameId = g.game_id;
      }
    }
    return;
  }
  for (const k in state.modalCharts) {
    if (state.modalCharts[k]) state.modalCharts[k].destroy();
  }
  state.modalCharts = {};
  const canvas = mk("mcTotal");
  const stale = Chart.getChart(canvas); // never build over a live instance
  if (stale) stale.destroy();
  state.modalCharts.total = new Chart(canvas, {
    type: "line",
    data: { datasets: [
      // A · actual cumulative score (observed)
      { label: "Actual score (combined)", data: scoreData,
        borderColor: "#eaf2ff", backgroundColor: "rgba(234,242,255,.06)",
        fill: false, pointRadius: 0, tension: .25, spanGaps: false },
      // B · every valid observed live line, exact timestamps, movement as-is
      { label: "Live O/U line", data: lineData, borderColor: ChartColor.market,
        pointRadius: 1.5, pointHoverRadius: 3, tension: 0, spanGaps: false },
    ]},
    options: opts,
  });
  state.modalCharts.total.$gameId = g.game_id;
  // Z-SCORE panel — its own visible chart immediately below the primary
  // one: authoritative stored z observations on the same game-time axis,
  // zero reference drawn by the zZeroLine plugin, missing values as gaps.
  const zCanvas = mk("mcZ");
  const staleZ = Chart.getChart(zCanvas); // never build over a live instance
  if (staleZ) staleZ.destroy();
  state.modalCharts.z = new Chart(zCanvas, {
    type: "line",
    plugins: [zZeroLine],
    data: { datasets: [
      { label: "PACE Z (stored benchmark)", data: zData,
        borderColor: Z_COLOR, borderWidth: 2, pointRadius: 2,
        pointHoverRadius: 4, tension: .15, spanGaps: false },
    ]},
    options: zOpts,
  });
  state.modalCharts.z.$gameId = g.game_id;
}

async function loadModalDetail(gameId) {
  try {
    const resp = await fetch(API_GAME(gameId));
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const d = await resp.json();
    if (state.modalGameId !== gameId || $("modalBackdrop").hidden) return;
    state.modalDetailOk = true;
    renderModal(d);
  } catch (err) {
    if (state.modalGameId === gameId) state.modalDetailOk = false;
    // keep the cached live render — never show an empty overlay
    const box = $("modalBody").querySelector(".tech-raw");
    if (!box) $("modalBody").insertAdjacentHTML("beforeend",
      `<details class="tech-raw"><summary>Technical / Raw Data</summary><pre>${esc("Detail fetch failed: " + err.message)}</pre></details>`);
  }
}

/* ── Polling ─────────────────────────────────────────────── */

let livePollInFlight = false;

async function refresh() {
  // SINGLE-FLIGHT ON THE CLIENT (directive 2026-10-01): a new /live poll
  // must never start while the previous one is still in flight.  The
  // server coalesces concurrent builds, but overlapping client polls still
  // queue needlessly and can hide a slow build behind a backlog.
  if (livePollInFlight) return;
  livePollInFlight = true;
  const ctrl = new AbortController();
  const to = setTimeout(() => ctrl.abort(), LIVE_TIMEOUT_MS);
  try {
    const resp = await fetch(API_LIVE, { signal: ctrl.signal, cache: "no-store" });
    // 401 is handled by the auth guard (SESSION EXPIRED → login): an
    // authentication fact, not a data fault, so it is not reported here.
    if (resp.status === 401) return;
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const payload = await resp.json();
    state.lastPayload = payload;
    state.games = payload.games || [];
    renderStatus(payload);
    renderSummary(payload);
    renderCards(payload);
    renderExecutionTrace();
    // active-vs-history alert reconciliation runs on the SAME payload, once
    // per poll — it never rebuilds one store from the other.
    renderUnderAlerts(state.games);
    // ...then settle any RESULTED row whose game has left the live window:
    // those records are not in this payload, so the poll alone can never
    // verdict them.  Best-effort and repaints only when a verdict lands.
    hydrateResultedOutcomes(new Set(state.games.map((g) => g.game_id)))
      .then((changed) => { if (changed) paintResultedPanel(); });
    // The open modal's game is absent from the live payload — but that
    // list is not the authority on existence: the detail endpoint serves
    // ended/stale games too.  Keep the modal and its chart alive by
    // refreshing from the detail source; close cleanly only once the
    // detail fetch itself has failed (game truly gone).
    if (state.modalGameId && !state.games.some((g) => g.game_id === state.modalGameId)) {
      if (state.modalDetailOk === false) closeModal();
      else if (!$("modalBackdrop").hidden) loadModalDetail(state.modalGameId);
    } else if (state.modalGameId && !$("modalBackdrop").hidden) {
      loadModalDetail(state.modalGameId);
    }
  } catch (err) {
    // A failed /live poll is an API/DATA-AVAILABILITY fact.  It is NOT
    // evidence about the collector: the dedicated /status channel is the
    // single authority for collector health, so nothing here may touch the
    // collector pill (2026-10-01 incident: an API failure was rendered as
    // "COLLECTOR OFFLINE" while collection was healthy).
    const livePill = $("livePill");
    livePill.className = "pill live-pill bad";
    $("liveLabel").textContent = "OFFLINE";
    const up = $("lastUpdatePill");
    if (up) up.textContent = `live: api error (${err.message})`;
  } finally {
    clearTimeout(to);
    livePollInFlight = false;
  }
}

/* ── Collector liveness poller (dedicated /api/v4/status channel) ──

   HISTORY (2026-09-26): liveness was painted as a side-effect of the
   /api/v4/live poll, so a server-side /status stall read as
   "collector: OFFLINE" while collection was healthy — and vice versa,
   /live answers from cache so a genuinely dead collector could still
   look alive for minutes.  This channel polls /status DIRECTLY on its
   own cadence with a hard 8s abort, and paints BOTH the header pill and
   a full-width banner.

   SEMANTICS (directive 2026-10-01) — collector health and API
   availability are DIFFERENT QUESTIONS and must never be conflated:

     GREEN   collector: RUNNING     verified from a live /status read:
                                    heartbeat fresh, process says "running".
     GREY    collector: IDLE        verified: heartbeat fresh, the cycle
                                    COMPLETED, and the board is empty
                                    upstream — nothing to collect.  Not an
                                    alarm; the banner stays down.
     ORANGE  collector: STALLED     verified: heartbeat fresh, but the
                                    process state is "stalled" — a cycle did
                                    NOT complete (capture/wedge fault).
     RED     collector: OFFLINE     verified: heartbeat age exceeds
                                    COLLECTOR_STALE_AFTER_S.  ONLY a
                                    heartbeat read can ever produce this.
     AMBER   collector: UNVERIFIED  the /status request failed or timed
                                    out — the collector's state cannot be
                                    ASKED FOR, which is not evidence that
                                    it is down.  The last VERIFIED tick age
                                    is shown for context.
     AUTH    SESSION EXPIRED        HTTP 401 is an authentication fact.
                                    Never rendered as COLLECTOR OFFLINE;
                                    polling halts and the user is sent to
                                    the login page (see onSessionExpired).

   2026-10-01 incident: every /status request timed out behind a
   saturated worker pool AND every 401 from an expired session were both
   rendered as "COLLECTOR OFFLINE" while the collector was ticking
   normally.  A timeout is now AMBER; a 401 is SESSION EXPIRED. */

const API_STATUS = "/api/v4/status";
const STATUS_POLL_MS = 10000;
// Explicit heartbeat-age threshold: beyond this a VERIFIED heartbeat is
// genuinely stale and the collector is reported OFFLINE.
const COLLECTOR_STALE_AFTER_S = 90;
let statusTimer = null;
let liveTimer = null;
let bettingTimer = null;
let traceTimer = null;
// Last VERIFIED collector block and when we read it — the reference used
// to report heartbeat age while the API itself is unreachable.
let lastCollectorState = null;
let lastCollectorStateAt = 0;

function ensureCollectorBanner() {
  let b = document.getElementById("collectorBanner");
  if (b) return b;
  b = document.createElement("div");
  b.id = "collectorBanner";
  b.hidden = true;
  b.style.cssText =
    "position:sticky;top:0;z-index:999;background:var(--red);color:#fff;" +
    "padding:8px 16px;font-weight:700;letter-spacing:.5px;text-align:center;" +
    "text-transform:uppercase";
  document.body.prepend(b);
  return b;
}

// level: "red" (collector OFFLINE) | "amber" (unverified / stalled / auth)
// | null (healthy — hide).
function setCollectorBanner(level, text) {
  const banner = ensureCollectorBanner();
  if (!level) { banner.hidden = true; return; }
  banner.style.background = level === "red" ? "var(--red)" : "var(--orange)";
  banner.textContent = text;
  banner.hidden = false;
}

/* paintCollectorStatus(statusPayload, verified)

   `verified` is true ONLY when the /status request actually completed and
   returned the collector block.  When it is false the collector is NEVER
   reported offline: the state is UNVERIFIED and the last known tick age is
   surfaced instead. */
function paintCollectorStatus(st, verified) {
  const cpill = $("collectorPill");
  const now = Date.now();
  if (verified && st && st.collector) {
    lastCollectorState = st.collector;
    lastCollectorStateAt = now;
  }
  const col = verified && st ? st.collector : null;

  if (col) {
    const lastTick = col.last_tick_at ? new Date(col.last_tick_at).getTime() : 0;
    const tickAge = lastTick ? (now - lastTick) / 1000 : Infinity;
    if (tickAge > COLLECTOR_STALE_AFTER_S) {
      // VERIFIED staleness — the only path that may say OFFLINE.
      if (cpill) { cpill.textContent = "collector: OFFLINE"; cpill.style.color = "var(--red)"; }
      setCollectorBanner("red",
        `COLLECTOR OFFLINE — data collection is DOWN · last tick ${fmtAgeExact(tickAge)} ago`);
      return;
    }
    if (col.status === "running") {
      if (cpill) { cpill.textContent = "collector: RUNNING"; cpill.style.color = "var(--green)"; }
      setCollectorBanner(null);
      return;
    }
    if (col.status === "idle") {
      // The cycle COMPLETED and the board is empty upstream: there are no
      // fixtures to collect (e.g. the virtual feed is between rounds).  That
      // is not a fault, so it must not raise the STALLED alarm — the pill
      // carries the state and the banner stays down.
      if (cpill) { cpill.textContent = "collector: IDLE"; cpill.style.color = "var(--muted, #8a94a6)"; }
      setCollectorBanner(null);
      return;
    }
    if (cpill) { cpill.textContent = "collector: STALLED"; cpill.style.color = "var(--orange)"; }
    setCollectorBanner("amber",
      `COLLECTOR STALLED — heartbeat fresh but state is "${col.status}" · last tick ${fmtAgeExact(tickAge)} ago`);
    return;
  }

  // UNVERIFIED — the API could not be asked.  Never OFFLINE.
  if (cpill) { cpill.textContent = "collector: UNVERIFIED"; cpill.style.color = "var(--orange)"; }
  if (lastCollectorState && lastCollectorState.last_tick_at) {
    const ageS = (now - new Date(lastCollectorState.last_tick_at).getTime()) / 1000;
    setCollectorBanner("amber",
      `API/DATA UNAVAILABLE — collector state cannot be verified · last verified tick ${fmtAgeExact(ageS)} ago`);
  } else {
    setCollectorBanner("amber",
      "API/DATA UNAVAILABLE — collector state cannot be verified · no heartbeat read yet");
  }
}

// AUTH state — distinct from every collector state above.
function paintSessionExpired() {
  const cpill = $("collectorPill");
  if (cpill) { cpill.textContent = "SESSION EXPIRED"; cpill.style.color = "var(--orange)"; }
  setCollectorBanner("amber",
    "SESSION EXPIRED — signed out · redirecting to login…");
}

// Halt every poller (used on session expiry so the tab stops hammering
// protected endpoints with a dead session).
function stopAllPolling() {
  for (const t of [liveTimer, statusTimer, bettingTimer, traceTimer]) {
    if (t) clearInterval(t);
  }
  liveTimer = statusTimer = bettingTimer = traceTimer = null;
}

async function pollCollectorStatus() {
  if (sessionExpiredFired) return;
  const ctrl = new AbortController();
  const to = setTimeout(() => ctrl.abort(), 8000);
  try {
    const resp = await fetch(API_STATUS, { signal: ctrl.signal, cache: "no-store" });
    // 401 → the auth guard fires SESSION EXPIRED; never a collector state.
    if (resp.status === 401) return;
    if (!resp.ok) throw new Error(`http ${resp.status}`);
    paintCollectorStatus(await resp.json(), true);
  } catch (err) {
    // Unreachable or too slow: UNVERIFIED — NOT offline.  The collector is
    // only ever reported down from a heartbeat read that says so.
    paintCollectorStatus(null, false);
  } finally {
    clearTimeout(to);
  }
}

function startStatusPolling() {
  if (statusTimer || sessionExpiredFired) return;
  pollCollectorStatus();
  statusTimer = setInterval(pollCollectorStatus, STATUS_POLL_MS);
}

/* ── Wiring ──────────────────────────────────────────────── */

function syncLiveToggle(total, visible) {
  const btn = $("liveToggle");
  if (!btn) return;
  const on = state.hideNonLive;
  btn.textContent = on ? "SHOWING LIVE" : "SHOW ALL";
  btn.classList.toggle("active", on);
  btn.dataset.livefilter = on ? "live" : "all";
  const cnt = $("liveCount");
  if (cnt) cnt.textContent = on ? `showing ${visible} live · hidden ${total - visible}` : "";
  const sub = $("liveHeadSub");
  if (sub) sub.textContent = on
    ? "🟨 = active alert · clean post-epoch observations only · live games shown"
    : "🟨 = active alert · clean post-epoch observations only · ended/stale included (SHOW ALL)";
}

// LIVE ALERTS row → reveal the matching game card (scroll + emphasis)
bindAlertReveal();

$("filters").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".filter");
  if (!btn) return;
  if (btn.dataset.window !== undefined) {
    state.windowOnly = !state.windowOnly;
    btn.classList.toggle("active", state.windowOnly);
    btn.dataset.window = state.windowOnly ? "on" : "off";
    btn.textContent = state.windowOnly ? "IN WINDOW" : "ALL GAMES";
    renderCards(state.lastPayload || { games: state.games });
    return;
  }
  if (btn.dataset.livefilter !== undefined) {
    state.hideNonLive = !state.hideNonLive;
    renderCards(state.lastPayload || { games: state.games });
    return;
  }
  document.querySelectorAll(".filter").forEach((f) => f.classList.remove("active"));
  btn.classList.add("active");
  state.filter = btn.dataset.filter || "";
  renderCards(state.lastPayload || { games: state.games });
});

$("modalClose").addEventListener("click", closeModal);
$("modalBackdrop").addEventListener("click", (ev) => {
  if (ev.target === $("modalBackdrop")) closeModal();
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("modalBackdrop").hidden) closeModal();
});

/* AUDIO control — OFF by default.  Switching it on is the explicit user
   gesture that also unlocks the shared AudioContext.  The context is armed
   from a user gesture so a later alert can sound; it is never created or
   resumed from the polling loop. */
$("audioToggle").addEventListener("click", () => {
  const on = !audioEnabled();
  try { localStorage.setItem(PREF.ALERT_AUDIO, on ? "1" : "0"); } catch (_) {}
  audioWindow = null;                     // fresh coalescing window per switch
  if (on) {
    unlockAudio();
    TRADABLE_ON = new Set();              // re-announce the current set
    TRADABLE_LAST = {};
    AB_SEEN_IDS = null;                   // re-seed silently (no ledger replay)
    // CONFIRMATION TONE (operator report 2026-11-02: "I hear nothing").  The
    // context resume() settles a tick after the gesture, so schedule just past
    // it: one short tone proves the whole chain (gesture → resume → oscillator)
    // works.  Without it, a silent dashboard is indistinguishable from a broken
    // one until the next real alert — which can be hours away.
    setTimeout(() => { if (audioEnabled()) playAlertCue("base"); }, 250);
    // and if the browser still refuses, SAY so on the button instead of leaving
    // the operator guessing at a silent page.
    setTimeout(() => {
      if (audioEnabled() && !audioReady) {
        const b = $("audioToggle");
        if (b) {
          b.textContent = "AUDIO BLOCKED · CLICK";
          b.classList.add("locked");
          b.title = "The browser refused to start audio. Click the button again "
            + "(a user gesture is required), and check the tab is not muted.";
        }
      }
    }, 1500);
  }
  syncAudioButton();
});
syncAudioButton();

// ── RESULTED ALERTS expand/collapse toggle ──────────────────────
// Wired ONCE via the reusable accordion init at the bottom of this file
// (detailsId "resultedDetails", pref RESULTED_COLLAPSED_PREF): collapsed
// by default, persisted per session, ▼/▲ arrow synced from button AND
// native summary clicks, expanded body independently scrollable
// (styles.css).

// Arm the context from a user gesture.  A single attempt must not strand a
// context the browser chose to leave suspended, so each gesture retries
// until it is running — and only a gesture, never the poll, can do this.
const armAudio = () => { if (!audioReady) unlockAudio(); };
["pointerdown", "keydown", "touchstart"].forEach((ev) =>
  window.addEventListener(ev, armAudio, { passive: true }));

/* ── EXECUTION / AUDIT TRACE — ALERT → GAME → SIGNAL → EXECUTION → RESULT ──
   One chain per game that has an execution.  Every value is served:
   ids and the per-game decision/reconciliation state come from the
   betting API's per-game state endpoint (server-authoritative), the
   market/selection/stake/line/status/reason/timings from the status
   payload's recent records.  Nothing is inferred, nothing fabricated:
   an unserved field renders "–". */
const API_BETTING_STATE = (id) =>
  `${BETTING_API}/game/${encodeURIComponent(id)}/state`;
// hydration cache — one authoritative per-game fetch per TTL per game,
// so a busy poll cycle cannot hammer the state endpoint (P3: no needless
// request storms); a row re-rendered inside the TTL reuses the cached
// server state instead of re-fetching.
const BSTATE_TTL_MS = 30000;
const BSTATE_CACHE = new Map();   // game_id -> { at, value }
function bstateCached(gameId) {
  const hit = BSTATE_CACHE.get(String(gameId));
  return (hit && Date.now() - hit.at < BSTATE_TTL_MS) ? hit.value : null;
}
const EXEC_STATES = ["PENDING", "WOULD_BET", "SUBMITTING", "SUBMITTED",
  "ACCEPTED", "REJECTED", "BLOCKED", "FAILED", "UNKNOWN", "RECONCILING",
  "EXPIRED", "CANCELLED"];
function execStateWord(raw) {
  const s = String(raw == null ? "" : raw).trim().toUpperCase();
  return EXEC_STATES.includes(s) ? s : String(raw || "UNKNOWN").toUpperCase();
}
function traceHTML(g, exec, bstate) {
  const st = execStateWord((exec && (exec.execution_state || exec.status))
    || (bstate && bstate.state) || "UNKNOWN");
  const chain = (label, value, cls, raw) =>
    `<span class="tr-step ${cls || ""}" title="${label}">`
      + `<span class="tr-k">${label}</span><span class="tr-v">${raw ? value : esc(value)}</span></span>`;
  const timing = [];
  if (exec) {
    if (exec.requested_at_utc) timing.push(`req ${(exec.requested_at_utc || "").replace("T", " ").slice(11, 19)}`);
    if (exec.submitted_at_utc) timing.push(`sub ${(exec.submitted_at_utc || "").replace("T", " ").slice(11, 19)}`);
    if (exec.resolved_at_utc) timing.push(`res ${(exec.resolved_at_utc || "").replace("T", " ").slice(11, 19)}`);
    if (exec.elapsed_ms != null) timing.push(`${esc(exec.elapsed_ms)}ms`);
  }
  const reason = (exec && (exec.error_message || exec.error_code
    || exec.rejection_reason))
    || (bstate && bstate.blocked_reason) || "";
  return `<div class="tr-chain">
    ${chain("ALERT", exec && exec.alert_id ? exec.alert_id : "–", "tr-alert")}
    ${chain("GAME", `${gameIdLinkHTML(g.game_id, g.source_url)}${(g.home_team || g.away_team) ? ` · ${esc(g.home_team || "–")} vs ${esc(g.away_team || "–")}` : ""}`, "", true)}
    ${chain("SIGNAL", exec ? `${exec.market || "TOTAL"} ${exec.selection || "–"}` : "–")}
    ${chain("LINE", exec ? (exec.line != null || exec.price != null ? num1(exec.line != null ? exec.line : exec.price) : "–") : "–")}
    ${chain("EXECUTION", exec && exec.execution_id ? exec.execution_id : "–", "tr-exec")}
    ${chain("RESULT", st, `tr-st-${st.toLowerCase()}`)}
  </div>
  <div class="tr-meta">
    <span class="muted">ref ${esc((exec && exec.provider_ref) || "–")}</span>
    <span class="muted">stake ${exec ? money(exec.stake_amount) : "–"} · unit ${exec ? money(exec.unit_price) : "–"}</span>
    ${bstate ? `<span class="muted" title="server per-game state">server: ${esc(bstate.state || "–")}${bstate.reconciliation_state && bstate.reconciliation_state !== "NOT_REQUIRED" ? ` · reconcile ${esc(bstate.reconciliation_state)}` : ""}${bstate.decision ? ` · ${esc(bstate.decision)}` : ""}</span>` : ""}
    ${timing.length ? `<span class="muted">${timing.join(" · ")}</span>` : ""}
    ${reason ? `<span class="tr-reason">REASON ${esc(String(reason).slice(0, 160))}</span>` : ""}
  </div>`;
}
async function hydrateBettingState(gameId, el) {
  const cached = bstateCached(gameId);
  if (cached) {
    el.dataset.bstate = JSON.stringify(cached);
    const holder = el.closest(".tr-row");
    if (holder && state.lastPayload) {
      const g = state.games.find((gm) => String(gm.game_id) === String(gameId));
      const exec = (state.betting && state.betting.recent || []).find(
        (r) => String(r.game_id) === String(gameId));
      if (g) holder.innerHTML = traceHTML(g, exec, cached);
    }
    return;
  }
  try {
    const resp = await fetch(API_BETTING_STATE(gameId));
    if (!resp.ok) return;                    // 404: game left the window — keep served values
    const bstate = await resp.json();
    BSTATE_CACHE.set(String(gameId), { at: Date.now(), value: bstate });
    if (el.isConnected) el.dataset.bstate = JSON.stringify(bstate);
    const holder = el.closest(".tr-row");
    if (holder && state.lastPayload) {
      const g = state.games.find((gm) => String(gm.game_id) === String(gameId));
      const exec = (state.betting && state.betting.recent || []).find(
        (r) => String(r.game_id) === String(gameId));
      if (g) holder.innerHTML = traceHTML(g, exec, bstate);
    }
  } catch (_) { /* best-effort hydration; served values remain */ }
}
function renderExecutionTrace() {
  const list = $("traceList");
  if (!list) return;
  const execs = (state.betting && state.betting.recent) || [];
  if (!execs.length) {
    list.innerHTML = '<div class="alerts-empty">No executions to trace</div>';
    return;
  }
  list.innerHTML = execs.map((r) => {
    const g = state.games.find((gm) => String(gm.game_id) === String(r.game_id))
      || { game_id: r.game_id, home_team: "", away_team: "" };
    return `<div class="tr-row" data-game-id="${esc(r.game_id)}">${traceHTML(g, r, null)}</div>`;
  }).join("");
  list.querySelectorAll(".tr-row[data-game-id]").forEach((el) =>
    hydrateBettingState(el.dataset.gameId, el));
}

/* ── AUTO BETTING panel (directive 2026-09-21) ───────────────
   The kill switch and unit price are consumed by the SERVER's betting
   layer; this panel only displays its authoritative status and sends
   explicitly-validated settings.  Nothing here can raise a limit, touch
   dry-run mode, or place a bet — the execution worker and its limits are
   entirely server-side.  Credential material never exists in this file. */
const BETTING_API = "/api/v4/betting";

function money(v) {
  return (v == null || !isFinite(v)) ? "–" : `R${Number(v).toFixed(2)}`;
}

function abStatusHTML(st) {
  // ── Mode pill (in alerts-head) ─────────────────────────────
  const modePill = $("abModePill");
  if (modePill) {
    modePill.textContent = st.mode || "--";
    modePill.className = "pill ab-mode-pill " + (st.dry_run ? "dry" : st.enabled ? "live" : "off");
  }
  // ── Header status pills (global summary) ──────────────────
  const abGlobal = $("abGlobalPill");
  if (abGlobal) {
    abGlobal.textContent = st.enabled ? "AUTO BET 🟢 ARMED" : "AUTO BET 🔴 OFF";
    abGlobal.style.color = st.enabled ? "var(--green)" : "var(--red)";
    abGlobal.title = `Auto Betting ${st.enabled ? "enabled" : "disabled"} · ${st.mode || "--"}`;
  }
  const abModeHeader = $("abModePillHeader");
  if (abModeHeader) {
    abModeHeader.textContent = st.mode || "--";
    abModeHeader.style.color = st.dry_run ? "var(--amber)" : st.enabled ? "var(--green)" : "var(--muted)";
  }
  // ── Kill-switch state pill ─────────────────────────────────
  const ksPill = $("abKillSwitchPill");
  if (ksPill) {
    ksPill.textContent = `KILL SWITCH: ${st.enabled ? "OFF (armed)" : "ON (blocked)"}`;
    ksPill.style.color = st.enabled ? "var(--amber)" : "var(--green)";
    ksPill.title = "Kill switch controls whether the betting worker will place bets. ON = blocked.";
  }
  // ── Real-submission authorization (the SECOND server-side interlock) ──
  // Read live from the backend: a real click additionally requires
  // BETTING_BROWSER_SUBMIT to be set.  The UI shows the REAL authority,
  // never a cosmetic toggle.
  const submitPill = $("abSubmitPill");
  if (submitPill) {
    const authorized = st.browser_submit_authorized === true;
    submitPill.textContent = authorized ? "REAL SUBMIT: 🟢 AUTHORIZED"
                                       : "REAL SUBMIT: 🔴 LOCKED";
    submitPill.style.color = authorized ? "var(--green)" : "var(--red)";
    submitPill.title =
      (authorized
        ? "BETTING_BROWSER_SUBMIT is set — a real submission can occur once "
          + "Auto-Bet is ON and every gate passes"
        : "BETTING_BROWSER_SUBMIT is not set — real submission is refused at "
          + "the submission boundary")
      + (st.dry_run ? " · DRY_RUN is on" : ` · mode ${st.mode || "--"}`);
  }
  // ── Global state bar ───────────────────────────────────────
  const ksVal = $("abKillSwitchVal");
  if (ksVal) {
    ksVal.textContent = st.enabled ? "OFF (armed)" : "ON (blocked)";
    ksVal.className = "ab-state-val " + (st.enabled ? "ab-val-on" : "ab-val-off");
  }
  const modeVal = $("abModeVal");
  if (modeVal) {
    modeVal.textContent = st.mode || "--";
    modeVal.className = "ab-state-val " + (st.dry_run ? "ab-val-dry" : "ab-val-live");
  }
  const statusVal = $("abStatusVal");
  if (statusVal) {
    statusVal.textContent = st.enabled ? "ARMED" : "IDLE";
    statusVal.className = "ab-state-val " + (st.enabled ? "ab-val-on" : "ab-val-off");
  }
  const credVal = $("abCredVal");
  if (credVal) {
    const cred = st.credentials || {};
    const credParts = [];
    if (cred.username != null) credParts.push(cred.username ? "USER ✓" : "USER ✗");
    if (cred.password != null) credParts.push(cred.password ? "PASS ✓" : "PASS ✗");
    credVal.textContent = credParts.length ? credParts.join(" · ") : "—";
    credVal.className = "ab-state-val muted";
  }
  // ── Switch + unit price ────────────────────────────────────
  const sw = $("abSwitch");
  sw.disabled = false;
  sw.checked = st.enabled === true;
  const stopBtn = $("abStop");
  if (stopBtn) {
    stopBtn.disabled = false;
    // the button is a persistent OFF; show it as inert when betting is already off
    stopBtn.classList.toggle("is-off", st.enabled !== true);
    stopBtn.textContent = st.enabled === true ? "\u25A0 STOP" : "\u25A0 STOPPED";
  }
  // ── HEAT (market-heat guardrail switch) ────────────────────
  // Server-owned policy switch: painted from this same status read, enabled
  // under the same gate as the other money controls.  It never places a bet.
  const heatBtn = $("abHeat");
  const heat = st.market_heat || {};
  if (heatBtn) {
    heatBtn.disabled = false;
    const heatOn = heat.enabled !== false;
    heatBtn.classList.toggle("is-off", !heatOn);
    heatBtn.textContent = !heatOn ? "HEAT: OFF"
      : (heat.tripped === true ? "HEAT: PAUSED" : "HEAT: ON");
    heatBtn.title = !heatOn
      ? "MARKET-HEAT guardrail OFF — arming is not paused by market heat. Click to turn it back on."
      : (heat.tripped === true
          ? `MARKET-HEAT guardrail PAUSED arming — ${heat.text || "unders are being beaten"}. Click to turn it off.`
          : `MARKET-HEAT guardrail ON — ${heat.text || "market is within the 45% band"}. Click to turn it off.`);
  }
  // ── COHORT overlays: independent toggles + per-layer unit sizes ───
  const layers = st.cohort_layers || [];
  document.querySelectorAll(".cohort-toggle").forEach(t => {
    const cfg = layers.find(c => c.layer === t.dataset.layer);
    t.disabled = false;
    t.checked = cfg ? cfg.enabled === true : false;
  });
  document.querySelectorAll(".cohort-units").forEach(u => {
    const cfg = layers.find(c => c.layer === u.dataset.layer);
    u.disabled = false;
    if (document.activeElement !== u && cfg) u.value = cfg.units;
  });
  const cstate = $("abCohortState");
  if (cstate) {
    const zOn = st.z_cohort_enabled === true;
    cstate.textContent = zOn ? "z ON" : "z BLOCKED";
    cstate.title = zOn
      ? `z master layer armed; floor > ${st.z_cohort_floor ?? 1}`
      : "z layer DISARMED — set AUTOBET_Z_COHORT_ENABLED=true and restart to arm";
    cstate.style.color = zOn ? "var(--muted)" : "var(--amber)";
  }
  $("abSwitchLabel").textContent =
    `AUTO BETTING: ${st.enabled ? "ON" : "OFF"}${st.dry_run ? " (DRY RUN)" : ""}`;
  const up = $("abUnitPrice");
  if (document.activeElement !== up) up.value = st.unit_price ?? "";
  // The operator must be able to TYPE the unit price, so enable it under the
  // SAME successful /api/v4/betting/status gate that enables the switch and
  // Save.  Range enforcement stays server-side (config.min/max_unit_price) —
  // nothing here can raise a limit or bypass a check.
  up.disabled = false;
  $("abSaveUnit").disabled = false;
  // ── LADDER (win progression) ───────────────────────────────
  // The select is a SERVER-OWNED value, so it is painted from this same status
  // read and enabled under the SAME gate as the switch and the unit price.
  // 2026-11-02 (operator: "why can't I switch my ladder on"): it shipped
  // `disabled` in the markup with a change handler and NO paint at all, so it
  // was permanently inert AND read "OFF" while the server had ladder_wins=4.
  const lad = $("abLadder");
  if (lad) {
    if (document.activeElement !== lad) lad.value = String(st.ladder_wins ?? 0);
    lad.disabled = false;
  }
  const lim = [];
  if (st.max_stake_per_bet != null) lim.push(`max stake ${money(st.max_stake_per_bet)}`);
  if (st.max_bets_per_day != null) lim.push(`max ${st.max_bets_per_day} bets/day`);
  if (st.max_daily_exposure != null) lim.push(`max exposure ${money(st.max_daily_exposure)}`);
  $("abLimitsNote").textContent =
    "limits: " + (lim.length ? lim.join(" · ") : "NOT CONFIGURED — betting blocked (set BETTING_* env vars)");
  // ── Today stats ───────────────────────────────────────────
  const t = st.today || {};
  // the SIGNED-IN balance as the lane last read it; UNREADABLE is stated,
  // never faked (R5 stakes the whole balance below one unit).
  const bal = $("abBalance");
  if (bal) {
    bal.textContent = st.provider_balance != null ? money(st.provider_balance)
                                                 : "UNREADABLE";
    bal.classList.toggle("neg", st.provider_balance == null);
  }
  $("abTodayBets").textContent = t.bets ?? "–";
  $("abTodayUnits").textContent = t.units ?? "–";
  // §8: DRY_RUN shows simulated exposure (no real money moved); LIVE shows
  // real wagered amount.  The two are never mixed.
  if (t.is_simulated) {
    const sim = t.amount_simulated;
    $("abTodayAmount").textContent = (sim != null && isFinite(sim))
      ? `R0.00 (simulated: R${Number(sim).toFixed(2)})`
      : "R0.00 (simulated: –)";
  } else {
    $("abTodayAmount").textContent = money(t.amount_real ?? t.amount);
  }
  $("abTodayRemaining").textContent =
    t.remaining_exposure != null ? money(t.remaining_exposure) : "–";
  // ── Execution list ────────────────────────────────────────
  const list = $("abExecList");
  if (!st.recent || !st.recent.length) {
    list.innerHTML = '<li class="alerts-empty">No executions yet</li>';
  } else {
    list.innerHTML = st.recent.map((r) => {
      const statusLower = (r.status || "UNKNOWN").toLowerCase();
      // rejection/block reasons shown explicitly (§7 / directive §11)
      const hasReason = r.error_message && r.status !== "ACCEPTED";
      const reasonNote = hasReason
        ? `<span class="muted ab-reason et-reason">${esc(r.error_message.slice(0, 80))}</span>`
        : (r.error_code
          ? `<span class="muted ab-reason">[${esc(r.error_code)}]</span>`
          : (r.provider_ref
            ? `<span class="muted ab-reason">${esc(r.provider_ref.slice(0, 40))}</span>`
            : ""));
      return `
      <li class="ab-exec st-${esc(statusLower)}">
        <span class="ab-game" title="game ID">${gameIdLinkHTML(r.game_id, r.source_url)}</span>
        <span class="ab-alert muted" title="alert ID">${esc(r.alert_id ? `A:${r.alert_id}` : "")}</span>
        <span class="ab-chk muted">${esc(r.checkpoint != null ? "@" + r.checkpoint + "%" : "")}</span>
        <span title="direction/selection">${esc(r.selection || "")}</span>
        <span class="al-num" title="price/odds">${r.price != null ? num1(r.price) : "–"}</span>
        <span class="al-num" title="stake units">${r.stake_units != null ? num1(r.stake_units) + "u" : "–"}</span>
        <span class="al-num" title="stake amount">${money(r.stake_amount)}</span>
        <span class="ab-status" title="execution status">${esc(r.status || "")}</span>
        ${r.provider_ref ? `<span class="muted" title="provider ref">${esc(r.provider_ref.slice(0, 20))}</span>` : ""}
        ${r.execution_id ? `<span class="muted ab-id" title="exec ID" style="font-size:9px">${esc(r.execution_id.slice(0, 12))}</span>` : ""}
        <span class="muted">${esc((r.requested_at_utc || "").replace("T", " ").slice(0, 19))}</span>
        ${reasonNote}
      </li>`;
    }).join("");
  }
}

/* ── AUDIO: a bet was PLACED (2026-11-01) ─────────────────────────────────
   Off /api/v4/betting/status's `recent` array (already polled).  The first
   call SEEDS the set, so opening the dashboard never replays the ledger. */
const AB_PLACED_STATUSES = new Set(["SUBMITTED", "ACCEPTED", "SETTLED", "PUSHED"]);
let AB_SEEN_IDS = null;

function alertBetPlaced(recent) {
  const placed = (Array.isArray(recent) ? recent : []).filter((r) =>
    AB_PLACED_STATUSES.has(String((r && r.status) || "").toUpperCase()));
  if (AB_SEEN_IDS === null) {
    AB_SEEN_IDS = new Set(placed.map((r) => r.execution_id));
    return;
  }
  const fresh = placed.filter((r) => r.execution_id && !AB_SEEN_IDS.has(r.execution_id));
  placed.forEach((r) => { if (r.execution_id) AB_SEEN_IDS.add(r.execution_id); });
  if (!fresh.length || !audioEnabled()) return;
  playAlertCue("bet");
}

/* ── AUDIO: a game entered the TRADABLE set (2026-11-02) ──────────────────
   Keyed on the FULL payload, never the filtered view; a Set keeps it idempotent
   across the refresh, a 60 s per-game cooldown stops a flap, and a burst of
   entries is one cue. */
let TRADABLE_ON = new Set();
let TRADABLE_LAST = {};
const TRADABLE_COOLDOWN_MS = 60000;

function alertTradableArmed(games) {
  const now = Date.now();
  const next = new Set();
  const fresh = [];
  for (const g of games || []) {
    if (!isBettable(g)) continue;
    const id = String((g && g.game_id) || "");
    if (!id) continue;
    next.add(id);
    if (!TRADABLE_ON.has(id) && now - (TRADABLE_LAST[id] || 0) > TRADABLE_COOLDOWN_MS) fresh.push(id);
  }
  TRADABLE_ON = next;
  if (!fresh.length || !audioEnabled()) return;
  for (const id of fresh) TRADABLE_LAST[id] = now;
  playAlertCue("tradable");
}

async function refreshBettingStatus() {
  try {
    const resp = await fetch(`${BETTING_API}/status`);
    // keep the MODE buttons honest: paint from the served payload, never from
    // the click that was sent
    try {
      const _pj = resp.clone();
      _pj.json().then((s) => { if (s && s.cohort_mode) paintCohortMode(s.cohort_mode); }).catch(() => {});
    } catch (_) {}
    if (!resp.ok) return;
    state.betting = await resp.json();
    abStatusHTML(state.betting);
    alertBetPlaced(state.betting.recent || []);
    loadCandidates();
    if (state.lastPayload) renderCards(state.lastPayload);
  } catch (_) { /* betting panel is best-effort; never breaks the board */ }
}

/* The settled final for each candidate's game, from the SAME block the
   RESULTED ALERTS panel settles on (GET /api/v4/alert-outcomes).  The server
   clamps the id list at 200, so ask in chunks of 195.  Absence is not a
   verdict: a game with no settled final simply carries no number here. */
// A settled final is IMMUTABLE.  Per-game outcome lookups cost the server a
// snapshot-tail scan each, so the old id-by-id route could only afford a small
// window and older fixtures rendered "—" (operator report 2026-12-05).
// /candidate-finals serves the WHOLE ledger in one read (game_results, falling
// back to the results-feed sidecar); still cache per page load and re-ask at
// most once a minute so a newly settled game appears without hammering.
const _finalsCache = new Map();      // game_id -> settled final_total
let _finalsAskedAt = 0;
const FINALS_RETRY_MS = 60000;

async function candidateFinals(rows) {
  const out = {};
  for (const [g, v] of _finalsCache) out[g] = v;
  if (Date.now() - _finalsAskedAt < FINALS_RETRY_MS) return out;
  _finalsAskedAt = Date.now();
  try {
    const resp = await fetch(`${BETTING_API}/candidate-finals`, { cache: "no-store" });
    if (!resp.ok) return out;
    const body = await resp.json();
    for (const [gid, fin] of Object.entries(body.finals || {})) {
      if (fin && fin.final_total != null && isFinite(fin.final_total)) {
        const total = Number(fin.final_total);
        out[gid] = total;
        _finalsCache.set(gid, total);            // settled: never ask again
      }
    }
  } catch (_) { /* the panel is best-effort — a failed lookup never breaks it */ }
  return out;
}

/* final vs THIS ROW's line — the row's own executable line, never the live one.
   No settled final, or no line on the row, is a dash: the panel refuses to
   imply a result it cannot prove. */
function candidateResult(row, finals) {
  const fin = finals[String((row && row.game_id) || "")];
  const line = row ? row.line : null;
  if (fin == null || !isFinite(fin) || line == null || !isFinite(line)) {
    return { word: "—", cls: "ab-res-none" };
  }
  if (fin < line) return { word: "UNDER", cls: "ab-res-under" };
  if (fin > line) return { word: "OVER", cls: "ab-res-over" };
  return { word: "PUSH", cls: "ab-res-push" };
}

/* ── QUALIFYING BETS (operator directive 2026-11-02) ─────────────────────
   Every game that cleared ALL the trade legs, placed or not.  The row's
   `outcome` is PLACED only when the provider accepted a slip; anything else
   carries the refusal that stopped it.  This never invents state: it renders
   /api/v4/betting/candidates verbatim. */
async function loadCandidates() {
  const list = $("abCandList");
  if (!list) return;
  try {
    const resp = await fetch(`${BETTING_API}/candidates?limit=500`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const body = await resp.json();
    const rows = body.candidates || [];
    const today = body.today || [];
    const placed = body.placed || {};
    // Settled finals for the WHOLE ledger in one bulk read — every listed
    // fixture is gradeable, not just the newest page.
    const finals = await candidateFinals(rows.concat(today));
    // ── ONE LINE PER FIXTURE (operator directive 2026-11-19) ──
    // The ledger holds one row per decision (game × progress band × attempt),
    // so a single game repeats for every tick it stayed qualified.  The panel
    // shows ONE line per unique game id; the other entries live under that
    // fixture's dropdown.
    //
    // PLACEMENT IS AN EXECUTION FACT, not a decision row: `placed` carries the
    // newest PLACED execution per game (poll worker and manual placements
    // never write a candidates row).  A fixture with a CONFIRMED execution
    // (ACCEPTED — the bookmaker's own receipt is on file) is shown PLACED with
    // THAT execution's sealed line/price/stake — never a later decision row's,
    // and never "NOT PLACED" just because the decision row for the bet itself
    // fell outside the window.  A SUBMITTED execution carries NO receipt: the
    // slip was SENT and is UNCONFIRMED, so it is never rendered as PLACED.
    const seenIds = new Set(rows.map((r) => r.id));
    const all = rows.concat(today.filter((r) => !seenIds.has(r.id)))
      .sort((a, b) => Number(b.id) - Number(a.id));
    const byGame = new Map();
    for (const r of all) {
      const gid = String(r.game_id || "");
      if (!byGame.has(gid)) byGame.set(gid, []);
      byGame.get(gid).push(r);
    }
    // A dry-run execution (WOULD_BET) is never a placement, even when its
    // status reads ACCEPTED: the provider is the simulator and its reference
    // starts with "dryrun-".  Both markers are honoured when the API ships
    // them (`execution_state`, `provider_ref` are additive).
    const CONFIRMED_STATES = ["ACCEPTED", "SETTLED", "PUSHED"];
    const groups = [...byGame.entries()].map(([gid, entries]) => {
      const bet = placed[gid] || null;
      const betState = String((bet && bet.status) || "").toUpperCase();
      const betExec = String((bet && bet.execution_state) || "").toUpperCase();
      const betRef = String((bet && bet.provider_ref) || "");
      const dryRun = !!bet && (betExec === "WOULD_BET" || /^dryrun-/i.test(betRef));
      // a simulator row is simulation evidence, not placement evidence
      const exec = dryRun ? null : bet;
      const confirmed = !!exec && CONFIRMED_STATES.indexOf(betState) >= 0;
      const unconfirmed = !!exec && betState === "SUBMITTED";
      const placedRow = entries.find((r) =>
        String(r.outcome || "").toUpperCase() === "PLACED") || null;
      const staked = entries.find((r) =>
        r.stake_amount != null && isFinite(r.stake_amount)) || null;
      let row = placedRow || staked || entries[0];
      // the execution ledger outranks a decision row whenever it is newer,
      // when no decision row ever recorded the placement at all, or when the
      // execution is still UNCONFIRMED (the frozen PLACED decision row would
      // otherwise repeat a placement the book never confirmed)
      if (exec && (!placedRow || exec.at_utc > placedRow.at_utc || !confirmed)) {
        row = {
          game_id: gid, outcome: confirmed ? "PLACED" : "NOT_PLACED", reason: "",
          line: exec.line, price: exec.price,
          stake_amount: exec.stake_amount, at_utc: exec.at_utc,
          progress_pct: null, execution_id: exec.execution_id,
          execution_state: exec.status, _fromExecution: true,
          source_url: exec.source_url,
        };
      }
      return { gid, entries, row, confirmed, unconfirmed };
    });
    const head = $("abCandHead");
    if (head) {
      const todayGames = new Set(today.map((r) => String(r.game_id || "")));
      const nPlaced = groups.filter((g) => g.confirmed).length;
      const nUnconf = groups.filter((g) => g.unconfirmed).length;
      head.textContent = `${groups.length} games · ${todayGames.size} today · ` +
        `${nPlaced} placed` + (nUnconf ? ` · ${nUnconf} unconfirmed` : "");
    }
    const entryLine = (r, unconfirmedGame) => {
      const p = String(r.outcome || "").toUpperCase() === "PLACED";
      const word = p ? (unconfirmedGame ? "UNCONFIRMED" : "PLACED") : "NOT PLACED";
      return `<li class="ab-cand-entry">
        <span class="muted">${esc((r.at_utc || "").replace("T", " ").slice(0, 19))}</span>
        <span title="${p && unconfirmedGame ? "sent to PokerBet — no bookmaker receipt" : ""}">${word}</span>
        <span class="al-num" title="UNDER price">${r.price != null ? num1(r.price) : "–"}</span>
        <span class="al-num" title="line">${r.line != null ? num1(r.line) : "–"}</span>
        <span class="muted" title="progress">${r.progress_pct != null ? num1(r.progress_pct) + "%" : ""}</span>
        <span class="al-num" title="stake">${r.stake_amount != null ? money(r.stake_amount) : "–"}</span>
        <span class="muted">${esc(r.reason || "")}</span>
      </li>`;
    };
    list.innerHTML = groups.length ? groups.map(({ entries, row: r, confirmed, unconfirmed }) => {
      const res = candidateResult(r, finals);
      const statusWord = confirmed ? "PLACED"
        : (unconfirmed ? "UNCONFIRMED" : "NOT PLACED");
      const statusCls = confirmed ? "st-accepted"
        : (unconfirmed ? "st-submitted" : "st-blocked");
      const execTitle = r._fromExecution
        ? (confirmed
          ? `placed execution ${r.execution_id || ""} (${r.execution_state || ""}) — bookmaker receipt on file`
          : `execution ${r.execution_id || ""} (${r.execution_state || ""}) — sent to PokerBet, NO bookmaker receipt: not confirmed placed`)
        : "status";
      const headHTML = `<span class="ab-game" title="game ID">${gameIdLinkHTML(r.game_id, r.source_url)}</span>
        <span class="ab-status" title="${esc(execTitle)}">${statusWord}</span>
        <span class="al-num ab-result ${res.cls}" title="settled final vs this row's line">${res.word}</span>
        <span class="al-num" title="UNDER price">${r.price != null ? num1(r.price) : "–"}</span>
        <span class="al-num" title="line">${r.line != null ? num1(r.line) : "–"}</span>
        <span class="muted" title="progress">${r.progress_pct != null ? num1(r.progress_pct) + "%" : ""}</span>
        <span class="al-num" title="stake">${r.stake_amount != null ? money(r.stake_amount) : "–"}</span>
        <span class="muted ab-reason" title="reason">${esc(r.reason || "")}</span>
        <span class="muted">${esc((r.at_utc || "").replace("T", " ").slice(0, 19))}</span>`;
      const others = entries.filter((x) => x !== r)
        .map((x) => entryLine(x, unconfirmed)).join("");
      if (!others) return `<li class="ab-exec ${statusCls}">${headHTML}</li>`;
      return `<li class="ab-cand-group"><details>
        <summary class="ab-exec ${statusCls}">${headHTML}
          <span class="ab-cand-count">${entries.length} entries ▾</span></summary>
        <ul class="ab-cand-entries">${others}</ul>
      </details></li>`;
    }).join("") : '<li class="alerts-empty">No qualifying bets yet</li>';
  } catch (err) {
    list.innerHTML = `<li class="alerts-empty">Candidates unavailable: ${esc(err.message)}</li>`;
  }
}

const _abCandRefresh = $("abCandRefresh");
if (_abCandRefresh) _abCandRefresh.addEventListener("click", loadCandidates);

async function loadBettingHistory() {
  const q = encodeURIComponent($("abHistoryQuery").value.trim());
  const status = encodeURIComponent($("abHistoryState").value);
  const list = $("abHistoryList");
  const audit = $("abAuditList");
  try {
    const response = await fetch(`${BETTING_API}/history?q=${q}&status=${status}&limit=100`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const body = await response.json();
    list.innerHTML = body.executions.length ? body.executions.map((r) =>
      `<li class="ab-exec st-${esc(String(r.status || "UNKNOWN").toLowerCase())}">
        <span class="ab-game">${gameIdLinkHTML(r.game_id, r.source_url)}</span><span>${esc(r.alert_id || "")}</span>
        <span>${esc(r.execution_id || "")}</span><span>${esc(r.market || "TOTAL")} ${esc(r.selection || "")} @ ${num1(r.line)}</span>
        <span>${esc(r.execution_state || r.status || "UNKNOWN")}</span>
        <span>${esc(r.provider_ref || "")}</span><span>${esc(r.error_message || r.rejection_reason || "")}</span>
        <span>${esc(r.requested_at_utc || "")} · ${r.elapsed_ms == null ? "–" : esc(r.elapsed_ms) + "ms"}</span></li>`).join("")
      : '<li class="alerts-empty">No matching executions</li>';
    audit.innerHTML = body.audit.length ? body.audit.map((r) =>
      `<li>${esc(r.at_utc || "")} · ${esc(r.event || "")} · ${esc(r.execution_id || "")} · ${esc(r.reason || "")}</li>`).join("")
      : '<li class="alerts-empty">No audit records for these executions</li>';
  } catch (err) {
    list.innerHTML = `<li class="alerts-empty">History unavailable: ${esc(err.message)}</li>`;
  }
}

$("abHistorySearch").addEventListener("click", loadBettingHistory);
$("abHistoryQuery").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") loadBettingHistory();
});
$("abHistoryState").addEventListener("change", loadBettingHistory);

$("grid").addEventListener("submit", async (ev) => {
  const form = ev.target.closest("form.manual-bet");
  if (!form) return;
  ev.preventDefault();
  ev.stopPropagation();
  const button = form.querySelector("button[type=submit]");
  const dir = form.querySelector('[name="direction"]').value;
  const stake = Number(form.querySelector('[name="stake"]').value);
  const line = Number(form.dataset.line);
  button.disabled = true;
  button.textContent = "SENDING";
  try {
    const response = await fetch(BETTING_API + "/manual", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_id: form.dataset.gameId, market: "TOTAL",
        direction: dir, line, stake,
        idempotency_key: `ui-${crypto.randomUUID()}` }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
    button.textContent = body.execution.execution_state || body.execution.status || "RECORDED";
    await refreshBettingStatus();
    await loadBettingHistory();
  } catch (err) {
    button.textContent = "BLOCKED";
    button.title = err.message;
  } finally {
    setTimeout(() => { if (button.isConnected) button.textContent = "BET"; }, 3000);
  }
});

/* ── CARD [ PLACE BET ] — explicit execution action on an active-alert
   card (directive 2026-09-28).  Submits ONLY the identity the backend
   serves for this exact card (data-* attributes rendered from the game's
   own alert block — canonical game_id, TOTAL market, UNDER side, sealed
   triggered line) plus the user's stake, through the SAME validated
   /betting/manual endpoint as the manual form.  The backend revalidates
   availability, the current line (a stale line is rejected 409), stake,
   unit config and the kill switch.  Purely manual: it never arms or
   triggers the auto-betting worker, and the yellow border never implies
   a bet was placed. */
/* ── ALERT → GAME REVEAL ────────────────────────────────────────────────
   Clicking (or pressing Enter/Space on) a LIVE ALERTS row reveals that
   game's card in the grid: scroll it into view and emphasise it briefly.
   Purely presentational — no navigation, no reload, no re-render, and the
   game's live data stream is untouched.  Identity is the row's canonical
   game_id; a card that is not currently rendered (filtered out) is left
   alone rather than scrolled to something the operator cannot see. */
const CARD_FOCUS_CLASS = "card-focus";
const CARD_FOCUS_MS = 1600;
function revealGameCard(gameId) {
  const card = state.cards.get(String(gameId));
  if (!card || !card.el || !card.el.isConnected) return false;
  card.el.scrollIntoView({ behavior: "smooth", block: "center" });
  card.el.classList.remove(CARD_FOCUS_CLASS);
  void card.el.offsetWidth;            // restart the emphasis transition
  card.el.classList.add(CARD_FOCUS_CLASS);
  clearTimeout(card.focusTimer);
  card.focusTimer = setTimeout(
    () => card.el.classList.remove(CARD_FOCUS_CLASS), CARD_FOCUS_MS);
  return true;
}
function bindAlertReveal() {
  const host = $("activeAlerts");
  if (!host) return;
  const activate = (ev) => {
    const row = ev.target.closest(".al-row[data-game-id]");
    if (!row) return;
    // the row's own controls (the DETAILS disclosure, any button) keep their
    // own behaviour — only the row body reveals the card
    if (ev.target.closest("button, a, input, select, summary, details")) return;
    if (ev.type === "keydown" && ev.key !== "Enter" && ev.key !== " ") return;
    ev.preventDefault();
    revealGameCard(row.dataset.gameId);
  };
  host.addEventListener("click", activate);
  host.addEventListener("keydown", activate);
}

$("grid").addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".card-place-bet");
  if (!btn || btn.disabled) return;
  ev.preventDefault();
  ev.stopPropagation();
  const stakeInput = $("alertStake");
  const stake = Number(stakeInput && stakeInput.value
    || (state.betting && state.betting.unit_price) || 0);
  if (!(stake > 0)) {
    btn.title = "stake unavailable — set the unit stake first";
    return;
  }
  const payload = {
    game_id: btn.dataset.gameId,
    market: "TOTAL",
    direction: btn.dataset.side || "UNDER",
    line: Number(btn.dataset.line),
    stake,
    idempotency_key: `card-${crypto.randomUUID()}`,
  };
  btn.disabled = true;
  const prev = btn.textContent;
  btn.textContent = "SENDING";
  try {
    const resp = await fetch(`${BETTING_API}/manual`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await resp.json();
    if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
    btn.textContent = body.execution.execution_state
      || body.execution.status || "RECORDED";
    await refreshBettingStatus();
    await loadBettingHistory();
  } catch (err) {
    btn.textContent = "REJECTED";
    btn.title = err.message;   // e.g. "requested line is not the current observed Total"
  } finally {
    setTimeout(() => { if (btn.isConnected) { btn.textContent = prev; btn.disabled = false; } }, 3000);
  }
});

$("grid").addEventListener("click", async (ev) => {
  const button = ev.target.closest("button.game-auto-toggle");
  if (!button) return;
  ev.preventDefault();
  ev.stopPropagation();
  const enabled = button.dataset.enabled !== "true";
  button.disabled = true;
  try {
    const response = await fetch(`${BETTING_API}/game/${encodeURIComponent(button.dataset.gameId)}/auto-bet`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    if (!response.ok) {
      const body = await response.json();
      throw new Error(body.detail || `HTTP ${response.status}`);
    }
    await refreshBettingStatus();
  } catch (err) {
    button.title = err.message;
  } finally { button.disabled = false; }
});

/* COHORT overlays: four independent ON/OFF toggles, each with its own unit
   size.  Persistence + audit happen server-side; no bet is placed here. */
async function sendCohortLayer(payload, el) {
  el.disabled = true;
  try {
    const resp = await fetch(`${BETTING_API}/settings`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      console.warn("cohort layer refused", resp.status, body.detail || "");
    }
  } catch (_) {}
  refreshBettingStatus();
  setTimeout(refreshBettingStatus, 1200);
}
document.querySelectorAll(".cohort-toggle").forEach(t => {
  t.addEventListener("change", () => {
    sendCohortLayer({ cohort_layer: { layer: t.dataset.layer,
                    enabled: t.checked ? "ON" : "OFF" } }, t);
  });
});
document.querySelectorAll(".cohort-units").forEach(u => {
  u.addEventListener("change", () => {
    const v = parseFloat(u.value);
    if (!isFinite(v) || v <= 0) { refreshBettingStatus(); return; }
    sendCohortLayer({ cohort_layer: { layer: u.dataset.layer, units: v } }, u);
  });
});

$("abSwitch").addEventListener("change", async (ev) => {
  const want = ev.target.checked ? "ON" : "OFF";
  ev.target.disabled = true;
  try {
    const resp = await fetch(`${BETTING_API}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_betting: want }),
    });
    if (!resp.ok) console.warn("auto-betting switch refused", resp.status);
  } catch (_) {}
  refreshBettingStatus();
});

/* STOP — one click, persists the kill switch.  Same audited endpoint the switch
   uses (POST /settings {auto_betting:"OFF"} -> betting_config row + a
   `kill_switch` bet_audit row), so it survives a restart.  Capture keeps running. */
const _stopBtn = $("abStop");
if (_stopBtn) _stopBtn.addEventListener("click", async () => {
  if (!window.confirm("STOP auto-betting?\n\nThis persists the kill switch — no bet fires until you switch it back on. Data capture keeps running.")) return;
  _stopBtn.disabled = true;
  try {
    const resp = await fetch(`${BETTING_API}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_betting: "OFF" }),
    });
    if (!resp.ok) console.warn("STOP refused", resp.status);
  } catch (_) {}
  refreshBettingStatus();
  setTimeout(refreshBettingStatus, 1200);   // re-read after the write lands
});

/* HEAT — the market-heat guardrail switch.  Same audited endpoint as the kill
   switch: POST /settings {market_heat:"ON"|"OFF"} -> betting_config row +
   a `market_heat_switch` bet_audit row, so it survives a restart.  It changes
   only the global pause policy — every per-game gate still applies. */
const _heatBtn = $("abHeat");
if (_heatBtn) _heatBtn.addEventListener("click", async () => {
  const st = (state.betting && state.betting.market_heat) || {};
  const on = st.enabled !== false;
  const next = on ? "OFF" : "ON";
  const msg = next === "OFF"
    ? "Turn the MARKET-HEAT guardrail OFF?\n\nArming will no longer be paused when the market runs hot. The kill switch, limits, price floor, line age and the fingerprint gate all still apply."
    : "Turn the MARKET-HEAT guardrail back ON?\n\nArming pauses again while ≥45% of recent settled games finish OVER the line.";
  if (!window.confirm(msg)) return;
  _heatBtn.disabled = true;
  try {
    const resp = await fetch(`${BETTING_API}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ market_heat: next }),
    });
    if (!resp.ok) console.warn("market-heat switch refused", resp.status);
  } catch (_) {}
  refreshBettingStatus();
  setTimeout(refreshBettingStatus, 1200);   // re-read after the write lands
});

const _ladderSel = $("abLadder");
if (_ladderSel) _ladderSel.addEventListener("change", async (ev) => {
  const v = parseInt(ev.target.value, 10);
  ev.target.disabled = true;
  try {
    const resp = await fetch(`${BETTING_API}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ladder_wins: v }),
    });
    if (!resp.ok) {
      // never fail silently on a money control: say it, then let the repaint
      // restore the server's value
      console.warn("ladder selection refused", resp.status);
      const st = $("abLadderState");
      if (st) {
        const prev = st.textContent;
        st.textContent = `refused (HTTP ${resp.status})`;
        setTimeout(() => { if (st.isConnected) st.textContent = prev; }, 4000);
      }
    }
  } catch (_) {}
  refreshBettingStatus();
});

// ── OPERATOR RESTART + COHORT MODE (2026-11-26) ──────────────────────
// Mode is a policy flip served from betting_config; the button only asks the
// server to change it and then repaints from the STATUS payload, so the page
// can never show a mode the server is not actually in.
function paintCohortMode(mode) {
  document.querySelectorAll(".ab-mode-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.cohortMode === mode);
  });
  const st = $("abModeState");
  if (st) st.textContent = mode || "--";
}

document.querySelectorAll(".ab-mode-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const wanted = btn.dataset.cohortMode;
    btn.disabled = true;
    try {
      const resp = await fetch(`${BETTING_API}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cohort_mode: wanted }),
      });
      if (!resp.ok) {
        const st = $("abModeState");
        if (st) st.textContent = `refused (HTTP ${resp.status})`;
      }
    } catch (_) {}
    btn.disabled = false;
    refreshBettingStatus();
  });
});

const _restartBtn = $("abRestart");
if (_restartBtn) _restartBtn.addEventListener("click", async () => {
  const st = $("abRestartState");
  if (!window.confirm("Restart blm-server now? Live capture and auto-bet pause for ~10s.")) return;
  _restartBtn.disabled = true;
  if (st) st.textContent = "restarting…";
  try {
    const resp = await fetch(`${BETTING_API}/restart`, { method: "POST" });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      if (st) st.textContent = `refused: ${body.detail || resp.status}`;
    } else if (st) {
      st.textContent = "restart requested";
    }
  } catch (_) {
    if (st) st.textContent = "restart requested (connection dropped)";
  }
  setTimeout(() => { _restartBtn.disabled = false; }, 30000);
});

$("abSaveUnit").addEventListener("click", async () => {
  const raw = $("abUnitPrice").value;
  const v = parseFloat(raw);
  if (!isFinite(v) || v <= 0) { refreshBettingStatus(); return; }
  try {
    await fetch(`${BETTING_API}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ unit_price: v }),
    });
  } catch (_) {}
  refreshBettingStatus();
});

refreshBettingStatus();

// Alert history is restored from local storage; the ACTIVE store is never
// restored from it — it is always re-derived from live observations, so a
// reload can never promote a resolved record back to active.  Competition
// display labels come from the filter buttons already in the page.
loadAlertHistory();
loadQ3BreakHistory();
Object.assign(LEAGUE_LABELS, leagueLabelsFrom(document));
refresh();
// Resulted Alerts section: one reusable-accordion init — collapsed by
// default, persisted per session, arrow synced from button AND summary
// clicks, expanded body independently scrollable (styles.css).
initAccordionSection({
  detailsId: "resultedDetails",
  buttonId: "resultedExpandBtn",
  prefKey: RESULTED_COLLAPSED_PREF,
  defaultCollapsed: true,
});
// /live runs on its OWN cadence (LIVE_POLL_MS), longer than the server's
// single-flight cache TTL, and refresh() self-gates so polls never overlap.
// The light-weight channels keep the original fast cadence.
liveTimer = setInterval(refresh, LIVE_POLL_MS);
bettingTimer = setInterval(refreshBettingStatus, POLL_MS);
startStatusPolling();

[ ["checkpointFilter", "checkpointFilter"], ["directionFilter", "directionFilter"],
  ["alertStateFilter", "alertStateFilter"], ["betStateFilter", "betStateFilter"],
  ["gameStateFilter", "gameStateFilter"] ]
  .forEach(([id, key]) => $(id).addEventListener("change", (ev) => {
    state[key] = ev.target.value;
    if (state.lastPayload) renderCards(state.lastPayload);
  }));

/* GLOBAL SEARCH — debounced just enough to stay responsive while live;
   case-insensitive substring across game + bound-execution fields. */
let __searchTimer = null;
$("globalSearch").addEventListener("input", (ev) => {
  const v = ev.target.value.trim().toLowerCase();
  if (__searchTimer) clearTimeout(__searchTimer);
  __searchTimer = setTimeout(() => {
    state.search = v;
    if (state.lastPayload) renderCards(state.lastPayload);
  }, 120);
});

/* ── EXECUTION / AUDIT TRACE — server-state hydration ──
   Chain rows are rendered from the status payload immediately; the
   per-game state endpoint then adds the server-authoritative decision,
   reconciliation state and blocked reason.  BEST-EFFORT ONLY: the
   endpoint 404s for games outside the live window and is skipped. */
$("traceRefresh").addEventListener("click", () => renderExecutionTrace());
const TRACE_RECONCILE_STATES = ["UNKNOWN", "RECONCILING", "EXPIRED"];
function traceStateOf(el) {
  try { return JSON.parse(el.dataset.bstate || "null"); } catch (_) { return null; }
}
traceTimer = setInterval(() => {
  document.querySelectorAll(".tr-row[data-game-id]").forEach((el) => {
    const b = traceStateOf(el);
    if (b && TRACE_RECONCILE_STATES.includes(b.reconciliation_state)) {
      hydrateBettingState(el.dataset.gameId, el);
    }
  });
}, POLL_MS);

/* ═══ AUTH BOOTSTRAP + SIGN-OUT (BLM login layer) ═══════════════════
   Reads the current identity (and the CSRF token) from /api/auth/me and
   wires the SIGN OUT control.  The role shown here is COSMETIC — every
   authorisation decision is made server-side. */
(function blmAuthBootstrap() {
  BLM_AUTH.load().then((me) => {
    const who = document.getElementById("blmUserPill");
    if (who && me && me.username) {
      who.textContent = `${String(me.username).toUpperCase()} · ` +
                        `${String(me.role || "").toUpperCase()}`;
      who.title = `Signed in as ${me.username} (${me.role})`;
    }
  });
  const out = document.getElementById("signOutBtn");
  if (out) {
    out.addEventListener("click", () => {
      out.disabled = true;
      out.textContent = "SIGNING OUT…";
      BLM_AUTH.logout();
    });
  }
})();
