// Galaxy reshaper tab: drop a save, pick a shape, look at the map, download the new save.
import { py } from "../py.js";
import { h, fileDrop, download, cleanName, setSaveSlot, messages, errorItems, SAVES_PATH } from "../ui.js";
import { GalaxyViewer } from "../viewer.js";

// main options shown up front (everything else goes under Advanced, built from the Python option table)
const MAIN = {
  shape: { label: "Shape", choices: [["spiral", "Spiral"], ["disc", "Disc"]] },
  arms: { label: "Spiral arms", note: "0 = one per player" },
  arm_systems: { label: "Arm thickness", note: "systems across, 0 = automatic" },
  red: { label: "Red lanes", note: "Voidfarer shortcuts" },
  seed: { label: "Seed" },
};
const SPIRAL_ONLY = new Set(["arms", "arm_systems", "twist", "arm_scatter", "core"]);
const HIDDEN = new Set(["midgame"]);

export async function mount(root) {
  let save = null, info = null, result = null, table = null, busy = false;
  const fields = {};

  // ---------- left panel ----------
  const drop = fileDrop({
    title: "Drop a save here, or click to choose",
    hint: `Saves are in <code>${SAVES_PATH}</code>. Best results with a fresh save (turn 0).`,
    onFile: loadSave,
  });
  const facts = h("div.facts");
  const midOk = h("input", { type: "checkbox", onchange: refresh });
  const midBox = h("div.msg.warn.hidden", h("span.mid-text"),
    h("label.check", midOk, " I understand, continue anyway"));
  const form = h("div.form");
  const adv = h("div.form");
  const details = h("details.advanced", h("summary", "Advanced options"), adv);
  const genBtn = h("button.primary", { type: "button", onclick: () => generate() }, "Reshape galaxy");
  const rollBtn = h("button", { type: "button", title: "New random seed and reshape", onclick: reroll }, "🎲 Re-roll");
  const nameIn = h("input.name", { type: "text", spellcheck: "false" });
  const outBox = h("div.out.hidden",
    h("div.row", h("label", "File name"), h("div.name-wrap", nameIn, h("span", ".json"))),
    h("button.primary", { type: "button", onclick: save_ }, "Download save"),
    h("p.hint", { html: `Put the file into <code>${SAVES_PATH}</code> and load it in game. ` +
      `It shows up under the file name, and saving in game keeps that name, so your original save is not overwritten.` }));
  const panel = h("aside.panel", drop, facts, midBox, form, details, h("div.actions", genBtn, rollBtn), outBox);

  // ---------- map + report ----------
  const canvas = h("canvas.map");
  const tip = h("div.tip");
  const placeholder = h("div.placeholder", "Drop a save to see the reshaped galaxy here");
  const busyBox = h("div.busy.hidden", h("div.spinner"), h("span.busy-text", "Reshaping…"));
  const toggle = (opt, label, on = false) => h("label.check", h("input", { type: "checkbox", checked: on,
    onchange: e => viewer.set(opt, e.target.checked) }), " " + label);
  const bar = h("div.viewer-bar",
    h("div.views", ...[["Top", 90], ["Strategy", 58], ["Low", 28], ["Side", 3]].map(([t, d]) =>
      h("button", { type: "button", onclick: () => viewer.view(d) }, t)),
      h("button", { type: "button", title: "Reset camera", onclick: () => viewer.resetCamera() }, "⟲")),
    h("div.toggles", toggle("homes", "Starting positions"), toggle("wardens", "Wardens"),
      toggle("realNames", "Real names"), toggle("grid", "Grid", true)));
  const stage = h("div.viewer", canvas, tip, placeholder, busyBox, bar,
    h("div.viewer-hint", "Drag: rotate · Right-drag: pan · Wheel: zoom · Hover a star for its lanes"));
  const msgs = h("div.msgs");
  const report = h("pre.report.hidden");
  root.append(h("div.tool-grid", panel, h("div.stage", stage, msgs, report)));
  const viewer = new GalaxyViewer(canvas, tip);

  // ---------- options ----------
  table = await py.call("galaxy", "option_table", {}).catch(e => { messages(msgs, errorItems(e)); return null; });
  if (!table) return;
  for (const opt of table) {
    if (HIDDEN.has(opt.name)) continue;
    const main = MAIN[opt.name];
    const field = makeField(opt, main);
    fields[opt.name] = field;
    (main ? form : adv).append(field.row);
  }
  // keep the main ones in MAIN's order
  for (const k of Object.keys(MAIN)) if (fields[k]) form.append(fields[k].row);
  fields.shape.input.addEventListener("change", refresh);
  refresh();

  function makeField(opt, main) {
    const id = "g-" + opt.name;
    const label = main?.label || opt.name.replace(/_/g, " ");
    let input;
    if (main?.choices) {
      input = h("select", { id }, ...main.choices.map(([v, t]) => h("option", { value: v }, t)));
      input.value = opt.default;
    } else if (opt.type === "bool") {
      input = h("input", { id, type: "checkbox", checked: opt.default });
    } else {
      // min / max / step come from the Python option table; typed values are clamped into range
      input = h("input", { id, type: "number", value: opt.default,
        step: opt.step ?? (opt.type === "int" ? 1 : "any"), min: opt.min, max: opt.max });
      input.addEventListener("change", () => {
        let v = Number(input.value);
        if (!Number.isFinite(v)) v = opt.default;
        if (opt.min != null) v = Math.min(opt.max, Math.max(opt.min, v));
        if (opt.type === "int") v = Math.round(v);
        input.value = String(+v.toFixed(6));
      });
    }
    const row = h("div.row", { title: opt.help },
      h("label", { for: id }, label), input, main?.note ? h("span.note", main.note) : null);
    if (!main) row.append(h("div.help", opt.help));
    return { row, input, opt,
      value() {
        if (input.type === "checkbox") return input.checked;
        if (input.tagName === "SELECT") return input.value;
        const v = Number(input.value); return Number.isFinite(v) ? v : opt.default;
      },
      set(v) { if (input.type === "checkbox") input.checked = !!v; else input.value = v; } };
  }

  function options() {
    const o = {};
    for (const [k, f] of Object.entries(fields)) o[k] = f.value();
    o.midgame = midOk.checked;
    return o;
  }

  function refresh() {
    const spiral = fields.shape?.value() === "spiral";
    for (const [k, f] of Object.entries(fields)) f.row.classList.toggle("hidden", SPIRAL_ONLY.has(k) && !spiral);
    const blocked = info && !info.progress.fresh && !midOk.checked;
    genBtn.disabled = rollBtn.disabled = busy || !save || !info || blocked;
  }

  // ---------- actions ----------
  async function loadSave(file) {
    save = file; info = null; result = null;
    viewer.clear(); placeholder.classList.remove("hidden"); outBox.classList.add("hidden");
    report.classList.add("hidden"); messages(msgs, []); facts.replaceChildren(); midOk.checked = false;
    refresh();
    try {
      info = await py.call("galaxy", "inspect", { save_text: save.text });
    } catch (e) { messages(msgs, errorItems(e)); drop.reset(); save = null; refresh(); return; }
    const w = Object.entries(info.wardens).map(([t, n]) => `${n} ${t}`).join(", ") || "none";
    facts.replaceChildren(
      h("div", h("b", info.systems), " systems · ", h("b", info.homes), " players · ",
        h("b", info.blue_lanes), " lanes · ", h("b", info.red_lanes), " red"),
      h("div", "Wardens: ", w, info.galaxy_size ? ` · ${info.galaxy_size} galaxy` : ""));
    fields.red.set(info.red_lanes);
    nameIn.value = cleanName(save.name) + "_galaxy";
    const p = info.progress;
    midBox.classList.toggle("hidden", p.fresh);
    midBox.querySelector(".mid-text").textContent =
      `This save is not at the start of a game: day ${p.day}, ${p.colonies} colonies, ${p.empire_ships} empire ships ` +
      `(${p.ships_in_transit} flying). Reshaping moves every system, so colonized systems get scattered across ` +
      `the galaxy and ships in flight are stopped. The tool is made for fresh (turn 0) saves.`;
    messages(msgs, info.warnings.map(t => ({ level: "warn", text: t })));
    refresh();
    if (p.fresh) generate();
  }

  async function generate() {
    if (!save || busy) return;
    busy = true; refresh();
    busyBox.classList.remove("hidden");
    busyBox.querySelector(".busy-text").textContent = info.systems > 150
      ? `Reshaping ${info.systems} systems… big maps take up to a minute` : "Reshaping…";
    try {
      result = await py.call("galaxy", "run", { save_text: save.text, slot_name: cleanName(nameIn.value), ...options() });
      viewer.setMap(result.map);
      placeholder.classList.add("hidden");
      report.textContent = result.report.join("\n"); report.classList.remove("hidden");
      messages(msgs, [...info.warnings, ...result.warnings].filter((t, i, a) => a.indexOf(t) === i)
        .map(t => ({ level: "warn", text: t })));
      outBox.classList.remove("hidden");
    } catch (e) {
      messages(msgs, errorItems(e));
    } finally {
      busy = false; busyBox.classList.add("hidden"); refresh();
    }
  }

  function reroll() {
    fields.seed.set(Math.floor(Math.random() * 1000000));
    generate();
  }

  function save_() {
    if (!result) return;
    const name = cleanName(nameIn.value);
    nameIn.value = name;
    download(name + ".json", setSaveSlot(result.save_text, name));
  }
}
