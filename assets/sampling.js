(() => {
  const form = document.querySelector("#sampler");
  const message = form.querySelector("output");
  const startMessage = message.textContent;
  const results = form.querySelector("ol");
  const key = form.querySelector(".chart-key");
  const button = form.querySelector("button");
  const controls = form.elements;
  const workerUrl = new URL("sampling-worker.js", document.currentScript.src);
  let worker, pending, timer, sent;

  function reset() {
    clearTimeout(timer);
    worker?.terminate();
    worker = undefined;
    button.disabled = false;
    pending = false;
    key.hidden = true;
    results.replaceChildren();
    message.textContent = startMessage;
  }

  function failure() {
    reset();
    message.textContent = "Python could not start. Check your connection and retry. The chart and notebook download above are still available.";
  }

  function draw(data) {
    const rows = data.map(([value, count], i) => {
      const name = "ABCDE"[i];
      const row = document.createElement("li");
      const meter = document.createElement("meter");
      meter.value = value;
      meter.setAttribute("aria-label", "Probability of " + name);
      const observed = document.createElement("span");
      observed.className = "observed";
      observed.textContent = count.toLocaleString("en-US") + " draws";
      row.append(name + " ", meter, " " + (100 * value).toFixed(2) + "%", observed);
      return row;
    });
    results.replaceChildren(...rows);
    key.hidden = false;
    message.textContent = data.filter(([v]) => v > 0).length +
      " of 5 tokens can be drawn. T = " + sent[0] + ", k = " + sent[1] + ", p = " + sent[2] + ".";
  }

  const values = () => ["temperature", "k", "p"].map(name => controls[name].valueAsNumber);
  function submit() {
    if (pending || !form.checkValidity()) return;
    pending = true;
    button.disabled = true;
    message.textContent = worker ? "Calculating…" : "Loading Python for this session…";
    if (!worker) {
      try {
        worker = new Worker(workerUrl, {type: "module"});
      } catch {
        return failure();
      }
      worker.onerror = failure;
      worker.onmessage = ({data}) => {
        clearTimeout(timer);
        if (data.error) return failure();
        pending = false;
        button.disabled = false;
        if (!form.checkValidity()) {
          message.textContent = "Check the inputs and run again.";
          return;
        }
        // Discard obsolete samples if the slider moved during a calculation.
        if (values().some((value, i) => value !== sent[i])) return submit();
        draw(data);
      };
    }
    timer = setTimeout(failure, 120000);
    sent = values();
    worker.postMessage(sent);
  }

  form.addEventListener("reset", reset);
  form.addEventListener("submit", event => {
    event.preventDefault();
    submit();
  });
  controls.temperature.addEventListener("input", event => {
    if (event.target.validity.valid) controls.adjust.value = event.target.value;
  });
  controls.adjust.addEventListener("input", event => {
    controls.temperature.value = event.target.value;
    if (worker) submit();
  });
  // Reveal the controls only after their handlers are ready. Keep the article
  // usable if scripts are unavailable or the feature cannot start here.
  if (typeof Worker === "function" && typeof WebAssembly === "object") {
    document.getElementById("sampling-static").hidden = true;
    form.hidden = false;
  }
})();
