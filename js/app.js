// Page shell: tabs (one per tool, addressed by #hash), Python status, lazy-loaded tool modules.
// To add a tool: write js/tools/<id>.js exporting mount(root), and add it to TOOLS.
import { py } from "./py.js";
import { h } from "./ui.js";
import { VERSION } from "./version.js";

const TOOLS = [
  { id: "galaxy", title: "Galaxy reshaper",
    blurb: "Lay out a save's galaxy as a flat disc or spiral, with new starlanes, evenly spread players and fairly placed wardens." },
  { id: "mod-update", title: "Mod updater",
    blurb: "Bring a game in progress up to date with the current version of the mod it was started with." },
  { id: "rules-merge", title: "Ruleset merger",
    blurb: "Combine several rulesets (mods) into one new mod, so you can start a game with all of them." },
  { id: "stats", title: "Statistics",
    blurb: "Compare how the empires of a game grow over time, from a series of its saves." },
  { id: "archiver", title: "Save archiver",
    blurb: "A small Windows script that keeps every autosave of your games, instead of only the last three." },
];

const nav = document.getElementById("tabs");
const main = document.getElementById("tool");
const mounted = new Map();

for (const t of TOOLS)
  nav.append(h("a.tab", { href: "#" + t.id, "data-id": t.id }, t.title));

async function show() {
  const id = location.hash.slice(1).split("?")[0];       // a tool may keep its own options after a "?"
  const tool = TOOLS.find(t => t.id === id) || TOOLS[0];
  nav.querySelectorAll(".tab").forEach(a => a.classList.toggle("active", a.dataset.id === tool.id));
  for (const [k, el] of mounted) el.hidden = k !== tool.id;
  document.title = `${tool.title} · ImperiumTools`;
  if (!mounted.has(tool.id)) {
    const root = h("section.tool", h("p.blurb", tool.blurb));
    mounted.set(tool.id, root); main.append(root);
    const mod = await import(`./tools/${tool.id}.js?v=${VERSION}`);
    await mod.mount(root);
  }
}
addEventListener("hashchange", show);
show();

const status = document.getElementById("py-status");
py.onStatus(s => {
  status.dataset.state = s.status;
  status.textContent = s.status === "ready" ? "Python ready" : s.status === "failed"
    ? "Python failed to load: " + s.detail : s.detail || "Loading Python…";
});
