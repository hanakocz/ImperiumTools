// Web worker: runs the imperium_tools Python package in Pyodide, so long runs don't freeze the page.
// Messages in:  {id, module, func, kwargs}      out: {id, ok, result | error, kind, trace}
// Status out:   {status: "loading" | "ready" | "failed", detail}
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
const FILES = ["__init__.py", "savefmt.py", "galaxy.py", "mod_update.py", "rules_merge.py", "gamedata.py", "stats_file.py", "stats.py", "web.py"];
const VERSION = new URL(self.location.href).searchParams.get("v") || "";

let callPy = null;
const ready = (async () => {
  try {
    postMessage({ status: "loading", detail: "Downloading Python (first visit only)…" });
    importScripts(PYODIDE + "pyodide.js");
    const py = await loadPyodide({ indexURL: PYODIDE });
    postMessage({ status: "loading", detail: "Loading the tools…" });
    py.FS.mkdirTree("/home/pyodide/imperium_tools");
    for (const f of FILES) {
      const res = await fetch(new URL(`../imperium_tools/${f}?v=${VERSION}`, self.location.href));
      if (!res.ok) throw new Error(`could not load ${f} (${res.status})`);
      py.FS.writeFile(`/home/pyodide/imperium_tools/${f}`, await res.text());
    }
    callPy = py.runPython("import sys; sys.path.insert(0, '/home/pyodide'); from imperium_tools.web import call; call");
    postMessage({ status: "ready" });
  } catch (e) {
    postMessage({ status: "failed", detail: String(e && e.message || e) });
    throw e;
  }
})();

onmessage = async (ev) => {
  const { id, module, func, kwargs } = ev.data;
  try {
    await ready;
    const out = JSON.parse(callPy(module, func, JSON.stringify(kwargs || {})));
    postMessage({ id, ...out });
  } catch (e) {
    postMessage({ id, ok: false, kind: "bug", error: String(e && e.message || e) });
  }
};
