import {loadPyodide} from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

// Keep one interpreter for the open lesson. Only numeric arguments cross
// this boundary. The lesson itself supplies both scientific functions.
let compute;
self.onmessage = async ({data}) => {
  try {
    if (!compute) {
      self.postMessage({status: "Loading the exercise and Python runtime from the network or browser cache…"});
      const [source, python] = await Promise.all([
        fetch("../downloads/distribution.py").then(response => {
          if (!response.ok) throw Error("Missing sampling source");
          return response.text();
        }),
        loadPyodide()
      ]);
      self.postMessage({status: "Preparing the Python functions…"});
      python.runPython(source);
      compute = python.runPython(`
def experiment(t, k, p):
    probabilities = distribution(logits, t, k, p)
    counts = repeat(probabilities)
    return [[v, counts[name]] for v, name in zip(probabilities, "ABCDE")]

experiment
`);
    }
    self.postMessage({status: "Python ready. Drawing 2,000 samples…"});
    const result = compute(...data);
    try {
      self.postMessage(result.toJs());
    } finally {
      result.destroy();
    }
  } catch {
    self.postMessage({error: compute ? "execution" : "startup"});
  }
};
