// Users panel: edit an account in a pop-up styled like the project editor.
const md = document.getElementById("ud");
const form = md.querySelector("form");
const err = document.getElementById("ud-err");
const field = (name) => form.elements[name];
const selfId = md.dataset.self;
// Controls you can't change on your own account (the server refuses them too).
const LOCKED = ["role", "is_banned", "is_active", "is_staff", "is_superuser"];

function sync() {
  // The ban reason only matters when banned; the balance reason only when it moves.
  form.querySelector(".ud-ban").hidden = !field("is_banned").checked;
  form.querySelector(".ud-why").hidden = field("balance").value === field("balance_was").value;
}

function open_(button) {
  const d = button.dataset;
  form.reset();
  err.textContent = "";
  field("user_id").value = d.id;
  field("display_name").value = d.name;
  field("email").value = d.email;
  field("slack_id").value = d.slack;
  field("role").value = d.role;
  field("is_reviewer").checked = !!d.reviewer;
  field("is_eligible").checked = !!d.eligible;
  field("is_active").checked = !!d.active;
  field("is_banned").checked = !!d.banned;
  field("banned_reason").value = d.banReason;
  field("verification_status").value = d.vstatus;
  field("address_street").value = d.street;
  field("address_city").value = d.city;
  field("address_region").value = d.region;
  field("address_postal_code").value = d.postal;
  field("address_country").value = d.country;
  // Only rendered for superusers.
  if (field("is_staff")) field("is_staff").checked = !!d.staff;
  if (field("is_superuser")) field("is_superuser").checked = !!d.super;
  field("balance").value = d.balance;
  field("balance_was").value = d.balance;
  const who = document.getElementById("ud-who");
  who.textContent = `User #${d.id}`;
  const hca = document.createElement("small");
  hca.textContent = `HCA ${d.hca}`;
  who.append(hca);
  // Lockout protection, mirrored from the server: no self role change, ban or disable.
  const isSelf = d.id === selfId;
  LOCKED.forEach((n) => field(n) && (field(n).disabled = isSelf));
  sync();
  md.hidden = false;
  field("display_name").focus();
}

function close_() {
  md.hidden = true;
}

form.addEventListener("input", sync);
form.addEventListener("submit", (event) => {
  // Same checks the server makes, shown inline like the project editor does.
  let problem = "";
  if (field("is_banned").checked && !field("banned_reason").value.trim()) {
    problem = "A ban needs a reason.";
  } else if (!/^-?\d+$/.test(field("balance").value.trim())) {
    problem = "The balance must be a whole number.";
  } else if (
    field("balance").value.trim() !== field("balance_was").value &&
    !field("balance_reason").value.trim()
  ) {
    problem = "Say why the balance is changing.";
  } else if (field("email").value && !field("email").checkValidity()) {
    problem = "That email address doesn't look right.";
  }
  if (problem) {
    event.preventDefault();
    err.textContent = problem;
    return;
  }
  // Disabled controls are not posted; re-enable so the unchanged values go too.
  LOCKED.forEach((n) => field(n) && (field(n).disabled = false));
});
md.addEventListener("click", (event) => {
  if (event.target === md) close_(); // click outside the card
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !md.hidden) close_();
});
document.querySelectorAll("button.user-edit").forEach((button) => {
  button.addEventListener("click", () => open_(button));
});
