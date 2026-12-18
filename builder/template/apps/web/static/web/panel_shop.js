// Shop items panel: create and edit items in the same pop-up as the project editor.
const $ = (s) => document.querySelector(s);
const md = $("#md");
const form = md.querySelector("form");
const field = (name) => form.elements[name];
const err = $("#merr");
const cover = $("#cv");
const coverText = cover.querySelector("span");
const coverImg = cover.querySelector("img");
const removeRow = form.querySelector(".rm");

function showPicture(src, label) {
  coverText.textContent = label;
  coverImg.hidden = !src;
  if (src) coverImg.src = src;
  else coverImg.removeAttribute("src");
}

function open_(card) {
  const d = card ? card.dataset : {};
  form.reset();
  err.textContent = "";
  field("item_id").value = card ? d.id : "";
  field("name").value = d.n || "";
  field("description").value = d.s || "";
  field("price").value = card ? d.p : "1";
  field("stock").value = card ? d.st : "0";
  field("stock_was").value = card ? d.st : "";
  field("is_active").checked = card ? !!d.a : true;
  removeRow.hidden = !d.img;
  showPicture(d.img || "", d.img ? "Replace picture" : "Upload picture");
  md.classList.add("on");
  field("name").focus();
}

function close_() {
  md.classList.remove("on");
}

// "+ New item" is the big card when the shop is empty, else a small button above the grid.
$("#newi").addEventListener("click", () => open_(null));
$("#pg").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-act=edit]");
  if (button) open_(button.closest(".pj"));
});
md.addEventListener("click", (event) => {
  if (event.target === md) close_(); // click outside the card
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && md.classList.contains("on")) close_();
});

// Show a chosen picture straight away, before saving. A data: URL keeps this
// inside the CSP (img-src 'self' data:).
field("image").addEventListener("change", () => {
  const file = field("image").files[0];
  if (!file) return;
  if (!file.type.startsWith("image/")) {
    err.textContent = "Pick a PNG, JPEG, GIF or WebP picture.";
    return;
  }
  err.textContent = "";
  const reader = new FileReader();
  reader.onload = () => showPicture(reader.result, file.name);
  reader.readAsDataURL(file);
  field("image-clear").checked = false;
});
field("image-clear").addEventListener("change", () => {
  if (field("image-clear").checked) {
    field("image").value = "";
    showPicture("", "Picture will be removed");
  }
});

form.addEventListener("submit", (event) => {
  const whole = (v) => /^\d+$/.test(v.trim());
  let problem = "";
  if (!field("name").value.trim()) problem = "Name is required.";
  else if (!whole(field("price").value)) problem = "Price must be a whole number.";
  else if (!whole(field("stock").value)) problem = "Stock must be a whole number.";
  if (problem) {
    event.preventDefault();
    err.textContent = problem;
  }
});

// Ask before deleting an item.
document.querySelectorAll("form.item-del").forEach((del) => {
  del.addEventListener("submit", (event) => {
    if (!window.confirm(`Delete "${del.dataset.name}"? This can't be undone.`)) {
      event.preventDefault();
    }
  });
});
