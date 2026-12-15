// Read the same cases people can inspect with scripting disabled.
(() => {
  const lab = document.querySelector("#answer-lab");
  const picker = lab.querySelector("fieldset");
  const cases = [...lab.querySelectorAll("details li")].map(row =>
    [...row.children].map(cell => cell.textContent.trim()));
  const expected = lab.querySelector("[data-expected]").textContent;
  const source = lab.querySelector("[data-source]").textContent;
  const show = (name, text) => {
    lab.querySelector('[data-result="' + name + '"]').textContent = text;
  };
  function update() {
    const [, answer, citation, reading] = cases[picker.querySelector(":checked").value];
    show("answer", answer);
    show("citation", citation);
    show("keyword", /\bmap\b/i.test(answer) ? "Pass" : "Fail");
    show("exact", answer === expected ? "Pass" : "Fail");
    show("source", citation === source ? "Pass" : "Fail");
    show("reading", reading);
  }
  cases.forEach(([name], i) => {
    const label = document.createElement("label");
    const choice = document.createElement("input");
    choice.type = "radio";
    choice.name = "reply";
    choice.value = String(i);
    choice.checked = i === cases.length - 1;
    label.append(choice, " " + name);
    picker.append(label);
  });
  picker.addEventListener("change", update);
  update();
  lab.querySelector("[data-interactive]").hidden = false;
  lab.querySelector("details").open = false;
})();
