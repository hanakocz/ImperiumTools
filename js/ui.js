// Small shared UI helpers for the tools.

export const SAVES_PATH = "%APPDATA%\\Godot\\app_userdata\\Imperium\\saves";

/** h("div.cls#id", {attrs}, children...) -> element */
export function h(tag, attrs, ...kids) {
  const [, name, rest] = tag.match(/^([a-z0-9]+)(.*)$/i);
  const el = document.createElement(name);
  for (const m of rest.matchAll(/([.#])([\w-]+)/g)) m[1] === "." ? el.classList.add(m[2]) : (el.id = m[2]);
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k instanceof Node ? k : String(k));
  return el;
}

/** A drop zone + file picker. onFile({name, text}) is called with the file's text
 *  (once per file when multiple is set; the zone then does not keep showing a file name). */
export function fileDrop({ title, hint, accept = ".json,application/json", multiple = false, onFile }) {
  const input = h("input", { type: "file", accept, hidden: true, multiple });
  const name = h("span.drop-file", "");
  const box = h("label.drop", { tabindex: 0 },
    input, h("span.drop-title", title), name, h("span.drop-hint", { html: hint || "" }));
  const take = async (files) => {
    files = [...files];
    if (!files.length) return;
    if (!multiple) { files = files.slice(0, 1); name.textContent = files[0].name; box.classList.add("has-file"); }
    for (const file of files) await onFile({ name: file.name, text: await file.text() });
    if (multiple) input.value = "";
  };
  input.addEventListener("change", () => take(input.files));
  box.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  box.addEventListener("dragover", e => { e.preventDefault(); box.classList.add("over"); });
  box.addEventListener("dragleave", () => box.classList.remove("over"));
  box.addEventListener("drop", e => { e.preventDefault(); box.classList.remove("over"); take(e.dataTransfer.files); });
  box.reset = () => { name.textContent = ""; box.classList.remove("has-file"); input.value = ""; };
  return box;
}

export function download(filename, text, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = h("a", { href: url, download: filename });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** File name stem the game accepts as a save name. */
export function cleanName(s) {
  return String(s).replace(/\.json$/i, "").replace(/[^A-Za-z0-9_\-]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60) || "save";
}

/** Point the save's internal save_slot at a new name (the line Godot writes at the top level). */
export function setSaveSlot(text, slot) {
  return text.replace(/(\n\t"save_slot": )"(?:[^"\\]|\\.)*"/, `$1${JSON.stringify(slot)}`);
}

/** Show warnings / errors in a box. items: [{level: "warn"|"error"|"info", text}] */
export function messages(box, items) {
  box.replaceChildren(...items.map(m => h(`div.msg.${m.level}`, m.text)));
}

export function errorItems(err) {
  if (err.kind === "user") return [{ level: "error", text: err.message }];
  return [{ level: "error", text: "Something went wrong inside the tool: " + err.message +
    " — please report it (with the save, if you can) on the GitHub page." }];
}
