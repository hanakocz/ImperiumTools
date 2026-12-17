// Mod updater tab: save + mod file(s) + game rules -> save with the mod snapshot brought up to date.
// A save started from a rule set (game v1.1.7+) needs every mod of the set; they are put in the set's order.
import { py } from "../py.js";
import { h, fileDrop, download, cleanName, setSaveSlot, messages, errorItems, SAVES_PATH } from "../ui.js";

const MODS = "&lt;Imperium install folder&gt;\\mods";

export async function mount(root) {
  let save = null, info = null, rules = null, result = null, busy = false;
  let mods = [];   // {name, text} in the order they are applied

  const saveDrop = fileDrop({
    title: "1. Drop the save",
    hint: `Saves are in <code>${SAVES_PATH}</code>.`,
    onFile: loadSave,
  });
  const modHint = h("span");
  const modDrop = fileDrop({
    title: "2. Drop the mod file(s)",
    hint: `<code>${MODS}\\&lt;mod id&gt;\\&lt;mod id&gt;.json</code> — the mod the game was started with. ` +
      `For a rule set, every mod of the set (drop them together or one by one).`,
    multiple: true,
    onFile: addMod,
  });
  const modList = h("ol.mod-list");
  const rulesDrop = fileDrop({
    title: "3. Game rules (optional)",
    hint: `<code>${MODS}\\_game_rules\\game_rules.json</code> — needed when the mod added or removed a ` +
      `hull HP change, or when two mods of a rule set bring a tech tree; the tool tells you if so. For mods ` +
      `without a tech tree it also brings the standard tree up to date. Custom rules work too.`,
    onFile: f => { rules = f; changed(); },
  });
  const facts = h("div.facts");
  const runBtn = h("button.primary", { type: "button", onclick: run }, "Update save");
  const nameIn = h("input.name", { type: "text", spellcheck: "false" });
  const outBox = h("div.out.hidden",
    h("div.row", h("label", "File name"), h("div.name-wrap", nameIn, h("span", ".json"))),
    h("button.primary", { type: "button", onclick: save_ }, "Download save"),
    h("p.hint", { html: `Put the file into <code>${SAVES_PATH}</code> and load it in game. ` +
      `It shows up under the file name, so your original save is not overwritten.` }));
  const panel = h("aside.panel", saveDrop, facts, modDrop, modHint, modList, rulesDrop, h("div.actions", runBtn), outBox);

  const intro = h("div.msg.info", { html:
    "The game copies the mod (or the rule set's mods) into a save when the game starts and keeps using that " +
    "copy, so later changes to the mod never reach games in progress. This tool swaps in the mods' current " +
    "versions, combined the way the game combines a rule set, and rescales " +
    "ship hit points when hull HP changed. Check the report: it lists what changed, and warns about removed " +
    "items the save still uses." });
  const msgs = h("div.msgs");
  const report = h("pre.report.hidden");
  root.append(h("div.tool-grid", panel, h("div.stage", intro, msgs, report)));
  changed();

  async function loadSave(file) {
    save = file; info = null;
    facts.replaceChildren(); modHint.replaceChildren();
    try {
      info = await py.call("mod_update", "inspect", { save_text: save.text });
    } catch (e) { save = null; saveDrop.reset(); messages(msgs, errorItems(e)); changed(); return; }
    nameIn.value = cleanName(save.name) + "_updated";
    if (!info.mod_set_id) {
      facts.replaceChildren(h("div", "This save was started without a mod, so there is nothing to update."));
    } else if (info.is_set) {
      facts.replaceChildren(
        h("div", "Started with rule set ", h("b", info.set_name || info.mod_set_id), ` · day ${info.day}`),
        h("div", info.set_mods.length ? "Its mods, in order: " + info.set_mods.map(label).join(", ")
                                      : "The save doesn't list the set's mods: add them in the set's order."));
      modHint.replaceChildren(h("span.hint", { html: "Use " + info.set_mods.map(id => id.includes("/")
        ? `<code>${MODS}\\${esc(id.replace(/\//g, "\\"))}.json</code>`
        : `<code>${MODS}\\${esc(id)}\\${esc(id)}.json</code>`).join(", ") }));
      sortMods();
    } else {
      facts.replaceChildren(
        h("div", "Started with mod ", h("b", info.mod_set_id), ` · day ${info.day}`),
        info.snapshot_modified ? h("div", `Mod version in the save: ${info.snapshot_modified}`) : "");
      modHint.replaceChildren(h("span.hint", { html:
        `Use <code>${MODS}\\${esc(info.mod_set_id)}\\${esc(info.mod_set_id)}.json</code>` }));
    }
    changed();
  }

  function addMod(f) {
    if (!info?.is_set) mods = [];              // a single-mod save: the last file dropped is the mod
    mods = mods.filter(m => m.name !== f.name);
    mods.push(f);
    sortMods();
    changed();
  }

  /** Put the mods in the save's set order; files the set doesn't list go last, in drop order. */
  function sortMods() {
    if (!info?.is_set) return;
    const order = info.set_mods.map(label);
    const pos = m => { const i = order.indexOf(stem(m.name)); return i < 0 ? order.length : i; };
    mods = mods.map((m, i) => [m, i]).sort((a, b) => pos(a[0]) - pos(b[0]) || a[1] - b[1]).map(x => x[0]);
  }

  function drawList() {
    modList.replaceChildren(...mods.map((m, i) => h("li",
      h("span.pos", `${i + 1}.`), h("span.mod-name", m.name),
      h("span.btns", h("button", { type: "button", title: "Remove",
        onclick: () => { mods.splice(i, 1); changed(); } }, "✕")))));
  }

  function changed() {
    result = null; outBox.classList.add("hidden"); report.classList.add("hidden");
    drawList();
    const items = (info?.warnings || []).map(t => ({ level: "warn", text: t }));
    if (info?.is_set) {
      const want = info.set_mods.map(label), have = mods.map(m => stem(m.name));
      const missing = want.filter(n => !have.includes(n)), extra = have.filter(n => !want.includes(n));
      if (mods.length && missing.length)
        items.push({ level: "info", text: "Still missing from the rule set: " + missing.join(", ") });
      if (extra.length)
        items.push({ level: "warn", text: "Not in the save's rule set: " + extra.join(", ") +
          ". Applying different mods can break the save." });
    } else if (mods.length && info?.mod_set_id && stem(mods[0].name) !== label(info.mod_set_id)) {
      items.push({ level: "warn", text: `The save was started with mod '${info.mod_set_id}', but this mod file is ` +
        `'${mods[0].name}'. Applying a different mod can break the save.` });
    }
    messages(msgs, items);
    runBtn.disabled = busy || !save || !info?.mod_set_id || !mods.length;
  }

  async function run() {
    busy = true; changed();
    try {
      result = await py.call("mod_update", "run", {
        save_text: save.text, rules_text: rules ? rules.text : null,
        mods: mods.map(m => ({ name: stem(m.name), text: m.text })), slot_name: cleanName(nameIn.value) });
      report.textContent = result.report.join("\n"); report.classList.remove("hidden");
      messages(msgs, result.warnings.map(t => ({ level: "warn", text: t })));
      outBox.classList.remove("hidden");
    } catch (e) {
      messages(msgs, errorItems(e));
    } finally {
      busy = false;
      runBtn.disabled = !save || !info?.mod_set_id || !mods.length;
    }
  }

  function save_() {
    if (!result) return;
    const name = cleanName(nameIn.value);
    nameIn.value = name;
    download(name + ".json", setSaveSlot(result.save_text, name));
  }
}

/** Mod file name -> mod id, and a set's mod id ('workshop/123/name') -> the file's id. */
function stem(name) { return String(name).replace(/\.json$/i, ""); }
function label(id) { return String(id).split("/").pop(); }

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }
