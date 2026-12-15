// Progressive enhancement. Every byline and download remains in the HTML.
(() => {
  const form = document.querySelector("#publication-filter");
  const records = [...document.querySelectorAll(".publication")];
  const status = form.querySelector("output");
  const groups = [...document.querySelectorAll(".pub-group")].map(group => ({
    group, link: document.querySelector('.pub-index a[href$="#' + group.getAttribute("aria-labelledby") + '"]')
  }));
  const normalize = text => text.normalize("NFD").toLowerCase()
    .replace(/[\p{M}ʻ’']/gu, "").replace(/\s+/g, " ").trim();
  const index = new Map(records.map(record =>
    [record, normalize([record.textContent, ...Object.values(record.dataset)].join(" "))]
  ));
  const filter = () => {
    let visible = 0;
    const terms = normalize(form.elements.query.value).split(" ");
    for (const item of records) {
      item.hidden = !terms.every(term => index.get(item).includes(term));
      if (!item.hidden) visible++;
    }
    for (const {group, link} of groups) {
      const count = group.querySelectorAll(".publication:not([hidden])").length;
      group.hidden = count === 0;
      if (link) {
        link.hidden = group.hidden;
        link.querySelector(".pub-count").textContent = "(" + count + ")";
      }
    }
    status.textContent = visible ? visible + " of " + records.length + " publications" :
      "No matches. Clear search to show all publications.";
  };
  form.hidden = false;
  form.onsubmit = event => event.preventDefault();
  form.oninput = filter;
  form.onchange = filter;
  form.onreset = () => requestAnimationFrame(filter);
  const reveal = () => {
    const item = document.getElementById(location.hash.slice(1));
    if (item?.closest(".publication, .pub-group")?.hidden) {
      form.reset();
      requestAnimationFrame(() => item.scrollIntoView());
    }
  };
  window.addEventListener("hashchange", reveal);
  window.addEventListener("pageshow", () => { filter(); reveal(); });
  filter();
  if (!navigator.clipboard) return;
  for (const record of records) {
    const title = record.querySelector(".pub-title a");
    const identifier = record.querySelector('.pub-actions a[href^="https://doi.org/"]') || title;
    const authors = record.querySelector(".pub-authors");
    const source = record.querySelector(".pub-venue");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "copy-reference";
    button.textContent = "Copy citation";
    const meta = record.querySelector(".pub-meta");
    button.id = "copy-" + title.id;
    button.setAttribute("aria-labelledby", [button.id, title.id, meta.id].join(" "));
    const parent = record.querySelector(".pub-actions p");
    parent.append(" · ", button);
    button.onclick = async () => {
      const cite = authors.textContent + " (" + record.dataset.year + "). " +
        title.textContent + ". " + source.textContent + ". " + identifier.href;
      try {
        await navigator.clipboard.writeText(cite);
        status.textContent = "Citation copied.";
        button.textContent = "Copied";
      } catch {
        button.textContent = "Use the BibTeX link";
        status.textContent = "Clipboard unavailable. Use the BibTeX download.";
      }
      setTimeout(() => { button.textContent = "Copy citation"; }, 2400);
    };
  }
})();
