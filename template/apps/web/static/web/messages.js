// Close (x) buttons on the saved / error banners.
document.addEventListener("click", (event) => {
  const button = event.target.closest(".msg-x");
  if (!button) return;
  const list = button.closest(".msgs");
  button.closest(".msg").remove();
  if (list && !list.querySelector(".msg")) list.remove();
});
