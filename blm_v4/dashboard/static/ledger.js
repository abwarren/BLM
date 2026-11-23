/* BLM LEDGER — Step 1 page.  READS TWO ENDPOINTS, NOTHING ELSE.
 *
 *   GET /api/v4/ledger                      the merged rows (one per game+checkpoint)
 *   GET /api/v4/ledger/{game}/{checkpoint}  the evidence behind one row
 *
 * No other request is issued: no /live, no /betting/history, no alert panel.
 * Nothing is re-derived here either — the frozen line, the verdict, the final
 * total, the qualified flag and the execution status are printed exactly as
 * served.  That rule is the point of the ledger: the page that showed a
 * verdict beside a number it had not been computed from, and a "final" for a
 * game with no result row, was doing display-time arithmetic.  This one does
 * not; if a number is wrong, the endpoint is wrong.
 */
(function () {
  "use strict";

  const API_LEDGER = "/api/v4/ledger";
  const API_DETAIL = (gid, cp) => `${API_LEDGER}/${encodeURIComponent(gid)}/${encodeURIComponent(cp)}`;
  const EXPANDED = new Set();

  const el = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const num = (v, d = 1) => (v == null || !isFinite(v)) ? "—" : Number(v).toFixed(d);
  const stamp = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    return isNaN(d) ? "—" : d.toISOString().slice(0, 16).replace("T", " ");
  };
  const keyOf = (row) => `${row.key.game_id}|${row.key.checkpoint}`;

  /* ── the URL is the filter state (so a view is linkable and reproducible) ── */
  function params() {
    const p = new URLSearchParams(location.search);
    const out = {};
    ["state", "league", "date", "window", "cursor", "until"].forEach((k) => {
      const v = (p.get(k) || "").trim();
      if (v) out[k] = v;
    });
    if (!out.window) out.window = "24";
    return out;
  }

  function writeParams(obj) {
    const p = new URLSearchParams();
    Object.keys(obj).sort().forEach((k) => { if (obj[k]) p.set(k, obj[k]); });
    const qs = p.toString();
    history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
  }

  function query(obj) {
    const p = new URLSearchParams();
    Object.keys(obj).forEach((k) => { if (obj[k] != null && obj[k] !== "") p.set(k, obj[k]); });
    return p.toString();
  }

  /* ── the counters the directive asks the header to carry ── */
  function renderCounters(c) {
    if (!c) return "";
    const causes = Object.keys(c.unresolved_by_cause || {})
      .map((k) => `${esc(k)} ${c.unresolved_by_cause[k]}`).join(" · ") || "none";
    const items = [
      ["active", c.live], ["triggered", c.triggered], ["qualified", c.qualified],
      ["placed unconfirmed", c.placed_unconfirmed],
      ["placed confirmed", c.placed_confirmed],
      ["settled UNDER", c.settled_under], ["settled OVER", c.settled_over],
      ["unresolved", c.unresolved],
    ];
    el("lgCounters").innerHTML = items.map(
      ([k, v]) => `<span class="lg-count"><b>${v == null ? "—" : v}</b> ${esc(k)}</span>`
    ).join("") + `<span class="lg-count lg-causes"><b>causes</b> ${causes}</span>`;
    return "";
  }

  /* ── the bet chip, from the execution block only ── */
  function chip(ex) {
    if (!ex || !ex.execution_id) return `<span class="chip chip-none">NONE</span>`;
    if (ex.confirmed) return `<span class="chip chip-placed">PLACED</span>`;
    const s = String(ex.status || "").toUpperCase();
    if (s === "BLOCKED" || s === "REJECTED" || s === "FAILED") {
      return `<span class="chip chip-blocked" title="${esc(ex.block_reason || "")}">BLOCKED</span>`;
    }
    return `<span class="chip chip-submitted">SUBMITTED</span>`;
  }

  /* The strip's five words are the directive's vocabulary; the SERVER says
     which ones are reached (row.state_strip is the list of completed steps),
     so the page only decides how they look, never what is achieved. */
  const STEPS = ["ALERT", "QUALIFIED", "SUBMITTED", "PLACED", "SETTLED"];
  function strip(reached) {
    const on = new Set(reached || []);
    return `<span class="strip">` + STEPS.map(
      (s) => `<span class="step${on.has(s) ? " on" : ""}">${esc(s)}</span>`
    ).join("") + `</span>`;
  }

  function rowHTML(row) {
    const a = row.alert || {}, q = row.qualify || {}, x = row.execution || {},
      r = row.result || {}, g = row.game || {}, k = row.key;
    const score = Array.isArray(a.score_at_trigger)
      ? `${a.score_at_trigger[0]}–${a.score_at_trigger[1]}` : "—";
    const qCls = q.ok ? "q-ok" : "q-no";
    const qTxt = q.ok ? "✓" : `✗ <span class="muted">${esc(q.reason || "")}</span>`;
    const final = r.final_total == null ? "—" : r.final_total;
    const verdict = r.verdict || "PENDING";
    const vCls = verdict === "UNDER" ? "v-under" : verdict === "OVER" ? "v-over"
      : verdict === "PUSH" ? "v-push" : "v-pending";
    return `
      <tr class="lg-row" data-key="${esc(keyOf(row))}" tabindex="0">
        <td>${stamp(a.trigger_at)}</td>
        <td>${esc(g.league || "")}</td>
        <td title="${esc(g.home)} vs ${esc(g.away)}">${esc(g.home)} vs ${esc(g.away)}</td>
        <td>${esc(score)} <span class="muted">${num(a.progress_pct, 1)}%</span></td>
        <td class="strong">${num(a.frozen_line, 1)}</td>
        <td>${a.strength == null ? "—" : num(a.strength, 2) + "×"}</td>
        <td class="${qCls}">${qTxt}</td>
        <td>${chip(x)}${x.stake != null ? ` <span class="muted">${num(x.stake, 2)}@${num(x.price, 2)}</span>` : ""}</td>
        <td>${final}</td>
        <td class="${vCls}">${esc(verdict)}</td>
        <td>${strip(row.state_strip)}</td>
      </tr>`;
  }

  function detailHTML(d) {
    const ev = d.evidence || {};
    const checks = ev.reconciliation && ev.reconciliation.checks;
    return `
      <tr class="lg-detail"><td colspan="11">
        <div class="lg-detail-grid">
          <div>
            <h4>Trigger snapshot</h4>
            <pre>${esc(JSON.stringify(ev.trigger_snapshot || {}, null, 2))}</pre>
          </div>
          <div>
            <h4>Gate</h4>
            <pre>${esc(JSON.stringify(ev.gate_reasons || {}, null, 2))}</pre>
            <div class="muted">matched by: ${esc(d.qualify.matched_by || "—")}</div>
          </div>
          <div>
            <h4>Execution</h4>
            <pre>${esc(JSON.stringify({
              execution_id: d.execution.execution_id,
              idempotency_key: d.execution.idempotency_key,
              status: d.execution.status,
              confirmed: d.execution.confirmed,
              receipt: d.execution.receipt,
              block_reason: d.execution.block_reason,
            }, null, 2))}</pre>
            <h4>Audit / balance evidence</h4>
            <pre>${esc(JSON.stringify(ev.execution_audit || [], null, 2))}</pre>
          </div>
          <div>
            <h4>Result</h4>
            <pre>${esc(JSON.stringify({
              status: d.result.status,
              final_total: d.result.final_total,
              verdict: d.result.verdict,
              result_source: d.result.result_source,
              cause: d.result.reconciliation_cause,
              ended_at: d.result.ended_at,
            }, null, 2))}</pre>
            <h4>Reconciliation checks</h4>
            <pre>${esc(JSON.stringify(checks || {}, null, 2))}</pre>
          </div>
        </div>
      </td></tr>`;
  }

  /* ── the only two requests this page makes ── */
  async function loadDetail(tr) {
    const row = tr.__row;
    const d = await fetch(API_DETAIL(row.key.game_id, row.key.checkpoint),
      { headers: { Accept: "application/json" } }).then((r) => r.json());
    const detail = document.createElement("tbody");
    detail.innerHTML = detailHTML(d);
    tr.after(detail.firstElementChild || detail);
  }

  async function load(reset) {
    const p = params();
    if (reset) delete p.cursor;
    el("lgNote").textContent = "loading…";
    const res = await fetch(`${API_LEDGER}?${query(p)}`,
      { headers: { Accept: "application/json" } });
    if (!res.ok) {
      el("lgNote").textContent = `ledger unavailable (${res.status})`;
      return;
    }
    const body = await res.json();
    if (reset) { el("lgRows").innerHTML = ""; EXPANDED.clear(); }
    renderCounters(body.counts);
    el("lgWindow").textContent =
      `${(body.window || {}).hours}h window · ${(body.window || {}).since || ""} → ${(body.window || {}).until || ""}`;
    const html = (body.rows || []).map(rowHTML).join("");
    el("lgRows").insertAdjacentHTML("beforeend", html);
    Array.from(el("lgRows").querySelectorAll("tr.lg-row"))
      .slice(-(body.rows || []).length)
      .forEach((tr, i) => { tr.__row = body.rows[i]; });
    const next = (body.pagination || {}).next_cursor;
    el("lgMore").hidden = !next;
    el("lgMore").__cursor = next || null;
    el("lgNote").textContent = (body.rows || []).length
      ? `${body.pagination.returned} row(s) · ${body.counts.unresolved} unresolved`
      : "no ledger rows for this window";
  }

  /* ── wiring ── */
  document.addEventListener("click", async (e) => {
    const tr = e.target.closest && e.target.closest("tr.lg-row");
    if (tr) {
      const k = tr.dataset.key;
      if (EXPANDED.has(k)) {
        const det = tr.nextElementSibling;
        if (det && det.classList.contains("lg-detail")) det.remove();
        EXPANDED.delete(k);
        return;
      }
      EXPANDED.add(k);
      try { await loadDetail(tr); }
      catch (err) { EXPANDED.delete(k); el("lgNote").textContent = `detail failed: ${err}`; }
    }
  });

  el("lgMore").addEventListener("click", () => {
    const p = params();
    if (el("lgMore").__cursor) p.cursor = el("lgMore").__cursor;
    writeParams(p);
    load(false);
  });

  el("lgFilters").addEventListener("submit", (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const next = {};
    ["state", "league", "date", "window"].forEach((k) => {
      const v = String(f.get(k) || "").trim();
      if (v) next[k] = v;
    });
    if (!next.window) next.window = "24";
    writeParams(next);
    load(true);
  });

  el("lgReset").addEventListener("click", () => {
    writeParams({ window: "24" });
    el("lgFilters").reset();
    load(true);
  });

  /* initial paint from the URL */
  const initial = params();
  el("lgFilters").elements.state.value = initial.state || "";
  el("lgFilters").elements.league.value = initial.league || "";
  el("lgFilters").elements.date.value = initial.date || "";
  el("lgFilters").elements.window.value = initial.window || "24";
  if (!location.search) writeParams(initial);
  load(true);
})();
