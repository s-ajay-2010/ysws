// Your orders: picking a state in the dropdown filters straight away.
// (A new file name, so browsers don't keep serving the old orders.js.)
const filters = document.getElementById("order-filters");
if (filters) {
  filters.elements.state.addEventListener("change", () => {
    if (filters.requestSubmit) filters.requestSubmit();
    else filters.submit();
  });
}
