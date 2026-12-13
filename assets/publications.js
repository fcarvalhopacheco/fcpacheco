// Progressive enhancement. Every byline and download remains in the HTML.
(() => {
  const form = document.querySelector("#publication-filter");
  const records = [...document.querySelectorAll(".publication")];
  const status = form.querySelector("output");
  const fields = ["year", "kind"];
  const normalize = text => text.normalize("NFD").toLowerCase()
    .replace(/[\p{M}ʻ’']/gu, "").replace(/\s+/g, " ").trim();
  const index = new Map(records.map(record => [record, normalize(record.textContent)]));
  for (const field of fields) {
    const values = [...new Set(records.map(r => r.dataset[field]))].sort();
    if (field === "year") values.reverse();
    for (const label of values) form.elements[field].add(new Option(label, label));
  }
  const filter = () => {
    let visible = 0;
    const terms = normalize(form.elements.query.value).split(" ");
    for (const item of records) {
      item.hidden = !terms.every(term => index.get(item).includes(term)) ||
        fields.some(key => form.elements[key].value &&
        form.elements[key].value !== item.dataset[key]);
      if (!item.hidden) visible++;
    }
    status.textContent = visible + " of " + records.length + " outputs";
  };
  form.hidden = false;
  form.onsubmit = event => event.preventDefault();
  form.oninput = filter;
  form.onchange = filter;
  form.onreset = () => requestAnimationFrame(filter);
  window.addEventListener("hashchange", () => {
    const item = document.getElementById(location.hash.slice(1));
    if (item?.closest(".publication")?.hidden) {
      form.reset();
      requestAnimationFrame(() => item.scrollIntoView());
    }
  });
  filter();
  if (!navigator.clipboard) return;
  for (const record of records) {
    const title = record.querySelector("h2 a");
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
