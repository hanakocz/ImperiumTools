// Save archiver tab: download links and setup steps for the Windows script in archiver/.
import { h, SAVES_PATH } from "../ui.js";
import { VERSION } from "../version.js";

const CMD = "ImperiumSaveArchiver.cmd";
const PS1 = "ImperiumSaveArchiver.ps1";
const SOURCE = "https://github.com/hanakocz/ImperiumTools/blob/main/archiver/" + PS1;
const ARCHIVE_PATH = SAVES_PATH.replace(/saves$/, "savearchive");

export function mount(root) {
  const link = name => h("a.button", { href: `archiver/${name}?v=${VERSION}`, download: name }, name);

  const line = h("code.copy-line");
  const folder = h("input", { type: "text", spellcheck: "false", placeholder: "C:\\Tools\\Imperium", oninput: update });
  const copy = h("button", { type: "button", onclick: async () => {
    try { await navigator.clipboard.writeText(line.textContent); copy.textContent = "Copied"; }
    catch { copy.textContent = "Select and copy it"; }
    setTimeout(() => { copy.textContent = "Copy"; }, 2000);
  } }, "Copy");
  function update() {
    const dir = (folder.value.trim() || folder.placeholder).replace(/^"|"$/g, "").replace(/[\\/]+$/, "");
    line.textContent = `"${dir}\\${CMD}" %command%`;
  }
  update();

  const steps = h("ol.steps",
    h("li", h("b", "Download both files"), " into the same folder.", h("div.actions-left", link(CMD), link(PS1))),
    h("li", h("b", "Tell Steam to start it with the game."), " Enter the folder you used:", folder,
      h("div.actions-left", line, copy),
      h("p.hint", "In Steam: right-click Imperium, Properties, General. Paste the line into Launch Options.")),
    h("li", h("b", "Play."), " A minimised window shows every copied save and closes with the game. Your archive is here:",
      h("div.actions-left", h("code.copy-line", ARCHIVE_PATH))));

  root.append(h("div.tool-guide",
    h("div.panel", steps,
      h("p.hint", "Use the Steam overlay (Shift+Tab)? It doesn't work when the game starts this way. Skip step 2 and always start the game " +
        "by double-clicking the .cmd file instead. The Launch Options have to be empty, so delete the line if you entered it before. You can make a shortcut to it on your desktop.")),
    h("div.msg.info", { html:
      "<b>What it does:</b> the game keeps only the last 3 autosaves. While you play, the script copies every " +
      "autosave and manual save into a folder per game, named by the day in the game." }),
    h("div.msg.info", { html:
      "<b>What it never does:</b> change, move or delete a save, overwrite an archived file, use the internet or " +
      `ask for admin rights. It is one short script with comments: <a href="${SOURCE}">read it on GitHub</a>.` }),
    h("div.msg.warn", { html:
      "Windows only. The archive grows with every save: a long game on a big map can take several hundred MB." })));
}
