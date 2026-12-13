import {loadPyodide} from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

// Keep one interpreter for the open lesson. Only numeric arguments cross
// this boundary. The lesson itself supplies both scientific functions.
let compute;
self.onmessage = async ({data}) => {
  try {
    if (!compute) {
      const response = await fetch("../downloads/distribution.py");
      if (!response.ok) throw Error("Missing sampling source");
      const python = await loadPyodide();
      python.runPython(await response.text());
      compute = python.runPython(`
def experiment(t, k, p):
    probabilities = distribution(logits, t, k, p)
    counts = repeat(probabilities)
    return [[v, counts[name]] for v, name in zip(probabilities, "ABCDE")]

experiment
`);
    }
    const result = compute(...data);
    try {
      self.postMessage(result.toJs());
    } finally {
      result.destroy();
    }
  } catch {
    self.postMessage({error: true});
  }
};
