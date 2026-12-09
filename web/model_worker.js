// HouseGen in the browser: runs the same housegen/ Python package with Pyodide, in a worker
// so the page stays responsive. Used when the page is served without the Python service
// (e.g. GitHub Pages). Files: py/manifest.json lists housegen/*.py next to this script.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");

let py = null;
const ready = (async () => {
  py = await loadPyodide();
  const files = await fetch("py/manifest.json").then(r => r.json());
  py.FS.mkdirTree("/home/pyodide/housegen");
  for (const f of files) {
    const src = await fetch("py/housegen/" + f).then(r => r.text());
    py.FS.writeFile("/home/pyodide/housegen/" + f, src);
  }
  py.runPython("import sys, json\nsys.path.insert(0, '/home/pyodide')\n" +
               "from housegen.api import run, SCHEMA\nfrom housegen import standards");
})();

onmessage = async (e) => {
  const { id, op, body } = e.data;
  try {
    await ready;
    let out;
    if (op === "meta") {
      out = JSON.parse(py.runPython(
        "json.dumps({'schema': SCHEMA + ' (in browser)', 'colours': standards.COLOURS})"));
    } else {
      py.globals.set("REQ", JSON.stringify(body));
      out = JSON.parse(py.runPython("json.dumps(run(json.loads(REQ)))"));
    }
    postMessage({ id, ok: true, out });
  } catch (err) {
    postMessage({ id, ok: false, err: String(err) });
  }
};
