// Ship details step: filter the Hackatime project list as you type.
const search = document.getElementById("ht-search");
const items = [...document.querySelectorAll("#ht-list li")];
const none = document.getElementById("ht-none");
if (search) {
  search.addEventListener("input", () => {
    const query = search.value.trim().toLowerCase();
    let shown = 0;
    items.forEach((item) => {
      // Ticked projects stay visible so a search never hides what is picked.
      const match = !query || item.dataset.name.includes(query) || item.querySelector("input").checked;
      item.hidden = !match;
      if (match) shown += 1;
    });
    none.hidden = shown > 0;
  });
  // Enter in the search box filters; it must not submit the form.
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") event.preventDefault();
  });
}
