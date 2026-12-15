// Observe only the editor's own state. Do not read user cells or start a kernel.
(() => {
  const notice = document.createElement("div");
  notice.id = "lesson-status";
  notice.setAttribute("role", "status");
  const progress = document.createElement("progress");
  progress.setAttribute("aria-label", "Notebook startup");
  const label = document.createElement("span");
  notice.append(progress, label);
  document.body.append(notice);
  let hideTimer, last, ready = false, executing = false;
  function show(text, loading = false, transient = false) {
    if (last === text) return;
    last = text;
    notice.hidden = false;
    progress.hidden = !loading;
    label.textContent = text;
    clearTimeout(hideTimer);
    if (transient) hideTimer = setTimeout(() => { notice.hidden = true; }, 4500);
  }
  show("Opening the notebook. Resources may need to download…", true);
  const slow = setTimeout(() => {
    if (!ready) show("Still waiting for Python. Check the connection, then reload or return to the lesson ZIP.");
  }, 90000);
  function sync() {
    const indicator = document.querySelector(".jp-Notebook-ExecutionIndicator");
    const state = indicator?.dataset.status;
    const python = document.querySelector('.jp-Toolbar-kernelName[aria-label="Python (Pyodide)"]');
    if (["dead", "disconnected", "terminating"].includes(state)) {
      show("Python disconnected. Save your edits, then restart the kernel or reload.");
    } else if (python && state === "idle") {
      clearTimeout(slow);
      if (!ready || executing) {
        const failed = document.querySelector(".jp-Notebook .jp-OutputArea-error");
        show(failed ? "Check the cell error and rerun from the top." :
          executing ? "Execution finished. Check the cell output." : "Python ready. Select a cell and press Shift+Enter.", false, true);
        ready = true;
        executing = false;
      }
    } else if (ready && state === "busy") {
      executing = true;
      show("Executing Python. Packages can load on first use…", true);
    } else if (!ready && document.querySelector(".jp-Notebook")) {
      show("Preparing the Python kernel and its packages…", true);
    }
  }
  new MutationObserver(sync).observe(document.body, {
    childList: true, subtree: true, attributeFilter: ["data-status", "aria-label"]
  });
  sync();
})();
