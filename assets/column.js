// Values and plot positions are computed once, in column.py.
(() => {
  const cast = document.querySelector(".cast");
  if (!cast) return;
  const plot = cast.querySelector(".cast-plot");
  const controls = cast.querySelector("fieldset");
  const output = cast.querySelector(".cast-output");
  const levels = [...controls.querySelectorAll("input")];
  function update() {
    const selected = levels.find(el => el.checked);
    const {temp, salt, note, y, x1, x2} = selected.dataset;
    plot.style.setProperty("--cast-y", y);
    plot.style.setProperty("--cast-t", x1);
    plot.style.setProperty("--cast-s", x2);
    output.querySelector("[data-depth]").textContent = selected.value;
    output.querySelector("[data-temp]").textContent = temp;
    output.querySelector("[data-salt]").textContent = salt;
    output.querySelector("[data-note]").textContent = note;
  }
  controls.addEventListener("change", update);
  plot.addEventListener("click", event => {
    const rect = plot.querySelector("svg").getBoundingClientRect();
    const y = 100 * (event.clientY - rect.top) / rect.height;
    const distance = el => Math.abs(parseFloat(el.dataset.y) - y);
    const level = levels.reduce((a,b) => distance(a) < distance(b) ? a : b);
    level.checked = true;
    update();
  });
  update();
  controls.hidden = false;
  plot.querySelector(".cast-indicator").hidden = false;
  plot.querySelector(".cast-cable").hidden = false;
  cast.classList.add("cast-live");
})();
