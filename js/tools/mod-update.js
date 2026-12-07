// Mod updater tab: save + mod file + game rules -> save with the mod snapshot brought up to date.
import { py } from "../py.js";
import { h, fileDrop, download, cleanName, setSaveSlot, messages, errorItems, SAVES_PATH } from "../ui.js";

const MODS = "&lt;Imperium install folder&gt;\\mods";

export async function mount(root) {
  let save = null, info = null, mod = null, rules = null, result = null, busy = false;

  const saveDrop = fileDrop({
    title: "1. Drop the save",
    hint: `Saves are in <code>${SAVES_PATH}</code>.`,
    onFile: loadSave,
  });
  const modHint = h("span");
  const modDrop = fileDrop({
    title: "2. Drop the mod file",
    hint: `<code>${MODS}\\&lt;mod id&gt;\\&lt;mod id&gt;.json</code> — the mod the game was started with.`,
    onFile: f => { mod = f; changed(); },
  });
  const rulesDrop = fileDrop({
    title: "3. Game rules (optional)",
    hint: `<code>${MODS}\\_game_rules\\game_rules.json</code> — only needed when the mod added or removed a ` +
      `hull HP change; the tool tells you if so. Custom rules work too.`,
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
  const panel = h("aside.panel", saveDrop, facts, modDrop, modHint, rulesDrop, h("div.actions", runBtn), outBox);

  const intro = h("div.msg.info", { html:
    "The game copies the mod into a save when the game starts and keeps using that copy, so later changes " +
    "to the mod never reach games in progress. This tool swaps in the mod's current version and rescales " +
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
    } else {
      facts.replaceChildren(
        h("div", "Started with mod ", h("b", info.mod_set_id), ` · day ${info.day}`),
        info.snapshot_modified ? h("div", `Mod version in the save: ${info.snapshot_modified}`) : "");
      modHint.replaceChildren(h("span.hint", { html:
        `Use <code>${MODS}\\${esc(info.mod_set_id)}\\${esc(info.mod_set_id)}.json</code>` }));
    }
    changed();
  }

  function changed() {
    result = null; outBox.classList.add("hidden"); report.classList.add("hidden");
    const items = (info?.warnings || []).map(t => ({ level: "warn", text: t }));
    if (mod && info?.mod_set_id && cleanName(mod.name) !== info.mod_set_id)
      items.push({ level: "warn", text: `The save was started with mod '${info.mod_set_id}', but this mod file is ` +
        `'${mod.name}'. Applying a different mod can break the save.` });
    messages(msgs, items);
    runBtn.disabled = busy || !save || !info?.mod_set_id || !mod;
  }

  async function run() {
    busy = true; changed();
    try {
      result = await py.call("mod_update", "run", {
        save_text: save.text, mod_text: mod.text, rules_text: rules ? rules.text : null,
        mod_name: mod.name.replace(/\.json$/i, ""), slot_name: cleanName(nameIn.value) });
      report.textContent = result.report.join("\n"); report.classList.remove("hidden");
      messages(msgs, result.warnings.map(t => ({ level: "warn", text: t })));
      outBox.classList.remove("hidden");
    } catch (e) {
      messages(msgs, errorItems(e));
    } finally {
      busy = false;
      runBtn.disabled = !save || !info?.mod_set_id || !mod;
    }
  }

  function save_() {
    if (!result) return;
    const name = cleanName(nameIn.value);
    nameIn.value = name;
    download(name + ".json", setSaveSlot(result.save_text, name));
  }
}

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }
