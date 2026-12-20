// Built-in reviewer panel. Uses only the public reviewer API (/api/v1/review/),
// so a program can replace this page with its own at any time.
//
// Claims: the review you hold is released when you open another one, press
// Release, or close/reload the tab. Otherwise it expires after the program's
// claim time (config.claim_minutes).
//
// Drafts: what you type into a review is saved on the server (and in this
// browser, in case the network drops) for config.draft_minutes, so it follows
// you to another device and survives an accidental close. Reclaim the review
// and it comes back.
(() => {
  let csrf = ""; let config = null; let stage = ""; let current = null; let held = null;
  const DRAFT_PREFIX = "ysws-review-draft:";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const hours = (s) => `${((s || 0) / 3600).toFixed(1)} h`;
  const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const toast = (text) => { const t = $("toast"); t.textContent = text; t.hidden = false; setTimeout(() => (t.hidden = true), 3500); };

  async function api(path, opts = {}) {
    const res = await fetch(`/api/v1/${path}`, {
      credentials: "same-origin", ...opts,
      headers: { Accept: "application/json", "Content-Type": "application/json", ...(opts.method && opts.method !== "GET" ? { "X-CSRFToken": csrf } : {}) },
    });
    const body = res.status === 204 ? null : await res.json().catch(() => ({}));
    if (!res.ok) throw new Error((body && body.detail) || `Request failed (${res.status})`);
    return body;
  }

  // -- drafts -------------------------------------------------------------------
  const draftTtl = () => (config ? config.draft_minutes : 0) * 60_000;
  function localDraft(id) {
    try {
      const raw = localStorage.getItem(DRAFT_PREFIX + id);
      if (!raw) return null;
      const draft = JSON.parse(raw);
      if (!draftTtl() || Date.now() - draft.at > draftTtl()) { localStorage.removeItem(DRAFT_PREFIX + id); return null; }
      return draft;
    } catch { return null; }
  }
  const formDraft = (form) => {
    const data = new FormData(form);
    return { hours: data.get("hours") ?? undefined, quality: data.get("quality") ?? undefined, notes: data.get("notes") || "" };
  };
  function keepLocal(id, draft) {
    try { localStorage.setItem(DRAFT_PREFIX + id, JSON.stringify({ ...draft, at: Date.now() })); } catch { /* storage off */ }
  }
  async function pushDraft(id, draft) {
    if (!draftTtl()) return;
    keepLocal(id, draft);
    try { await api(`review/passes/${id}/draft`, { method: "PUT", body: JSON.stringify(draft) }); } catch { /* kept locally */ }
  }
  // The newest of the server's copy (other devices) and this browser's.
  async function fetchDraft(id) {
    if (!draftTtl()) return null;
    const local = localDraft(id);
    let remote = null;
    try {
      const body = await api(`review/passes/${id}/draft`);
      if (body.draft) remote = { ...body.draft, at: Date.parse(body.draft.updated_at) };
    } catch { /* offline: use the local copy */ }
    if (remote && (!local || remote.at >= local.at)) return remote;
    return local;
  }
  const dropDraft = (id) => { try { localStorage.removeItem(DRAFT_PREFIX + id); } catch { /* ignore */ } };
  function sweepDrafts() {
    try {
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith(DRAFT_PREFIX)) localDraft(key.slice(DRAFT_PREFIX.length));
      }
    } catch { /* ignore */ }
  }
  const currentForm = () => $("decide");

  // -- claims ----------------------------------------------------------------------
  async function releaseHeld() {
    if (!held) return;
    const id = held; held = null;
    const form = currentForm();
    const draft = form && current && current.id === id && draftTtl() ? formDraft(form) : null;
    if (draft) keepLocal(id, draft);
    try { await api(`review/passes/${id}/release`, { method: "POST", body: JSON.stringify(draft ? { draft } : {}) }); } catch { /* expired or decided */ }
  }
  // Closing or reloading the tab gives the review back at once. keepalive lets
  // the request finish after the page is gone.
  window.addEventListener("pagehide", () => {
    if (!held) return;
    const form = currentForm();
    const draft = form && draftTtl() ? formDraft(form) : null;
    if (draft) keepLocal(held, draft);
    fetch(`/api/v1/review/passes/${held}/release`, {
      method: "POST", keepalive: true, credentials: "same-origin",
      headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
      body: JSON.stringify(draft ? { draft } : {}),
    });
    held = null;
  });

  function stages() {
    const nav = $("stages");
    const all = [{ key: "", label: "All" }, ...config.stages];
    nav.innerHTML = all.map((s) => `<button data-stage="${s.key}" class="${s.key === stage ? "on" : ""}">${esc(s.label)}</button>`).join("");
    nav.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { stage = b.dataset.stage; stages(); loadQueue(); }));
    if (config.events.length) {
      $("events").hidden = false;
      $("events").textContent = "Running now: " + config.events.map((e) => `${e.name} (ships ×${Number(e.ship_multiplier)}, reviews ×${Number(e.reviewer_multiplier)})`).join(", ");
    }
  }

  async function loadQueue() {
    const items = await api(`review/queue${stage ? `?stage=${stage}` : ""}`);
    const list = $("queue");
    if (!items.length) { list.innerHTML = '<li class="muted">Nothing waiting. Nice.</li>'; return; }
    list.innerHTML = items.map((p) => `
      <li class="item ${current && current.id === p.id ? "on" : ""}" data-id="${p.id}">
        <div><b>${esc(p.project.name)}</b></div>
        <small>${esc(p.stage_label)} · ${hours(p.project.total_seconds)} · ${esc(p.project.maker?.name)}</small>
        <div>${p.status === "claimed" && !p.claim_expired ? '<span class="pill mine">yours</span>' : ""}${p.flags.length ? `<span class="pill flag">${p.flags.length} flag${p.flags.length > 1 ? "s" : ""}</span>` : ""}${localDraft(p.id) ? '<span class="pill">draft</span>' : ""}</div>
      </li>`).join("");
    list.querySelectorAll(".item").forEach((li) => li.addEventListener("click", () => open(Number(li.dataset.id))));
  }

  async function open(id) {
    if (held && held !== id) await releaseHeld();
    current = await api(`review/passes/${id}`);
    render(await fetchDraft(id)); loadQueue();
  }

  function render(draftFound = null) {
    const p = current; const pr = p.project;
    const mine = p.status === "claimed" && p.reviewer && !p.claim_expired;
    held = mine ? p.id : (held === p.id ? null : held);
    const q = config.quality;
    const isPass = p.stage_kind !== "check";
    const earlier = p.history.filter((h) => h.status === "done" || h.status === "skipped" || h.round !== p.round);
    const upcoming = p.history.filter((h) => h.round === p.round && (h.status === "waiting" || h.status === "open" || h.status === "claimed"));
    const draft = mine ? draftFound : null;
    const logged = ((pr.total_seconds || 0) / 3600).toFixed(1);
    $("detail").innerHTML = `
      <span class="pill">${esc(p.stage_label)}</span><span class="pill">Round ${p.round}</span>
      <h3>${esc(pr.name)}</h3>
      <div class="muted">by ${esc(pr.maker?.name)}</div>
      <p>${esc(pr.description)}</p>
      <div class="links">${pr.repo_url ? `<a href="${esc(pr.repo_url)}" target="_blank" rel="noreferrer">Repository</a>` : ""}${pr.demo_url ? `<a href="${esc(pr.demo_url)}" target="_blank" rel="noreferrer">Demo</a>` : ""}</div>
      <div class="grid">
        <div class="stat">Logged<b>${hours(pr.total_seconds)}</b></div>
        <div class="stat">Check<b>${esc(pr.check_status)}</b></div>
        <div class="stat">Source files<b>${pr.source_files ?? "–"}</b></div>
        <div class="stat">Hackatime<b style="font-size:14px">${esc(pr.hackatime_projects.join(", "))}</b></div>
      </div>
      ${(pr.fields || []).length ? `<div class="grid">${pr.fields.map((f) => `<div class="stat">${esc(f.label)}<b style="font-size:14px">${f.value === null || f.value === undefined ? "–" : f.type === "url" ? `<a href="${esc(f.value)}" target="_blank" rel="noreferrer">${esc(f.value)}</a>` : f.type === "checkbox" ? (f.value ? "Yes" : "No") : esc(f.value)}</b></div>`).join("")}</div>` : ""}
      ${p.flags.length ? `<div class="flags"><b>Fraud flags</b><ul>${p.flags.map((f) => `<li>${esc(f.message)}</li>`).join("")}</ul></div>` : ""}
      ${upcoming.length ? `<p class="muted">Still to come: ${upcoming.map((h) => esc(h.stage_label)).join(", ")}</p>` : ""}
      ${earlier.length ? `<div class="history"><b>Earlier passes</b>${earlier.map((h) => `<div><small>Round ${h.round} · ${esc(h.stage_label)} · ${esc(h.decision || h.status)}${h.reviewer ? ` · ${esc(h.reviewer.name)}` : ""}${h.approved_seconds ? ` · ${hours(h.approved_seconds)}` : ""}${h.quality ? ` · ×${h.quality}` : ""}</small>${h.notes ? `<div>${esc(h.notes)}</div>` : ""}</div>`).join("")}</div>` : ""}
      ${mine ? `
      <form id="decide">
        <p class="muted">Yours until ${clock(p.claim_expires_at)}. Closing this tab hands it back.${draft ? ` Restored your unsaved review from ${clock(draft.at)}.` : ""}</p>
        ${isPass ? `<label>Approved hours<input name="hours" type="number" step="0.1" min="0.1" max="${logged}" value="${esc(draft?.hours || logged)}"></label>` : ""}
        ${isPass && q.enabled ? `<label>Quality score (×${q.min} to ×${q.max})<input name="quality" type="number" step="0.05" min="${q.min}" max="${q.max}" value="${esc(draft?.quality || q.default)}"></label>` : ""}
        <label>Notes for the participant and the next reviewer<textarea name="notes" rows="4">${esc(draft?.notes || "")}</textarea></label>
        <div class="row">
          <button class="act approve" data-d="approve">${isPass ? "Approve" : "Clear"}</button>
          ${isPass ? '<button class="act changes" data-d="changes">Request changes</button>' : ""}
          <button class="act reject" data-d="reject">Reject</button>
          <button class="act plain" type="button" id="release">Release</button>
        </div>
        ${config.reviewer_pay.enabled ? `<small class="muted">You earn ${config.reviewer_pay.per_review} per review${config.events.some((e) => Number(e.reviewer_multiplier) !== 1) ? ", event bonus included at payout" : ""}.</small>` : ""}
      </form>` : `<div class="row" style="margin-top:16px"><button class="act approve" id="claim" ${p.status === "done" ? "disabled" : ""}>Claim this review</button>${draftFound ? '<span class="muted">You have an unsaved draft for this one.</span>' : ""}</div>`}`;

    const claimBtn = $("claim");
    if (claimBtn) claimBtn.addEventListener("click", async () => {
      try {
        if (held && held !== p.id) await releaseHeld();
        current = await api(`review/passes/${p.id}/claim`, { method: "POST" });
        render(await fetchDraft(p.id)); loadQueue();
      } catch (e) { toast(e.message); }
    });
    const rel = $("release");
    if (rel) rel.addEventListener("click", async () => {
      try {
        held = null;
        const draft = draftTtl() ? formDraft($("decide")) : null;
        if (draft) keepLocal(p.id, draft);
        current = await api(`review/passes/${p.id}/release`, { method: "POST", body: JSON.stringify(draft ? { draft } : {}) });
        render(draft ? { ...draft, at: Date.now() } : null); loadQueue();
      } catch (e) { toast(e.message); }
    });
    const form = $("decide");
    if (!form) return;
    let saveTimer = null;
    form.addEventListener("input", () => {
      keepLocal(p.id, formDraft(form));
      clearTimeout(saveTimer); saveTimer = setTimeout(() => pushDraft(p.id, formDraft(form)), 800);
    });
    form.querySelectorAll("button[data-d]").forEach((b) => b.addEventListener("click", async (ev) => {
      ev.preventDefault();
      const data = new FormData(form);
      const body = { decision: b.dataset.d, notes: data.get("notes") || "" };
      if (data.get("hours")) body.approved_seconds = Math.round(Number(data.get("hours")) * 3600);
      if (data.get("quality")) body.quality = Number(data.get("quality"));
      try {
        await api(`review/passes/${p.id}/decide`, { method: "POST", body: JSON.stringify(body) });
        held = null; clearTimeout(saveTimer); dropDraft(p.id);
        toast("Decision saved.");
        current = null; $("detail").innerHTML = '<p class="muted">Pick a ship from the queue.</p>';
        loadQueue();
      } catch (e) { pushDraft(p.id, formDraft(form)); toast(e.message); }
    }));
  }

  (async () => {
    try {
      csrf = (await api("session")).csrf_token;
      config = await api("review/config");
      sweepDrafts();
      stages(); loadQueue();
    } catch (e) { $("queue").innerHTML = `<li class="muted">${esc(e.message)}</li>`; $("detail").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  })();
})();
