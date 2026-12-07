// Client for the Python worker: py.call("galaxy", "run", {...}) -> Promise<result>.
// Rejects with an Error whose .kind is "user" (bad input, message is for the user) or "bug".
import { VERSION } from "./version.js";

const listeners = new Set();
let state = { status: "loading", detail: "Starting…" };
const pending = new Map();
let nextId = 1;

const worker = new Worker(new URL(`./py-worker.js?v=${VERSION}`, import.meta.url));
worker.onmessage = (ev) => {
  const m = ev.data;
  if (m.status) { state = m; listeners.forEach(f => f(state)); return; }
  const p = pending.get(m.id); if (!p) return;
  pending.delete(m.id);
  if (m.ok) p.resolve(m.result);
  else p.reject(Object.assign(new Error(m.error), { kind: m.kind, trace: m.trace }));
};
worker.onerror = (e) => { state = { status: "failed", detail: e.message }; listeners.forEach(f => f(state)); };

export const py = {
  call(module, func, kwargs) {
    const id = nextId++;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      worker.postMessage({ id, module, func, kwargs });
    });
  },
  onStatus(f) { listeners.add(f); f(state); return () => listeners.delete(f); },
};
