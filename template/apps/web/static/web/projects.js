const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const csrf = () => document.querySelector("meta[name=csrf-token]").content;
function toast(t, bad) { const e = $("#toast"); e.textContent = t; e.classList.toggle("bad", !!bad); e.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => e.hidden = true, 3500) }
async function api(url, method, body, extra) {
    const r = await fetch(url, { method, credentials: "same-origin", headers: Object.assign({ "Content-Type": "application/json", "X-CSRFToken": csrf() }, extra || {}), body: body ? JSON.stringify(body) : undefined }); let d = {}; try { d = await r.json() } catch (e) { }
    if (!r.ok) { let m = d.detail || ""; if (!m) for (const k in d) { const v = d[k]; m = (Array.isArray(v) ? v[0] : v) + ""; break } throw new Error(m || "Something went wrong") } return d
}
let cur = null, coverFile = null, createdUrl = null;
const md = $("#md"), err = $("#merr");
function open_(p) {
    cur = p; coverFile = null; createdUrl = null; err.textContent = ""; $("#cv input").value = ""; $("#cv").firstChild.textContent = p && p.querySelector(".img img") ? "Replace cover image" : "Upload cover image";
    $("#mn").value = p ? p.dataset.n : ""; $("#mdsc").value = p ? p.dataset.s : ""; $("#mr").value = p ? p.dataset.r : ""; $("#mdm").value = p ? p.dataset.d : ""; md.classList.add("on")
}
// "+ New project" is the big card when there are no projects, else a small button above the grid.
$("#newp").addEventListener("click", () => open_(null));
$("#pg").addEventListener("click", e => {
    if (e.target.closest("#newp")) return;
    const b = e.target.closest("button[data-act]"); if (!b) return; const p = b.closest(".pj");
    if (b.dataset.act === "edit") open_(p); else location.href = p.dataset.ship
});
md.addEventListener("click", e => { if (e.target === md) md.classList.remove("on") });
$("#cv input").addEventListener("change", e => {
    const f = e.target.files[0]; if (!f) return;
    if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) { err.textContent = "Pick a PNG, JPEG, GIF or WebP picture."; e.target.value = ""; return }
    err.textContent = ""; coverFile = f; $("#cv").firstChild.textContent = f.name;
    if (cur) { const r = new FileReader(); r.onload = () => { const box = cur.querySelector(".img"); let img = box.querySelector("img"); if (!img) { img = document.createElement("img"); img.alt = ""; box.replaceChildren(img) } img.src = r.result }; r.readAsDataURL(f) }
});
// The cover is a file, so it goes to its own multipart endpoint after the JSON save.
async function uploadCover(projectUrl) {
    const fd = new FormData(); fd.append("cover", coverFile);
    const r = await fetch(projectUrl + "cover/", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() }, body: fd });
    if (!r.ok) { let d = {}; try { d = await r.json() } catch (e) { } throw new Error(d.detail || "The cover image could not be saved.") }
}
$("#sv").addEventListener("click", async () => {
    const body = { name: $("#mn").value.trim(), description: $("#mdsc").value, repo_url: $("#mr").value.trim(), demo_url: $("#mdm").value.trim() };
    if (!body.name) { err.textContent = "Name is required."; return }
    const sv = $("#sv"); sv.disabled = true;
    try {
        // A retry after a failed cover upload updates the project just created, not a second one.
        let url = cur ? cur.dataset.url : createdUrl;
        if (url) await api(url, "PATCH", body);
        else { const saved = await api($("#newp").dataset.url, "POST", body); url = createdUrl = $("#newp").dataset.url + saved.id + "/" }
        if (coverFile) await uploadCover(url);
        location.reload()
    } catch (x) { err.textContent = x.message; sv.disabled = false }
});
