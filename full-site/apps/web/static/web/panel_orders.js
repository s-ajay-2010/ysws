const $ = s => document.querySelector(s);
const csrf = () => document.querySelector("meta[name=csrf-token]").content;
function toast(t, bad) {
  const e = $("#toast");
  e.textContent = t;
  e.classList.toggle("bad", !!bad);
  e.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (e.hidden = true), 3500);
}
async function post(url, body) {
  const r = await fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: Object.assign({ "X-CSRFToken": csrf() }, body ? { "Content-Type": "application/json" } : {}),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let d = {};
    try { d = await r.json(); } catch (e) {}
    let m = d.detail || "";
    if (!m) for (const k in d) { const v = d[k]; m = (Array.isArray(v) ? v[0] : v) + ""; break; }
    throw new Error(m || "That did not work.");
  }
}
async function act(button) {
  const verb = button.dataset.act;
  if (verb === "fulfill") return openFulfil(button);
  if (verb === "refund" && !confirm("Refund this order? The currency and stock go back.")) return;
  if (verb === "cancel" && !confirm("Cancel this order? The currency and stock go back.")) return;
  button.disabled = true;
  try {
    await post(button.dataset.url);
    location.reload();
  } catch (err) {
    toast(err.message, true);
    button.disabled = false;
  }
}
document.addEventListener("click", e => {
  const b = e.target.closest("button[data-act]");
  if (b && !b.disabled) act(b);
});

// Fulfil pop-up: HCB, or physical (from HQ or local). The fulfiller is always
// the signed-in admin, shown in the pop-up but not editable.
const md = $("#md"), form = $("#ff"), err = $("#ff-err"), physical = $("#ff-physical");
let fulfilUrl = "";
const picked = name => (form.querySelector(`input[name=${name}]:checked`) || {}).value || "";
function openFulfil(button) {
  fulfilUrl = button.dataset.url;
  form.reset();
  err.textContent = "";
  physical.hidden = true;
  $("#ff-what").textContent = button.dataset.what;
  md.classList.add("on");
}
form.addEventListener("change", () => { physical.hidden = picked("method") !== "physical"; });
md.addEventListener("click", e => { if (e.target === md) md.classList.remove("on"); });
document.addEventListener("keydown", e => { if (e.key === "Escape") md.classList.remove("on"); });
form.addEventListener("submit", async e => {
  e.preventDefault();
  const body = {
    method: picked("method"),
    physical_from: picked("physical_from"),
  };
  if (!body.method) { err.textContent = "Choose HCB or Physical."; return; }
  if (body.method === "physical" && !body.physical_from) { err.textContent = "Choose HQ or Local."; return; }
  if (body.method === "hcb") body.physical_from = "";
  const save = form.querySelector("button[type=submit]");
  save.disabled = true;
  try {
    await post(fulfilUrl, body);
    location.reload();
  } catch (x) {
    err.textContent = x.message;
    save.disabled = false;
  }
});

// Filters: picking a state applies it straight away (no need to press Filter).
const filters = document.getElementById("order-filters");
if (filters) {
  filters.elements.state.addEventListener("change", () => filters.requestSubmit());
}
