// Read the same cases people can inspect with scripting disabled.
(() => {
  const lab = document.querySelector("#answer-lab");
  const picker = lab.querySelector("select");
  const cases = [...lab.querySelectorAll("tbody tr")].map(row =>
    [...row.cells].map(cell => cell.textContent.trim()));
  const expected = lab.querySelector("[data-expected]").textContent;
  const source = lab.querySelector("[data-source]").textContent;
  const show = (name, text) => {
    lab.querySelector('[data-result="' + name + '"]').textContent = text;
  };
  function update() {
    const [, answer, citation, reading] = cases[picker.selectedIndex];
    show("answer", answer);
    show("citation", citation);
    show("keyword", /\bmap\b/i.test(answer) ? "Pass" : "Fail");
    show("exact", answer === expected ? "Pass" : "Fail");
    show("source", citation === source ? "Pass" : "Fail");
    show("reading", reading);
  }
  cases.forEach(([label], i) => picker.add(new Option(label, String(i))));
  picker.selectedIndex = cases.length - 1;
  picker.addEventListener("change", update);
  update();
  lab.querySelector("[data-interactive]").hidden = false;
  lab.querySelector("details").open = false;
})();
