// Keep every cruise accessible in the published HTML, even without JavaScript.
(() => {
  const form = document.getElementById("cruise-filter");
  const rows = [...document.querySelectorAll("#tbl-hot-cruises tbody tr")];
  const trips = rows.flatMap(row => [...row.querySelectorAll(".sailing")]);
  if (!form || !trips.length) return;

  const fields = ["year", "vessel", "role"];
  for (const key of fields) {
    const values = [...new Set(trips.map(trip => trip.dataset[key]))].sort();
    if (key === "year") values.reverse();
    for (const name of values) form.elements[key].add(new Option(name, name));
  }
  const update = () => {
    let count = 0;
    for (const trip of trips) {
      const visible = fields.every(key => {
        const value = form.elements[key].value;
        return !value || value === trip.dataset[key];
      });
      trip.classList.toggle("d-inline-block", visible);
      trip.hidden = !visible;
      if (visible) count++;
    }
    for (const row of rows) row.hidden = !row.querySelector(".sailing:not([hidden])");
    form.querySelector("output").textContent = count
      ? `${count} of ${trips.length} cruises`
      : "No cruises match. Try a different vessel, year or role.";
  };
  form.addEventListener("change", update);
  form.addEventListener("reset", () => requestAnimationFrame(update));
  form.hidden = false;
  update();
})();
