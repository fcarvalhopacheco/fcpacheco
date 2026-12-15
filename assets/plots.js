// Enhance the checked, archived SVG and CSV. All times are computed at build time.
(() => {
  "use strict";
  document.querySelectorAll(".wave-story").forEach(scope => {
    const control = scope.querySelector(".wave-tools");
    const frames = JSON.parse(control.dataset.frames);
    const slider = control.querySelector("#lead");
    const img = scope.querySelector("#fig-aloha-waves img");
    if (!img) return;
    const wrap = document.createElement("span");
    wrap.className = "wave-canvas";
    const pin = document.createElement("span");
    pin.setAttribute("aria-hidden", "true");
    pin.className = "wave-pin";
    img.replaceWith(wrap);
    wrap.append(img, pin);
    function read() {
      const [lead, height, utc, hst, x, y] = frames[slider.valueAsNumber / slider.step];
      control.querySelector("[data-height]").textContent = height;
      control.querySelector("[data-utc]").textContent = utc;
      control.querySelector("[data-hst]").textContent = hst;
      control.querySelector("[data-lead]").textContent = "+" + lead + " h";
      slider.setAttribute("aria-valuetext", lead + " hours, " + height + ", " + utc + ", " + hst);
      pin.style.left = (x / 660 * 100) + "%";
      pin.style.top = (y / 383 * 100) + "%";
    }
    slider.addEventListener("input", read);
    wrap.addEventListener("click", event => {
      const rect = img.getBoundingClientRect();
      const x = 660 * (event.clientX - rect.left) / rect.width;
      const left = frames[0][4], right = frames[frames.length - 1][4];
      slider.value = Math.round((x - left) / (right - left) * (frames.length - 1)) * slider.step;
      read();
    });
    read();
    slider.closest("label").hidden = false;
  });

  document.querySelectorAll(".spot-compare").forEach(scope => {
    const rows = Array.from(scope.querySelectorAll(".site-duration"));
    const start = Number(scope.dataset.start);
    const span = Number(scope.dataset.end) - start + 1;
    function locate(mark, first, last) {
      mark.style.left = 100 * (first - start) / span + "%";
      mark.style.width = 100 * Math.max(0, last - first + 1) / span + "%";
    }
    function compare() {
      const selected = rows.map(row => row.querySelector("select").selectedOptions[0]);
      const low = Math.max(...selected.map(s => Number(s.dataset.first)));
      const high = Math.min(...selected.map(s => Number(s.dataset.last)));
      const years = Math.max(0, high - low + 1);
      rows.forEach((row, i) => {
        const {first, last, visits} = selected[i].dataset;
        row.querySelector("[data-history]").textContent = first + "–" + last + " · " + visits + " visits";
        locate(row.querySelector("i"), Number(first), Number(last));
        locate(row.querySelector("b"), low, high);
      });
      const [a, b] = selected.map(s => s.value);
      const answer = scope.querySelector(".spot-overlap");
      answer.querySelector("strong").textContent = years ? low + "–" + high : "No shared years";
      answer.querySelector("span").textContent = a === b ? "Select a different site for comparison." :
        a + " and " + b + " · " + years + " possible calendar " + (years === 1 ? "year" : "years");
    }
    scope.addEventListener("change", compare);
    compare();
    scope.hidden = false;
  });
})();
