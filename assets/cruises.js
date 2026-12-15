// The HTML contains the complete roster and verified links. No ship tracks are inferred.
(() => {
  const form = document.getElementById("cruise-filter");
  const trips = [...document.querySelectorAll("#tbl-hot-cruises .sailing")];
  if (!form || !trips.length) return;
  const fields = [...form.querySelectorAll("select")].map(select => select.name);
  const years = [...document.querySelectorAll(".sea-years li")];
  const normalize = text => text.normalize("NFD").toLowerCase()
    .replace(/[\p{M}ʻ’']/gu, "").replace(/[-\s]+/g, " ").trim();
  const index = new Map(trips.map(trip => [trip, normalize(
    [...trip.cells].map(cell => cell.textContent).join(" ") + " " + trip.dataset.vessel
  )]));
  for (const key of fields) {
    const values = [...new Set(trips.map(trip => trip.dataset[key]))].sort();
    if (key === "year") values.reverse();
    for (const name of values) form.elements[key].add(new Option(name, name));
  }
  const update = () => {
    const counts = new Map(years.map(row => [row.dataset.year, [0, 0]]));
    const terms = normalize(form.elements.query.value).split(" ");
    let total = 0, leaders = 0;
    for (const trip of trips) {
      trip.hidden = fields.some(key => form.elements[key].value &&
        form.elements[key].value !== trip.dataset[key]) ||
        !terms.every(term => index.get(trip).includes(term));
      if (trip.hidden) continue;
      const pair = counts.get(trip.dataset.year);
      total++;
      pair[0]++;
      if (trip.dataset.role === "Chief scientist") {
        leaders++;
        pair[1]++;
      }
    }
    for (const row of years) {
      const [count, chief] = counts.get(row.dataset.year);
      row.querySelector("meter").value = count;
      row.querySelector(".year-value").textContent = count + " (" + chief + ")";
    }
    form.querySelector("output").textContent = total
      ? total + " of " + trips.length + " cruises · " + leaders + " as chief scientist"
      : "No cruises match. Clear filters to see all sailings.";
  };
  const openCruise = () => {
    const trip = document.getElementById(location.hash.slice(1));
    if (!trip?.matches(".sailing")) return;
    if (trip.hidden) { form.reset(); update(); }
    trip.querySelector("details").open = true;
    trip.scrollIntoView();
  };
  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  form.addEventListener("reset", () => requestAnimationFrame(update));
  window.addEventListener("hashchange", openCruise);
  window.addEventListener("pageshow", () => { update(); openCruise(); });
  form.hidden = false;
  update();
})();
