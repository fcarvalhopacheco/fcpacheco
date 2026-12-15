// The corrected variable and comparison in the article supply the two CF names.
(() => {
  const lab = document.querySelector("#metadata-lab");
  const controls = lab.querySelector("[data-interactive]");
  const reported = lab.querySelector("[data-reported]").dataset.reported;
  const names = new Map([...lab.querySelectorAll("[data-name]")].map(
    node => [node.dataset.name, node.textContent]
  ));
  function check() {
    const name = controls.querySelector('input[name="dop-name"]:checked').value;
    const units = controls.querySelector('input[name="dop-units"]:checked').value;
    const compatible = name === units;
    const faithful = compatible && name === reported;
    let reason;
    if (faithful) {
      reason = "Both fields describe an amount per kilogram. The number can stay the same.";
    } else if (compatible) {
      reason = "Both fields say per cubic metre. You would need a density and a converted value to report this quantity. Restore both fields to a mass basis.";
    } else if (units === reported) {
      reason = "The units agree with the lab. Change the standard name to the one for an amount per unit mass.";
    } else {
      reason = "The name agrees with the lab. Restore the units to micromoles per kilogram.";
    }
    controls.querySelector('[data-result="name"]').textContent = names.get(name);
    controls.querySelector('[data-result="compatible"]').textContent = compatible ? "Yes" : "No";
    controls.querySelector('[data-result="faithful"]').textContent = faithful ? "Yes" : "No";
    controls.querySelector('[data-result="reason"]').textContent = reason;
  }
  controls.addEventListener("change", check);
  check();
  controls.hidden = false;
  lab.querySelector("details").open = false;
})();
