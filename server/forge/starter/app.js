// Starter participant site from the YSWS Builder. Plain JS, no build step:
// edit freely, or replace it with your own frontend on the same API.
// Settings live in index.html (#site-config); program data comes from the API.
(() => {
  const config = JSON.parse(document.getElementById("site-config").textContent);
  let session = null;
  let csrf = "";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const hours = (s) => `${((s || 0) / 3600).toFixed(1)} h`;
  const toast = (text) => { const t = $("toast"); t.textContent = text; t.hidden = false; setTimeout(() => (t.hidden = true), 3500); };

  async function api(path, opts = {}) {
    const res = await fetch(`/api/v1/${path}`, {
      credentials: "same-origin", ...opts,
      headers: { Accept: "application/json", ...(opts.body ? { "Content-Type": "application/json" } : {}), ...(opts.method && opts.method !== "GET" ? { "X-CSRFToken": csrf } : {}), ...(opts.headers || {}) },
    });
    const body = res.status === 204 ? null : await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error((body && body.detail) || "That didn't work. Try again.");
      err.body = body || {};
      throw err;
    }
    return body;
  }
  const list = (body) => (Array.isArray(body) ? body : body.results || []);

  // -- chrome ------------------------------------------------------------------
  function chrome() {
    const p = session.program;
    document.documentElement.style.setProperty("--accent", config.accent);
    document.documentElement.dataset.theme = config.theme === "auto" ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light") : config.theme;
    document.title = p.name;
    $("logo").textContent = config.logo || p.name.slice(0, 1);
    $("brand-name").textContent = p.name;
    const links = session.user ? [["#/", "Projects"], ...(config.sections.shop && session.shop_open ? [["#/shop", "Shop"]] : []), ...(config.sections.wallet ? [["#/wallet", "Wallet"]] : [])] : [];
    $("nav").innerHTML = links.map(([h, t]) => `<a href="${h}" class="${location.hash.split("/")[1] === h.split("/")[1] ? "on" : ""}">${t}</a>`).join("");
    $("who").innerHTML = session.user
      ? `<span class="pill">${session.user.balance.toLocaleString()} ${esc(p.currency_symbol)}</span><span>${esc(session.user.display_name)}</span><button class="btn ghost small" id="out">Sign out</button>`
      : `<a class="btn small" href="/api/v1/auth/login?next=/app/">Sign in</a>`;
    if ($("out")) $("out").onclick = async () => { await api("auth/logout", { method: "POST" }).catch(() => {}); location.hash = "#/"; boot(); };
    $("foot").innerHTML = `${esc(p.name)} is a Hack Club You Ship, We Ship program.${p.slack_channel ? ` Questions? Ask in ${esc(p.slack_channel)}.` : ""}`;
  }

  function rulesList() {
    const r = session.rules;
    const items = [];
    if (r.lang_required.length && r.lang_min_ratio > 0) items.push(`At least ${Math.round(r.lang_min_ratio * 100)}% of your code is ${esc(r.lang_required.join(" or "))}.`);
    if (r.lang_capped.length && r.lang_capped_max_ratio < 1) items.push(`At most ${Math.round(r.lang_capped_max_ratio * 100)}% ${esc(r.lang_capped.join(" / "))}.`);
    if (r.min_source_files > 0) items.push(`At least ${r.min_source_files} ${esc(r.source_extensions.join(" / "))} files.`);
    if (r.min_ship_hours > 0) items.push(`At least ${r.min_ship_hours} hours in Hackatime.`);
    if (r.require_verification) items.push("Your Hack Club account is verified.");
    items.push(`Approved hours pay ${r.currency_per_hour} ${esc(session.program.currency_symbol)} each${r.max_hours_per_project ? `, up to ${r.max_hours_per_project} hours a project` : ""}.`);
    return `<ul class="rules">${items.map((i) => `<li>${i}</li>`).join("")}</ul>`;
  }

  // -- pages -------------------------------------------------------------------
  function landing() {
    const p = session.program;
    const [first, ...rest] = (config.hero_title || `Build something. We'll ship you rewards.`).split("|");
    $("main").innerHTML = `
      <section class="hero">
        <p class="pill">${esc(p.name)}</p>
        <h1>${esc(first)}${rest.length ? `<br><em>${esc(rest.join(" "))}</em>` : ""}</h1>
        <p>${esc(config.hero_text || p.tagline)}</p>
        <div class="row"><a class="btn" href="/api/v1/auth/login?next=/app/">Sign in with Hack Club</a></div>
      </section>
      ${config.sections.rules ? `<div class="card"><h2 style="margin-top:0">How it works</h2>${rulesList()}</div>` : ""}`;
  }

  async function dashboard() {
    const projects = list(await api("projects/"));
    $("main").innerHTML = `
      <div class="row" style="justify-content:space-between"><h2>Your projects</h2><a class="btn" href="#/new">New project</a></div>
      ${session.user.hackatime_connected ? "" : `<div class="card" style="margin-bottom:14px"><b>Connect Hackatime</b><p class="muted">Your hours come from Hackatime.</p><a class="btn small" href="/api/v1/hackatime/connect?next=/app/">Connect</a></div>`}
      ${projects.length ? `<div class="grid">${projects.map((p) => `
        <a class="card" href="#/project/${p.id}" style="text-decoration:none;color:inherit">
          <span class="pill">${esc(p.state.replace("_", " "))}</span>
          <h3>${esc(p.name)}</h3><p class="muted">${hours(p.total_seconds)} logged</p></a>`).join("")}</div>`
        : `<div class="card muted">No projects yet. Start one, even if it's just an idea.</div>`}
      ${config.sections.rules ? `<h2>The rules</h2><div class="card">${rulesList()}</div>` : ""}`;
  }

  function fieldInput(f, value) {
    const name = `extra.${f.key}`;
    const help = f.help ? `<small>${esc(f.help)}</small>` : "";
    const req = f.required ? " *" : "";
    if (f.type === "checkbox") return `<label class="check"><input type="checkbox" name="${name}" ${value ? "checked" : ""}> ${esc(f.label)}${req}</label>`;
    if (f.type === "select") return `<label>${esc(f.label)}${req}${help}<select name="${name}"><option value="">Choose…</option>${f.options.map((o) => `<option ${o === value ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`;
    if (f.type === "long_text") return `<label>${esc(f.label)}${req}${help}<textarea name="${name}" rows="4">${esc(value)}</textarea></label>`;
    const type = f.type === "number" ? "number" : f.type === "url" ? "url" : "text";
    return `<label>${esc(f.label)}${req}${help}<input type="${type}" name="${name}" value="${esc(value)}"></label>`;
  }

  function readForm(form) {
    const data = { extra: {} };
    for (const el of form.elements) {
      if (!el.name) continue;
      if (el.name.startsWith("extra.")) {
        const f = session.rules.ship_fields.find((x) => x.key === el.name.slice(6));
        data.extra[f.key] = f.type === "checkbox" ? el.checked : f.type === "number" ? (el.value === "" ? null : Number(el.value)) : el.value;
      } else data[el.name] = el.value;
    }
    return data;
  }

  function showErrors(form, body) {
    form.querySelectorAll(".err").forEach((e) => e.remove());
    const errors = { ...body, ...(body.extra || {}) };
    for (const [key, msg] of Object.entries(errors)) {
      const el = form.querySelector(`[name="${key}"],[name="extra.${key}"]`);
      if (el && msg) el.closest("label").insertAdjacentHTML("beforeend", `<span class="err">${esc(Array.isArray(msg) ? msg[0] : msg)}</span>`);
    }
  }

  function projectForm(p) {
    return `
      <label>Project name<input name="name" value="${esc(p?.name)}" required></label>
      <label>What is it?<textarea name="description" rows="3">${esc(p?.description)}</textarea></label>
      <label>GitHub repository<input type="url" name="repo_url" value="${esc(p?.repo_url)}" placeholder="https://github.com/you/project"></label>
      <label>Demo link<input type="url" name="demo_url" value="${esc(p?.demo_url)}"></label>
      ${session.rules.ship_fields.map((f) => fieldInput(f, p?.extra?.[f.key])).join("")}`;
  }

  function newProject() {
    $("main").innerHTML = `<h2>New project</h2><form class="card" id="f">${projectForm(null)}<button class="btn">Create</button></form>`;
    $("f").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const p = await api("projects/", { method: "POST", body: JSON.stringify(readForm(e.target)) });
        location.hash = `#/project/${p.id}`;
      } catch (err) { showErrors(e.target, err.body); toast(err.message); }
    };
  }

  async function project(id) {
    const p = await api(`projects/${id}/`);
    const editable = ["draft", "needs_checkpoint", "rejected"].includes(p.state);
    let picker = "";
    if (editable && session.user.hackatime_connected) {
      const hp = await api("hackatime/projects").catch(() => []);
      picker = `<div class="card" style="margin-top:14px"><b>Hackatime projects</b><p class="muted">Which of your Hackatime projects count towards this one?</p>
        <form id="hp">${hp.map((h) => `<label class="check"><input type="checkbox" value="${esc(h.name)}" ${p.hackatime_projects.includes(h.name) ? "checked" : ""}> ${esc(h.name)} <span class="muted">${hours(h.total_seconds)}</span></label>`).join("") || `<p class="muted">Nothing tracked yet.</p>`}
        <button class="btn small ghost">Save</button></form></div>`;
    }
    $("main").innerHTML = `
      <p><a href="#/">← Projects</a></p>
      <div class="row" style="justify-content:space-between"><h2>${esc(p.name)} <span class="pill">${esc(p.state.replace("_", " "))}</span></h2>
        ${editable ? `<div class="row"><button class="btn ghost" id="check">Run checks</button><button class="btn" id="ship">Ship it</button></div>` : ""}</div>
      ${p.reviewer_notes ? `<div class="card" style="margin-bottom:14px"><b>Reviewer notes</b><p>${esc(p.reviewer_notes)}</p></div>` : ""}
      ${p.check_reasons?.length ? `<div class="card" style="margin-bottom:14px"><b>Checks</b><ul>${p.check_reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>` : ""}
      ${editable ? `<form class="card" id="f">${projectForm(p)}<button class="btn ghost">Save</button></form>` : `<div class="card"><p>${esc(p.description)}</p><p class="muted">${hours(p.total_seconds)} logged</p></div>`}
      ${picker}`;
    const f = $("f");
    if (f) f.onsubmit = async (e) => {
      e.preventDefault();
      try { await api(`projects/${id}/`, { method: "PATCH", body: JSON.stringify(readForm(f)) }); toast("Saved."); } catch (err) { showErrors(f, err.body); toast(err.message); }
    };
    const hpf = $("hp");
    if (hpf) hpf.onsubmit = async (e) => {
      e.preventDefault();
      const names = [...hpf.querySelectorAll("input:checked")].map((i) => i.value);
      try { await api(`projects/${id}/hackatime/`, { method: "PUT", body: JSON.stringify({ names }) }); toast("Saved."); } catch (err) { toast(err.message); }
    };
    if ($("check")) $("check").onclick = async () => {
      try { const r = await api(`projects/${id}/check/`, { method: "POST" }); toast(r.status === "pass" ? "All checks pass." : r.reasons.join(" ")); project(id); } catch (err) { toast(err.message); }
    };
    if ($("ship")) $("ship").onclick = async () => {
      if (!confirm("Ship it for review? You can't edit it while it's in review.")) return;
      try {
        await api(`projects/${id}/ship/`, { method: "POST" });
        toast("Shipped! Reviewers will take a look.");
        project(id);
      } catch (err) {
        const missing = err.body.fields ? ` Missing: ${err.body.fields.map((x) => x.replace("extra.", "")).join(", ")}.` : "";
        toast(err.message + missing);
      }
    };
  }

  async function shop() {
    const items = list(await api("shop/items/")).filter((i) => i.is_active !== false);
    const sym = esc(session.program.currency_symbol);
    $("main").innerHTML = `<h2>Shop</h2><div class="grid">${items.map((i) => `
      <div class="card">${i.image ? `<img src="${esc(i.image)}" alt="" style="width:100%;border-radius:12px">` : ""}
        <h3>${esc(i.name)}</h3><p class="muted">${esc(i.description)}</p>
        <div class="row" style="justify-content:space-between"><b>${i.price.toLocaleString()} ${sym}</b>
        <button class="btn small" data-id="${i.id}" ${i.stock < 1 || session.user.balance < i.price ? "disabled" : ""}>${i.stock < 1 ? "Sold out" : "Buy"}</button></div></div>`).join("") || `<p class="muted">Nothing here yet.</p>`}</div>`;
    $("main").querySelectorAll("button[data-id]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Buy this?")) return;
      try {
        await api("shop/orders/", { method: "POST", body: JSON.stringify({ item_id: Number(b.dataset.id), quantity: 1 }), headers: { "Idempotency-Key": crypto.randomUUID() } });
        toast("Ordered!"); await refresh(); route();
      } catch (err) { toast(err.message); }
    }));
  }

  async function wallet() {
    const rows = list(await api("ledger/"));
    const sym = esc(session.program.currency_symbol);
    $("main").innerHTML = `<h2>Wallet</h2><div class="card"><p>Balance: <b>${session.user.balance.toLocaleString()} ${sym}</b></p><table>${rows.map((r) => `
      <tr><td>${esc(r.reason || r.kind)}</td><td class="muted">${new Date(r.created_at).toLocaleDateString()}</td><td style="text-align:right" class="${r.amount > 0 ? "ok" : ""}">${r.amount > 0 ? "+" : ""}${r.amount} ${sym}</td></tr>`).join("") || `<tr><td class="muted">Nothing yet.</td></tr>`}</table></div>`;
  }

  // -- routing -----------------------------------------------------------------
  async function route() {
    chrome();
    const [, page, id] = location.hash.split("/");
    try {
      if (!session.user) return landing();
      if (page === "new") return newProject();
      if (page === "project" && id) return await project(id);
      if (page === "shop" && config.sections.shop) return await shop();
      if (page === "wallet" && config.sections.wallet) return await wallet();
      return await dashboard();
    } catch (err) { $("main").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
  }

  async function refresh() {
    session = await api("session");
    csrf = session.csrf_token;
  }

  async function boot() {
    try { await refresh(); } catch (err) { $("main").innerHTML = `<p class="err">The server isn't answering.</p>`; return; }
    for (const m of session.messages || []) toast(m.text);
    route();
  }

  addEventListener("hashchange", route);
  boot();
})();
