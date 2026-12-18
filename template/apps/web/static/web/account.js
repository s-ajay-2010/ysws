// Account menu: the avatar in the top-right corner opens Settings / Admin / Logout.
const btn = document.getElementById("acct-btn");
const menu = document.getElementById("acct-menu");
if (btn && menu) {
  const setOpen = (open) => {
    menu.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) menu.querySelector("[role=menuitem]")?.focus();
  };
  btn.addEventListener("click", (event) => {
    event.stopPropagation();
    setOpen(menu.hidden);
  });
  document.addEventListener("click", (event) => {
    if (!menu.hidden && !menu.contains(event.target)) setOpen(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !menu.hidden) {
      setOpen(false);
      btn.focus();
    }
  });
}

// Profile picture (from Cachet): if it can't load, drop it and keep the gradient circle.
document.querySelectorAll(".av-img").forEach((img) => {
  img.addEventListener("error", () => img.remove());
});
