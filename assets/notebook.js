// React only to the editor's native state. Never read user source or start a kernel.
(() => {
  // The downloaded notebooks need permanent URLs. Keep the two rendered navigation
  // links inside the current preview, even after Jupyter replaces the Markdown cell.
  const source = document.currentScript;
  const root = new URL("../../", source.src);
  const site = source.dataset.site;
  const path = new URLSearchParams(location.search).get("path") || "";
  const slug = path.match(/^([a-z0-9-]+)\.ipynb$/)?.[1];
  const links = ["tutorials/" + slug + "/", "getting-started/notebooks.html"];
  let header;
  function previewLinks() {
    if (!slug || !site || root.href === site || header?.every(a => a.isConnected)) return;
    const cell = document.querySelector(".jp-Notebook .jp-MarkdownCell");
    if (!cell) return;
    const anchors = Array.from(cell.querySelectorAll("a[href]"));
    const nav = links.map(link => anchors.find(a => a.href === site + link));
    if (!nav.every(Boolean)) return;
    nav.forEach((a, i) => { a.href = new URL(links[i], root).href; });
    header = nav;
  }

  const notice = document.createElement("div");
  notice.id = "lesson-status";
  notice.setAttribute("role", "status");
  const progress = document.createElement("progress");
  progress.setAttribute("aria-label", "Notebook progress");
  const label = document.createElement("span");
  notice.append(progress, label);
  document.body.append(notice);
  let hideTimer, slowTimer, last, phase = "opening", delayed = false;
  function show(text, loading = false, transient = false) {
    if (last === text) return;
    last = text;
    notice.hidden = false;
    progress.hidden = !loading;
    label.textContent = text;
    clearTimeout(hideTimer);
    if (transient) hideTimer = setTimeout(() => { notice.hidden = true; }, 4500);
  }
  function prepare() {
    if (phase !== "starting") {
      phase = "starting";
      delayed = false;
      slowTimer = setTimeout(() => {
        delayed = true;
        show("Still waiting for Python. Check the connection. Save edits before reloading or return to the lesson ZIP.");
      }, 90000);
    }
    if (!delayed) {
      show(document.querySelector(".jp-Notebook")
        ? "Preparing the Python kernel and its packages…"
        : "Opening the notebook. Resources may need to download…", true);
    }
  }
  function sync() {
    previewLinks();
    const state = document.querySelector(".jp-Notebook-ExecutionIndicator")?.dataset.status;
    const python = document.querySelector('.jp-Toolbar-kernelName[aria-label="Python (Pyodide)"]');
    if (["dead", "disconnected", "terminating"].includes(state)) {
      clearTimeout(slowTimer);
      phase = "disconnected";
      show("Python disconnected. Save your edits, then restart the kernel or reload.");
    } else if (python && state === "idle") {
      if (phase === "idle") return;
      clearTimeout(slowTimer);
      const failed = document.querySelector(".jp-Notebook .jp-OutputArea-error");
      show(failed ? "Check the cell error and rerun from the top." :
        phase === "busy" ? "Execution finished. Check the cell output." : "Python ready. Select a cell and press Shift+Enter.", false, true);
      phase = "idle";
    } else if (python && state === "busy" && ["busy", "idle"].includes(phase)) {
      phase = "busy";
      show("Executing Python. Packages can load on first use…", true);
    } else {
      prepare();
    }
  }
  new MutationObserver(sync).observe(document.body, {
    childList: true, subtree: true, attributeFilter: ["data-status", "aria-label"]
  });
  sync();
})();
