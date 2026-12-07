// Ruleset merger tab: game rules + several mod files (ordered) -> one new mod file.
import { py } from "../py.js";
import { h, fileDrop, download, messages, errorItems } from "../ui.js";

const MODS = "&lt;Imperium install folder&gt;\\mods";

export async function mount(root) {
  let rules = null, result = null, busy = false, again = false, seq = 0;
  const mods = [];          // {key, name, text, info}; index 0 = lowest priority

  const rulesDrop = fileDrop({
    title: "1. Drop the game rules",
    hint: `<code>${MODS}\\_game_rules\\game_rules.json</code>. Export it in game (rules editor) after each game ` +
      `update. The merge compares every mod with it to find what the mod really changes.`,
    onFile: f => { rules = f; changed(); },
  });
  const modsDrop = fileDrop({
    title: "2. Add rulesets",
    hint: `Your own mods: <code>${MODS}\\&lt;mod id&gt;\\&lt;mod id&gt;.json</code><br>` +
      `Subscribed Workshop mods: <code>${MODS}\\workshop\\&lt;workshop number&gt;\\&lt;mod id&gt;.json</code><br>` +
      `Drop several at once, or one by one.`,
    multiple: true,
    onFile: addMod,
  });
  const list = h("ol.mod-list");
  const listNote = h("p.list-note");
  const nameIn = h("input", { type: "text", spellcheck: "false", placeholder: "automatic",
    oninput: () => changed() });
  const idNote = h("span.note");
  const outBox = h("div.out.hidden",
    h("button.primary", { type: "button", onclick: save_ }, "Download merged ruleset"),
    h("p.hint.where"));
  const panel = h("aside.panel", rulesDrop, modsDrop, list, listNote,
    h("div.row", h("label", "Name"), nameIn, idNote), outBox);

  const intro = h("div.msg.info", { html:
    "The game starts a new game with one ruleset. This tool combines several into a new one. Each mod is " +
    "applied in list order, and only what it changes is applied: galaxy settings from one mod, starting " +
    "options from another, techs from a third. <b>When two mods change the same value, the lower one in the " +
    "list wins</b>; the report lists every such clash. Tech unlock lists are merged item by item, so two mods " +
    "adding items to the same tech both keep theirs." });
  const msgs = h("div.msgs");
  const report = h("pre.report.hidden");
  root.append(h("div.tool-grid", panel, h("div.stage", intro, msgs, report)));
  changed();

  async function addMod(f) {
    let info;
    try {
      info = await py.call("rules_merge", "inspect", { text: f.text, name: f.name });
    } catch (e) { messages(msgs, errorItems(e)); return; }
    mods.push({ key: ++seq, name: f.name, text: f.text, info });
    changed();
  }

  function move(i, d) {
    const j = i + d;
    if (j < 0 || j >= mods.length) return;
    [mods[i], mods[j]] = [mods[j], mods[i]];
    changed();
  }

  function drawList() {
    list.replaceChildren(...mods.map((m, i) => h("li",
      h("span.pos", `${i + 1}.`),
      h("span.mod-name", m.info.display_name,
        h("span.mod-sub", [m.name, m.info.author && `by ${m.info.author}`].filter(Boolean).join(" · "))),
      h("span.btns",
        h("button", { type: "button", title: "Move up (lower priority)", disabled: i === 0,
          onclick: () => move(i, -1) }, "↑"),
        h("button", { type: "button", title: "Move down (higher priority)", disabled: i === mods.length - 1,
          onclick: () => move(i, 1) }, "↓"),
        h("button", { type: "button", title: "Remove", onclick: () => { mods.splice(i, 1); changed(); } }, "✕")))));
    listNote.textContent = mods.length > 1 ? "Applied top to bottom: lower mods win when two change the same value." : "";
  }

  function autoName() { return mods.map(m => m.info.display_name).join(" + "); }

  function changed() {
    drawList();
    const name = nameIn.value.trim() || autoName();
    idNote.textContent = name ? `Folder and file: ${modId(name)}` : "";
    result = null; outBox.classList.add("hidden"); report.classList.add("hidden");
    const items = [];
    if (!rules && mods.length) items.push({ level: "info", text: "Add the game rules file to merge." });
    else if (rules && mods.length < 2) items.push({ level: "info", text: "Add at least two rulesets." });
    messages(msgs, items);
    if (rules && mods.length >= 2) merge();
  }

  async function merge() {
    if (busy) { again = true; return; }
    busy = true;
    try {
      do {
        again = false;
        result = await py.call("rules_merge", "run", {
          rules_text: rules.text, mods: mods.map(m => ({ name: m.name, text: m.text })),
          display_name: nameIn.value.trim() });
      } while (again);
      report.textContent = result.report.join("\n"); report.classList.remove("hidden");
      const items = result.warnings.map(t => ({ level: "warn", text: t }));
      if (result.conflicts.length)
        items.unshift({ level: "warn", text: `${result.conflicts.length} value(s) are changed by more than one ` +
          `mod; the lower mod in the list wins. See the report, and reorder the mods if needed.` });
      messages(msgs, items);
      const id = result.mod_id;
      outBox.querySelector(".where").innerHTML =
        `Put the file into <code>${MODS}\\${esc(id)}\\</code> (a new folder named <b>${esc(id)}</b>), ` +
        `then pick <b>${esc(nameIn.value.trim() || autoName())}</b> when starting a new game.` +
        (result.icon_folders.length ? ` Copy the icon folders listed above into the same folder.` : "");
      outBox.classList.remove("hidden");
    } catch (e) {
      result = null;
      messages(msgs, errorItems(e));
    } finally {
      busy = false;
    }
  }

  function save_() {
    if (result) download(result.mod_id + ".json", result.mod_text);
  }
}

/** Same as rules_merge.mod_id_for in Python. */
function modId(name) {
  return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60) || "merged_rules";
}

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }
