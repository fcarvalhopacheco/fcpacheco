// Native fragment links and :target also work without JavaScript.
(() => {
  const log = document.querySelector(".cruise-log");
  if (!log) return;
  const links = new Map([...log.querySelectorAll(".sailing")].map(a => [a.hash, a]));
  let active;
  function select(hash, keyboard = false) {
    const link = links.get(hash);
    for (const a of links.values()) {
      const open = a === link;
      a.setAttribute("aria-expanded", String(open));
      document.getElementById(a.hash.slice(1)).hidden = !open;
    }
    active = link;
    if (!link) return;
    const details = document.getElementById(hash.slice(1));
    if (keyboard) details.focus({preventScroll: true});
    const rect = details.getBoundingClientRect();
    if (rect.bottom > innerHeight || rect.top < 100) {
      details.scrollIntoView({block: "nearest", behavior: "instant"});
    }
  }
  function close() {
    const last = active;
    select("");
    history.pushState(null, "", "#cruises");
    last?.focus({preventScroll: true});
    last?.scrollIntoView({block: "nearest"});
  }
  log.addEventListener("click", event => {
    const a = event.target.closest("a");
    if (!a || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (a.classList.contains("log-close") || a === active) {
      event.preventDefault();
      close();
    } else if (a.classList.contains("sailing")) {
      event.preventDefault();
      history.pushState(null, "", a.hash);
      select(a.hash, event.detail === 0);
    }
  });
  // Handle Escape before page-level keyboard shortcuts. Never take it from an
  // open search box, navigation control or other widget outside the tracker.
  window.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !active || event.isComposing || event.defaultPrevented) return;
    const inside = log.contains(event.target);
    const lostFocus = event.target === document.body && location.hash === active.hash;
    if (!inside && !lostFocus) return;
    event.preventDefault();
    event.stopPropagation();
    close();
  }, true);
  log.addEventListener("keydown", event => {
    if (event.key === " " && event.target.matches(".sailing")) {
      event.preventDefault();
      event.target.click();
    }
  });
  window.addEventListener("hashchange", () => select(location.hash));
  log.classList.add("enhanced");
  select(location.hash);
})();
