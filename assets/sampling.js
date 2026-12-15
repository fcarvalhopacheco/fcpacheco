(() => {
  const form = document.querySelector("#sampler");
  const message = form.querySelector("output");
  const startMessage = message.textContent;
  const results = form.querySelector("ol");
  const labels = [...document.querySelectorAll("#sampling-lab .sample-token")]
    .map(node => node.textContent.trim());
  const key = form.querySelector(".chart-key");
  const button = form.querySelector("button");
  const progress = form.querySelector("progress");
  const controls = form.elements;
  const workerUrl = new URL("sampling-worker.js", document.currentScript.src);
  let worker, pending, timer, sent;

  function reset() {
    clearTimeout(timer);
    // Reuse the warm interpreter. Cancel unfinished work on an explicit reset.
    if (pending) {
      worker?.terminate();
      worker = undefined;
    }
    progress.hidden = true;
    button.disabled = false;
    pending = false;
    sent = undefined;
    key.hidden = true;
    results.replaceChildren();
    message.textContent = worker ? "Python ready. Run again or move the slider." : startMessage;
  }

  function failure(stage) {
    reset();
    message.textContent = stage === "execution"
      ? "Calculation failed. Reset the inputs and try again, or use the downloaded notebook."
      : "Python could not start. Check your connection and retry. The chart and notebook download above are still available.";
  }

  function draw(data) {
    const rows = data.map(([value, count], i) => {
      const name = labels[i] || "ABCDE"[i];
      const label = document.createElement("span");
      label.className = "token";
      label.textContent = name;
      const row = document.createElement("li");
      const meter = document.createElement("meter");
      meter.value = value;
      meter.setAttribute("aria-label", "Probability of " + name);
      const observed = document.createElement("span");
      observed.className = "observed";
      observed.textContent = count.toLocaleString("en-US") + " draws";
      row.append(label, meter, " " + (100 * value).toFixed(2) + "%", observed);
      return row;
    });
    results.replaceChildren(...rows);
    key.hidden = false;
    message.textContent = "Completed. " + data.filter(([v]) => v > 0).length +
      " of 5 tokens can be drawn. T = " + sent[0] + ", k = " + sent[1] + ", p = " + sent[2] + ".";
  }

  const values = () => ["temperature", "k", "p"].map(name => controls[name].valueAsNumber);
  function submit() {
    if (pending || !form.checkValidity()) return;
    pending = true;
    button.disabled = true;
    progress.hidden = false;
    results.replaceChildren();
    key.hidden = true;
    message.textContent = worker ? "Calculating…" : "Loading Python for this session…";
    const initializing = !worker;
    if (initializing) {
      try {
        worker = new Worker(workerUrl, {type: "module"});
      } catch {
        return failure();
      }
      const active = worker;
      worker.onerror = () => { if (active === worker) failure(); };
      worker.onmessage = ({data}) => {
        if (active !== worker) return;
        if (data.status) {
          message.textContent = data.status;
          return;
        }
        clearTimeout(timer);
        progress.hidden = true;
        if (data.error) return failure(data.error);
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
    timer = setTimeout(failure, 120000, initializing ? "startup" : "execution");
    sent = values();
    worker.postMessage(sent);
  }

  form.addEventListener("reset", reset);
  form.addEventListener("submit", event => {
    event.preventDefault();
    submit();
  });
  form.addEventListener("input", event => {
    if (event.target !== controls.adjust && !pending && results.childElementCount) {
      key.hidden = true;
      results.replaceChildren();
      message.textContent = "Inputs changed. Press Run Python to recalculate.";
    }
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
