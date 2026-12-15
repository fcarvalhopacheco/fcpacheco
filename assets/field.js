// Native controls are the keyboard and touch equivalents of the SVG targets.
(() => {
  "use strict";
  const setup = (scope, render) => {
    const select = scope.querySelector("select");
    const buttons = scope.querySelectorAll("[data-step]");
    const marks = scope.querySelectorAll("[data-select]");
    function update() {
      const current = select.selectedOptions[0];
      buttons.forEach(b => {
        const next = select.selectedIndex + Number(b.dataset.step);
        b.setAttribute("aria-disabled", String(next < 0 || next >= select.options.length));
      });
      marks.forEach(m => m.classList.toggle("is-picked", m.dataset.select === current.value));
      render(current);
    }
    buttons.forEach(b => b.addEventListener("click", () => {
      if (b.getAttribute("aria-disabled") === "true") return;
      select.selectedIndex += Number(b.dataset.step);
      update();
    }));
    marks.forEach(m => m.addEventListener("click", () => {
      select.value = m.dataset.select;
      update();
    }));
    select.addEventListener("change", update);
    update();
    scope.classList.add("can-select");
    scope.querySelector(".wh-controls").hidden = false;
  };

  document.querySelectorAll("[data-mooring]").forEach(scope => {
    setup(scope, choice => {
      const {kind, y} = choice.dataset;
      const cursor = scope.querySelector(".depth-pin");
      cursor.style.display = Number(y) < 0 ? "none" : "";
      cursor.setAttribute("transform", "translate(0 " + y + ")");
      scope.querySelectorAll("[data-instrument]").forEach(g => {
        g.style.display = g.dataset.instrument === kind ? "inline" : "none";
      });
      scope.querySelectorAll("[data-read]").forEach(output => {
        output.textContent = choice.dataset[output.dataset.read];
      });
    });
  });

  document.querySelectorAll("[data-salinity]").forEach(scope => {
    const sketch = scope.querySelector(".salt-view svg");
    const steps = scope.querySelector(".salt-steps");
    const pair = scope.querySelector(".salt-pair");
    const [bottle, ctd] = pair.querySelectorAll("input");
    const result = pair.querySelector("output");
    const buttons = steps.querySelectorAll("button");
    function display(stage) {
      const comparing = stage === "compare";
      buttons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.part === stage)));
      scope.querySelectorAll("[data-explain]").forEach(n => {
        n.hidden = n.dataset.explain !== stage;
      });
      sketch.querySelectorAll("[data-focus]").forEach(mark => {
        mark.classList.toggle("muted", !comparing && mark.dataset.focus !== stage);
      });
      pair.hidden = !comparing;
      // On narrow screens zoom to the instruments in use, then return to the pair.
      const focus = scope.clientWidth < 510 && !comparing;
      sketch.setAttribute("viewBox", focus ? (stage === "lab" ? "400 0 400 292" : "0 0 400 292") : "0 0 800 292");
    }
    function calculate() {
      const fields = [bottle, ctd].map(input => {
        const raw = input.value.trim().replace(",", ".");
        const ok = /^[0-9]{1,2}(?:\.[0-9]{1,4})?$/.test(raw);
        input.setAttribute("aria-invalid", String(!ok));
        // Subtract integer ten-thousandths, avoiding spurious floating-point signs.
        return ok ? Math.round(Number(raw) * 10000) : null;
      });
      const value = result.querySelector("strong");
      const detail = result.querySelector("span");
      if (fields.includes(null)) {
        value.textContent = "—";
        detail.textContent = "Enter two decimal values.";
        return;
      }
      const delta = fields[0] - fields[1];
      const sign = delta > 0 ? "+" : delta < 0 ? "−" : "";
      value.textContent = sign + (Math.abs(delta) / 10000).toFixed(delta % 10 ? 4 : 3);
      detail.textContent = delta > 0 ? "Bottle higher" : delta < 0 ? "CTD higher" : "Equal values";
    }
    let current = "sensor";
    buttons.forEach(b => b.addEventListener("click", () => {
      current = b.dataset.part;
      display(current);
    }));
    pair.addEventListener("input", calculate);
    steps.hidden = false;
    calculate();
    display(current);
    if ("ResizeObserver" in window) {
      let width = scope.clientWidth;
      new ResizeObserver(() => {
        if (scope.clientWidth !== width) {
          width = scope.clientWidth;
          display(current);
        }
      }).observe(scope);
    }
  });
})();
