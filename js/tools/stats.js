// Statistics tab: many saves of one game -> graphs comparing the empires over time.
import { py } from "../py.js";
import { h, download, messages, errorItems, cleanName, SAVES_PATH } from "../ui.js";
import { Axis, Chart, WarStrip, PALETTE, empireStyles, swatch, formatNumber, formatDelta } from "../chart.js";

const PER = [["", "whole empire"], ["colonies", "per colony"], ["pops", "per pop"]];
const SPEEDS = [1, 2, 5, 10, 20];       // playback, saves per second
const PER_GROUPS = ["Economy", "Orbital defence"];   // where dividing makes sense

const LINK = "#stats?from=";      // the page address of statistics that are read from the web

/** The address to download for a link somebody pasted: gist and GitHub pages lead to the file they show. */
export function fileUrl(link) {
  let url;
  try { url = new URL(link); } catch { throw new Error("That is not a complete link. It should start with https://"); }
  if (url.protocol !== "https:" && !(url.origin === globalThis.location?.origin)) throw new Error("The link has to start with https://");
  const path = url.pathname.replace(/\/+$/, "");
  const gist = url.hostname === "gist.github.com" && path.match(/^\/([^/]+)\/([0-9a-f]+)/);
  if (gist) return `https://gist.githubusercontent.com/${gist[1]}/${gist[2]}/raw`;
  const repo = url.hostname === "github.com" && path.match(/^\/([^/]+\/[^/]+)\/(?:blob|raw)\/(.+)/);
  if (repo) return `https://raw.githubusercontent.com/${repo[1]}/${repo[2]}`;
  if (url.hostname === "www.dropbox.com" || url.hostname === "dropbox.com") url.hostname = "dl.dropboxusercontent.com";
  return url.href;
}

const MAX_DOWNLOAD = 50e6;        // bytes; a shared game has a few MB at most
async function readText(answer) {
  const reader = answer.body.getReader(), parts = [];
  for (let size = 0; ;) {
    const { done, value } = await reader.read();
    if (done) return new Blob(parts).text();
    size += value.length;
    if (size > MAX_DOWNLOAD) { reader.cancel(); throw new Error("The file is too big to be shared statistics."); }
    parts.push(value);
  }
}

export async function mount(root) {
  const loader = h("div.stats-load"), msgs = h("div.msgs"), body = h("div.stats-body");
  let games = [], game = null, used = new Set(), data = null, busy = false, dispose = () => {}, buildNo = 0;
  const ui = { tab: "compare", metrics: ["colonies", null], per: ["", ""], shown: null, empire: null, zoom: null, table: false, othersView: true, typeYears: [null, null], at: null, playing: false, speed: 1 };

  // ---------------------------------------------------------------- loading files
  const files = h("input", { type: "file", accept: ".json,application/json", multiple: true, hidden: true });
  const folder = h("input", { type: "file", webkitdirectory: true, hidden: true });
  const progress = h("span.note");
  const clear = h("button.hidden", { type: "button", onclick: async () => {
    if (busy) return;
    await py.call("stats", "session_clear");
    opened = null; shared.replaceChildren();
    if (location.hash.startsWith(LINK)) history.replaceState(null, "", "#stats");
    messages(msgs, []); await refreshGames(null);
  } }, "Remove all saves");
  const drop = h("div.drop", h("span.drop-title", "Drop saves or whole folders here"),
    h("div.actions-left",
      h("button", { type: "button", onclick: () => files.click() }, "Choose files"),
      h("button", { type: "button", onclick: () => folder.click() }, "Choose a folder"), clear, progress),
    h("span.drop-hint", { html: `The more saves of a game, the finer the graphs. The <a href="#archiver">save archiver</a> collects them ` +
      `while you play. Saves are in <code>${SAVES_PATH}</code>, the archive in <code>savearchive</code> next to it.` }), files, folder);

  // ---------------------------------------------------------------- statistics from a link
  let opened = null;
  const shared = h("div.row-flex");
  const linkBox = h("input.grow", { type: "url", placeholder: "https://…", "aria-label": "Link to an exported file" });
  const linkForm = h("form.row-flex.stats-link", { onsubmit: e => {
    e.preventDefault();
    const link = linkBox.value.trim();
    if (!link || busy) return;
    const hash = LINK + encodeURIComponent(link);
    opened = null;                                          // the same link again: try again
    if (location.hash === hash) openLink(); else location.hash = hash;      // the second one calls openLink
  } }, h("span.muted", "Or open a link"), linkBox, h("button", { type: "submit" }, "Open"));
  async function openLink() {
    if (!location.hash.startsWith(LINK) || busy) return;
    let link = location.hash.slice(LINK.length);
    try { link = decodeURIComponent(link); } catch { /* typed by hand */ }
    if (link === opened) return;
    opened = link; linkBox.value = link; shared.replaceChildren(); messages(msgs, []);
    let text;
    busy = true; progress.textContent = "Downloading…";
    try {
      const url = fileUrl(link);
      const answer = await fetch(url, { referrerPolicy: "no-referrer", credentials: "omit" }).catch(() => {
        throw new Error("The file could not be downloaded. Either the link is wrong, or that site doesn't let other pages read its files. Gists (gist.github.com) and Dropbox links work.");
      });
      if (!answer.ok) throw new Error(`The file could not be downloaded: the site answered ${answer.status}${answer.status === 404 ? " (not found)" : ""}.`);
      text = await readText(answer);
    } catch (e) { messages(msgs, [{ level: "error", text: e.message }]); return; }
    finally { busy = false; progress.textContent = ""; }
    const before = new Map(games.map(g => [g.id, g.saves.length]));
    if (!await load([{ name: "linked file.json", text: async () => text }], true)) return;
    const fresh = games.find(g => g.saves.length > (before.get(g.id) || 0));
    if (fresh && fresh !== game) await selectGame(fresh);
    const copy = h("button.small", { type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(location.href.split("#")[0] + LINK + encodeURIComponent(link)); copy.textContent = "Copied"; }
      catch { copy.textContent = "Copy it from the address bar"; }
      setTimeout(() => { copy.textContent = "Copy link to these graphs"; }, 2000);
    } }, "Copy link to these graphs");
    shared.replaceChildren(h("span.note", "Opened from ", h("a", { href: new URL(link).href, target: "_blank", rel: "noreferrer" }, new URL(link).hostname), "."), copy);
  }
  addEventListener("hashchange", openLink);

  for (const input of [files, folder]) input.addEventListener("change", () => { const f = [...input.files]; input.value = ""; load(f); });
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async e => {
    e.preventDefault(); drop.classList.remove("over");
    const entries = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    load(entries.length ? (await Promise.all(entries.map(walk))).flat() : [...e.dataTransfer.files]);
  });
  async function walk(entry) {
    if (entry.isFile) return [await new Promise((ok, no) => entry.file(ok, no))];
    const reader = entry.createReader(), out = [];
    for (;;) {                                              // a reader returns at most 100 entries at a time
      const part = await new Promise((ok, no) => reader.readEntries(ok, no));
      if (!part.length) break;
      out.push(...(await Promise.all(part.map(walk))).flat());
    }
    return out;
  }

  async function load(list, linked = false) {
    if (busy) return;
    list = list.filter(f => /\.json$/i.test(f.name) && f.name !== "archive-info.json");
    if (!list.length) { messages(msgs, [{ level: "warn", text: "No .json files in there." }]); return; }
    busy = true; messages(msgs, []);
    const failed = []; let added = 0, again = 0;
    for (const [i, f] of list.entries()) {
      progress.textContent = `Reading ${i + 1} of ${list.length}…`;
      try {
        const n = await py.call("stats", "session_add", { text: await f.text(), name: f.name, linked });
        n ? added += n : again++;
      } catch (e) { failed.push(`${f.name}: ${e.message}`); }
    }
    progress.textContent = "";
    const notes = [];
    if (failed.length) notes.push({ level: "warn", text: `${failed.length} file${failed.length > 1 ? "s were" : " was"} skipped. ` + failed.slice(0, 3).join(" ") + (failed.length > 3 ? " …" : "") });
    if (again) notes.push({ level: "info", text: `${again} file${again > 1 ? "s were" : " was"} already loaded.` });
    messages(msgs, notes);
    busy = false;
    if (added) await refreshGames(game && game.id);
    return !failed.length;
  }

  // ---------------------------------------------------------------- which game, which saves
  const gameBox = h("div.stats-game");
  async function refreshGames(keep) {
    games = await py.call("stats", "session_games");
    clear.classList.toggle("hidden", !games.length);
    if (!games.length) { game = null; gameBox.replaceChildren(); dispose(); body.replaceChildren(); return; }
    await selectGame(games.find(g => g.id === keep) || games[0]);
  }
  async function selectGame(g) {
    if (!game || game.id !== g.id) { ui.shown = null; ui.empire = null; ui.zoom = null; ui.typeYears = [null, null]; }
    game = g;
    used = new Set(g.saves.filter(x => x.used).map(x => x.index));
    drawGame(); await rebuild();
  }
  /** Redraws the list of saves. `keep` is the number of the save just clicked: it stays in place and focused. */
  function drawGame(open = false, keep = null) {
    const spot = () => { const tr = gameBox.querySelector(`tr[data-save="${keep}"]`); return tr && { tr, top: tr.getBoundingClientRect().top }; };
    const list = gameBox.querySelector(".saves .scroll"), scrolled = list ? list.scrollTop : 0;
    const before = keep == null ? null : spot(), control = document.activeElement && document.activeElement.localName;
    const pickGame = games.length > 1
      ? h("select", { "aria-label": "Game", onchange: e => selectGame(games[e.target.value]) },
        games.map((g, i) => h("option", { value: i, selected: g === game }, `${g.label} (${g.saves.length} saves)`)))
      : h("b", game.label);
    const left = game.saves.length - used.size;
    const rows = game.saves.map(x => {
      const twin = game.saves.some(y => y !== x && y.day === x.day);
      const why = used.has(x.index) ? (twin ? "used for this year" : "") : twin ? "another save of this year" : "not used";
      return h("tr" + (used.has(x.index) ? "" : ".unused"), { "data-save": x.index },
        h("td", h("label.check", h("input", { type: "checkbox", checked: used.has(x.index), onchange: e => {
          if (e.target.checked) {
            game.saves.filter(y => y.day === x.day).forEach(y => used.delete(y.index));
            used.add(x.index);
          } else used.delete(x.index);
          drawGame(true, x.index); rebuild();
        } }), String(x.day))),
        h("td", x.date.replace("T", " ")), h("td", x.name), h("td.why", why),
        h("td", h("button.small", { type: "button", title: "Use this save and the ones that were played before it", onclick: async () => {
          used = new Set(await py.call("stats", "session_run", { last: x.index }));
          drawGame(true, x.index); rebuild();
        } }, "Use run up to here")));
    });
    const reset = h("button.small", { type: "button", onclick: () => selectGame(game) }, "Back to the run played last");
    gameBox.replaceChildren(h("div.row-flex", h("span.muted", "Game"), pickGame),
      left ? h("div.msg.info", `${left} of ${game.saves.length} saves ${left > 1 ? "are" : "is"} not used: each year can have only one save, and ` +
        "after a reload only the run you played last counts. You can choose differently in the list of saves.") : "",
      h("details.saves", { open }, h("summary", `Saves: ${used.size} of ${game.saves.length} used`),
        h("div.scroll", h("table.data", h("thead", h("tr", ["Year", "Saved", "File", "", ""].map(t => h("th", t)))), h("tbody", rows))), reset));
    if (!before) return;
    gameBox.querySelector(".saves .scroll").scrollTop = scrolled;
    const after = spot();
    scrollBy(0, after.top - before.top);                    // a message above the list may have moved it
    after.tr.querySelector(control === "input" ? "input" : "button").focus({ preventScroll: true });
  }

  let building = false, again = false;
  async function rebuild() {                                // many quick clicks: skip to the newest choice
    if (building) { again = true; return; }
    building = true;
    try { do { again = false; await buildNow(); } while (again); } finally { building = false; }
  }
  async function buildNow() {
    const no = ++buildNo;
    let built;
    try { built = await py.call("stats", "session_build", { indexes: [...used] }); }
    catch (e) { if (no === buildNo) { dispose(); body.replaceChildren(); messages(msgs, errorItems(e)); } return; }
    if (no !== buildNo) return;
    if (again) return;
    data = built; ui.at = null; ui.playing = false;
    data.names = Object.fromEntries(data.empires.map(e => [e.id, e.name]));
    data.styles = empireStyles(data.empires);
    const ids = data.empires.map(e => e.id);
    ui.shown = new Set(ui.shown ? ids.filter(id => ui.shown.has(id)) : ids);
    if (!ids.includes(ui.empire)) ui.empire = data.player;
    ui.metrics = ui.metrics.map((m, i) => data.metrics.some(x => x.key === m) ? m : i ? null : data.metrics[0].key);
    render();
  }

  // ---------------------------------------------------------------- shared pieces
  const metric = key => data.metrics.find(m => m.key === key);
  function valuesOf(key, per, id) {
    const row = data.series[key][id];
    if (!per) return row;
    return row.map((v, i) => { const n = data.series[per][id][i]; return v == null || !n ? null : v / n; });
  }
  const yearLine = i => h("div.tip-head", h("b", `Year ${data.days[i]}`),
    h("span", ` saved ${data.saves[i].date.slice(0, 10)}`, i ? `, change since ${data.days[i - 1]}` : ""));
  function tipTable(i, rows, decimals) {       // rows: [{style, name, values, strong, note}]
    return h("table", rows.map(r => [
      h("tr" + (r.strong ? ".strong" : ""), h("td", r.style ? swatch(r.style) : "", r.name), h("td.n", formatNumber(r.values[i], decimals)),
        h("td.n.d", i ? formatDelta(r.values[i], r.values[i - 1], decimals) : "")),
      r.note ? h("tr.tip-note", h("td", { colspan: 3 }, r.note)) : null]).flat().filter(Boolean));
  }

  function render() {
    dispose();
    body.style.minHeight = body.offsetHeight + "px";        // the page must not jump while the graphs are redrawn
    requestAnimationFrame(() => requestAnimationFrame(() => { body.style.minHeight = ""; }));
    body.replaceChildren();
    const axis = new Axis(data.days), parts = [];
    const reset = h("button.small", { type: "button", onclick: () => axis.reset() }, "Show all years");
    const zoomNote = h("span.note", "Drag across a graph to zoom in, double-click to zoom out.");
    const sync = () => {
      reset.classList.toggle("hidden", !axis.zoomed);
      ui.zoom = axis.zoomed ? [axis.lo, axis.hi] : null;
    };
    if (ui.zoom) axis.zoom(...ui.zoom);
    if (ui.at != null) axis.show(ui.at);
    axis.on(sync); sync();
    const tab = (id, text) => h("button.seg" + (ui.tab === id ? ".on" : ""), { type: "button", onclick: () => { ui.tab = id; render(); } }, text);
    const save = kind => async () => {
      try {
        const text = await py.call("stats", "session_export", { indexes: [...used], kind });
        const name = cleanName(`imperium_stats_${data.player}_${data.days[0]}-${data.days[data.days.length - 1]}`);
        download(`${name}.${kind}`, text, kind === "csv" ? "text/csv" : "application/json");
      } catch (e) { messages(msgs, errorItems(e)); }
    };
    body.append(h("div.stats-bar", h("div.segs", tab("compare", "Compare empires"), tab("empire", "Single empire")), zoomNote, reset,
      h("span.grow"),
      h("button.small", { type: "button", title: "One row per save and empire, for spreadsheets", onclick: save("csv") }, "Export CSV"),
      h("button.small", { type: "button", title: "One small file with all graphs of this game. Others can drop it in here, or you upload it and share a link.", onclick: save("json") }, "Export to share")));
    if (data.days.length > 2) body.append(player(axis, parts));
    body.append(ui.tab === "compare" ? compareView(axis, parts) : empireView(axis, parts));
    dispose = () => parts.forEach(p => p.destroy());
  }

  /** Adds the saves to the graphs one after the other, to watch the game unfold. */
  function player(axis, parts) {
    const last = data.days.length - 1;
    let timer = null;
    const button = h("button.play", { type: "button", onclick: () => {
      ui.playing = !ui.playing;
      if (ui.playing && (ui.at == null || ui.at >= last)) show(0);
      tick(); label();
    } });
    const slider = h("input.grow", { type: "range", min: 0, max: last, value: ui.at ?? last, "aria-label": "Show the saves up to this one",
      oninput: e => { ui.playing = false; show(+e.target.value); tick(); label(); } });
    const year = h("b.play-year");
    const speed = h("select", { "aria-label": "Playback speed", onchange: e => { ui.speed = +e.target.value; tick(); } },
      SPEEDS.map(n => h("option", { value: n, selected: n === ui.speed }, `${n} save${n > 1 ? "s" : ""} per second`)));
    function label() {
      button.textContent = ui.playing ? "❚❚ Pause" : "▶ Play";
      year.textContent = `Year ${data.days[ui.at ?? last]}`;
      slider.setAttribute("aria-valuetext", year.textContent);
    }
    function show(i) { ui.at = i >= last ? null : i; slider.value = i; axis.show(ui.at); }
    function tick() {
      clearTimeout(timer);
      if (ui.playing) timer = setTimeout(() => {
        show((ui.at ?? last) + 1);
        if (ui.at == null) ui.playing = false;
        tick(); label();
      }, 1000 / ui.speed);
    }
    parts.push({ destroy: () => clearTimeout(timer) });
    label(); tick();
    return h("div.player", button, slider, year, speed);
  }

  // ---------------------------------------------------------------- compare empires
  function compareView(axis, parts) {
    const box = h("div.compare"), chips = h("div.chips"), strip = new WarStrip(axis), stripBox = h("div.panel");
    const charts = [];
    const panels = h("div.compare-charts");
    parts.push(strip);

    const quick = (text, pick) => h("button.small", { type: "button", onclick: () => { ui.shown = new Set(pick()); update(); } }, text);
    function drawChips() {
      chips.replaceChildren(
        quick("All", () => data.empires.map(e => e.id)),
        quick("Top 5 + me", () => {
          const last = id => { const v = valuesOf(ui.metrics[0], ui.per[0], id); return v[v.length - 1] ?? -Infinity; };
          return [data.player, ...data.empires.map(e => e.id).sort((a, b) => last(b) - last(a)).slice(0, 5)];
        }),
        quick("Only met", () => [data.player, ...data.met]), quick("Only me", () => [data.player]),
        ...data.empires.map(e => h("button.chip" + (ui.shown.has(e.id) ? ".on" : ""), { type: "button", "aria-pressed": String(ui.shown.has(e.id)),
          onclick: () => { ui.shown.has(e.id) ? ui.shown.delete(e.id) : ui.shown.add(e.id); update(); } },
          swatch(data.styles[e.id]), e.name + (e.alive ? "" : " ✕"))));
    }

    function chartPanel(slot) {
      const chart = new Chart(axis, { height: slot ? 280 : 400, label: "Graph of the empires over time" });
      parts.push(chart);
      const groups = [...new Set(data.metrics.map(m => m.group))];
      const select = h("select", { "aria-label": "What to show", onchange: e => { ui.metrics[slot] = e.target.value; update(); } },
        groups.map(g => h("optgroup", { label: g }, data.metrics.filter(m => m.group === g).map(m =>
          h("option", { value: m.key, selected: m.key === ui.metrics[slot] }, m.label)))));
      const per = h("select", { "aria-label": "Divide by", onchange: e => { ui.per[slot] = e.target.value; update(); } },
        PER.map(([v, t]) => h("option", { value: v, selected: v === ui.per[slot] }, t)));
      const help = h("span.note");
      const table = h("div.scroll.hidden");
      const second = slot
        ? h("button.small", { type: "button", onclick: () => { ui.metrics[1] = null; render(); } }, "Remove")
        : ui.metrics[1] ? "" : h("button.small", { type: "button", onclick: () => { ui.metrics[1] = ui.metrics[0] === "power" ? "colonies" : "power"; render(); } }, "Add a second graph");
      const asTable = slot ? "" : h("button.small", { type: "button", onclick: () => { ui.table = !ui.table; update(); } }, "Table");
      panels.append(h("div.panel", h("div.row-flex", select, per, help, h("span.grow"), asTable, second), chart.el, table));
      charts.push(() => {
        const m = metric(ui.metrics[slot]), divisible = PER_GROUPS.includes(m.group);
        per.classList.toggle("hidden", !divisible);
        const by = divisible ? ui.per[slot] : "", decimals = by ? 2 : m.decimals;
        help.textContent = m.help;
        const list = data.empires.filter(e => ui.shown.has(e.id)).map(e => ({ id: e.id, name: e.name, ...data.styles[e.id],
          width: e.id === data.player ? 3.5 : 1.8, values: valuesOf(m.key, by, e.id) }))
          .filter(x => x.values.some(v => v != null))
          .sort((a, b) => (a.id === data.player) - (b.id === data.player));         // mine on top
        chart.set({ kind: "line", labels: true, step: decimals ? 0 : 1, series: list, tooltip: (i, near) => [yearLine(i),
          tipTable(i, list.filter(x => x.values[i] != null).sort((a, b) => b.values[i] - a.values[i]).map(x => ({
            style: x, name: x.name, values: x.values, strong: x.id === near || (near == null && x.id === data.player),
            note: ["colonies", "systems"].includes(m.key) && (x.id === near || list.length <= 5) ? data.notes[x.id][i] : "" })), decimals)] });
        if (slot) return;
        table.classList.toggle("hidden", !ui.table);
        if (ui.table) {
          const cols = [...list].reverse();
          table.replaceChildren(h("table.data", h("thead", h("tr", h("th", "Year"), cols.map(x => h("th.n", x.name)))),
            h("tbody", data.days.map((d, i) => h("tr", h("td", String(d)), cols.map(x => h("td.n", formatNumber(x.values[i], decimals))))))));
        }
      });
    }

    function update() {
      drawChips();
      charts.forEach(f => f());
      strip.set({ styles: data.styles, names: data.names,
        wars: [...(data.imperium ? [imperiumBar(data.imperium)] : []),
          ...data.wars.filter(w => ui.shown.has(w.a) || ui.shown.has(w.b)).map(w => ({ ...w, tip: () => warTip(w) }))],
        events: data.events.filter(e => !e.empires.length || e.empires.some(x => ui.shown.has(x))) });
    }
    chartPanel(0);
    if (ui.metrics[1]) chartPanel(1);
    stripBox.append(strip.el, h("p.hint", "Wars of the shown empires: top stripe is who declared it, bottom stripe is the target. A declared Imperium (♛) comes first: the throne on top, everyone against it below. " +
      "Events: ◆ Senate formed, ⚑ capital taken, ✕ empire gone, ♛ Imperium declared, ★ victory, ● several."));
    box.append(chips, panels, stripBox);
    update();
    return box;
  }
  function imperiumBar(m) {
    const n = data.names, list = ids => ids.map(x => n[x]).join(", ");
    return { a: m.declarer, b: m.against.length ? m.against : m.declarer, start: m.start, end: m.end,
      label: `♛ Imperium of ${n[m.declarer]} → ${list(m.against) || "nobody"}`,
      tip: () => [h("div.tip-head", h("b", `♛ Imperium of ${n[m.declarer]}`)),
        h("div", `Declared in ${m.start}`, m.open ? ", still standing" : `, decided by ${m.end}`),
        m.submitted.length ? h("div", `Submitted: ${list(m.submitted)}`) : "", h("div", `Against it: ${list(m.against) || "nobody"}`)] };
  }
  function warTip(w) {
    const n = data.names;
    return [h("div.tip-head", h("b", `${n[w.a]} → ${n[w.b]}`)),
      h("div", w.by ? `Declared by ${n[w.by]} in ${w.start}` : `Started in ${w.start}`, w.open ? ", still going on" : `, over by ${w.end}`),
      h("div", `Kills: ${n[w.a]} ${w.kills[0]}, ${n[w.b]} ${w.kills[1]}`)];
  }

  // ---------------------------------------------------------------- one empire
  function empireView(axis, parts) {
    const id = ui.empire, d = data.detail[id], S = key => data.series[key][id], grid = h("div.empire-grid");
    const select = h("select", { "aria-label": "Empire", onchange: e => { ui.empire = e.target.value; render(); } },
      data.empires.map(e => h("option", { value: e.id, selected: e.id === id }, e.name + (e.alive ? "" : " (gone)"))));
    const some = row => row.some(v => v);
    const colored = list => list.map(([name, values, extra], k) => ({ id: name, name, values, color: PALETTE[k % PALETTE.length], ...extra }));

    const grouped = key => data.groups[key].map((name, k) => ({ id: name, name, values: d[key][name] || [], color: PALETTE[k] }));

    function card(title, kind, list, { decimals = 0, note = "", labels = false, tools = "", total = false, height } = {}) {
      list = list.filter(x => x.values.some(v => v != null));
      const panel = h("div.panel", h("div.row-flex", h("h3", title), h("span.grow"), tools), note ? h("p.hint", note) : "");
      grid.append(panel);
      if (!list.some(x => some(x.values))) { panel.append(h("p.hint", "Nothing in these saves.")); return; }
      const chart = new Chart(axis, { height: height || 230, label: `${title}, ${data.names[id]}` });
      parts.push(chart); panel.append(chart.el);
      chart.set({ kind, labels, series: list, step: decimals ? 0 : 1, tooltip: (i, near) => {
        const rows = (kind === "line" ? [...list].sort((a, b) => (b.values[i] ?? -1e9) - (a.values[i] ?? -1e9)) : [...list].reverse())
          .filter(x => x.values[i] != null).map(x => ({ style: x, name: x.name, values: x.values, strong: x.id === near }));
        if (total) rows.push({ name: "Total", strong: true, values: data.days.map((_, j) => list.reduce((t, x) => t + (x.values[j] || 0), 0)) });
        return [yearLine(i), tipTable(i, rows, decimals)];
      } });
    }

    card("Pops", "stack", colored([["Working", S("working")], ["Idle", S("idle")], ["Ship crews", d.crew], ["Carried as cargo", d.cargo]]), { total: true });
    card("Colonies and systems", "line", colored([["Colonies", S("colonies")], ["Systems", S("systems")]]));
    card("Output per year", "line", colored([["Industry", S("industry")], ["Research", S("research")], ["Prosperity", S("prosperity")]]), { decimals: 1 });
    card("Research", "line", colored([["Value of known techs", S("tech_value")], ["Research made (estimate)", S("research_made"), { dash: "7 4" }]]),
      { note: "Known techs above research made: discounts from treaties and discoveries, or gaps between saves." });
    card("Influence per year", "line", colored([["Income", S("ip_income")], ["Capacity", S("ip_capacity")], ["Spent", S("ip_spent")]]),
      { note: "Income above the capacity is lost. Income and capacity are calculated; war reparations are missing." });
    card("IP by action", "stack", grouped("spend"), { decimals: 1, total: true,
      note: id === data.player ? "Your unspent espionage IP counts as counter-espionage." : "" });
    card("Ships by size", "stack", colored(["tiny", "small", "medium", "large", "giant"].map(z => [z[0].toUpperCase() + z.slice(1), S("ships_" + z)])), { total: true });
    card("Fleet power", "line", colored([["Fleet power", S("power")]]));
    const perColony = key => S(key).map((v, i) => v == null || !S("colonies")[i] ? null : v / S("colonies")[i]);
    const defence = value => colored([["Battery firepower", value("def_fire")], ["Shield strength", value("def_shield")]]);
    card("Orbital defences", "line", defence(S), { note: "Firepower: damage per combat round if every shot hits. Shields: damage they can still absorb." });
    card("Orbital defences, average per colony", "line", defence(perColony), { decimals: 1 });
    card("Batteries and shields", "stack", colored([d.shields, d.batteries].flatMap(x => Object.keys(x).sort().map(name => [name, x[name]]))), { total: true });
    const gone = S("ships_gone"), war = S("warships_gone");
    card("Ships gained and gone between saves", "bars", colored([["Gained", S("ships_built")], ["Warships gone", war.map(v => v == null ? null : -v)],
      ["Other ships gone", gone.map((v, i) => v == null ? null : war[i] - v)]]), { note: "Gone: destroyed, scrapped or used up, for example to found a colony." });
    card("Veterancy (XP)", "line", colored([["Best ship", S("xp_best")], ["Average warship", S("xp")]]), { decimals: 1, note: "Ranks: Green 25, Regular 60, Veteran 130, Elite 300." });
    card("Buildings", "stack", grouped("buildings"), { total: true, note: "Building tiles: a large building covers several. Orbitals count as one." });

    const relations = other => ui.othersView ? d.relations[other] : data.detail[other].relations[id];
    const flip = h("button.small", { type: "button", onclick: () => { ui.othersView = !ui.othersView; render(); } }, "Turn around");
    card(ui.othersView ? `How others see ${data.names[id]}` : `How ${data.names[id]} sees others`, "line",
      data.empires.filter(e => e.id !== id && relations(e.id)).map(e => ({ id: e.id, name: e.name, ...data.styles[e.id], values: relations(e.id) })),
      { labels: true, tools: flip, height: 300, note: "Warmth, from −100 to 100. From 20 up treaties pay more, from −20 down less." });

    const cols = (...t) => h("thead", h("tr", t.map(([x, n]) => h("th" + (n ? ".n" : ""), x))));

    // building types in two years to choose; null: the first and the last save
    const types = h("div.scroll");
    function drawTypes() {
      const at = ui.typeYears.map((day, k) => { const i = data.days.indexOf(day); return i >= 0 ? i : k ? data.days.length - 1 : 0; });
      const year = k => h("select", { "aria-label": k ? "Second year" : "First year", onchange: e => {
        ui.typeYears[k] = data.days[e.target.value]; drawTypes(); types.querySelectorAll("select")[k].focus();
      } }, data.days.map((day, i) => h("option", { value: i, selected: i === at[k] }, String(day))));
      const rows = d.types.filter(t => at.some(i => t.counts[i])).sort((a, b) => b.counts[at[1]] - a.counts[at[1]]);
      types.replaceChildren(h("table.data", cols(["Building"], ["Kind"], [year(0), 1], [year(1), 1]),
        h("tbody", rows.map(t => h("tr", h("td", t.name), h("td", t.group), ...at.map(i => h("td.n", String(t.counts[i]))))))));
    }
    drawTypes();
    grid.append(
      h("div.panel", h("h3", "Technologies in order"), h("div.scroll", h("table.data", cols(["Known by year"], ["Technology"], ["Research cost", 1]),
        h("tbody", d.techs.map(t => h("tr", h("td", t.after == null ? `${t.by} or before` : `${t.after} to ${t.by}`), h("td", t.name), h("td.n", formatNumber(t.cost)))))))),
      h("div.panel", h("h3", "Wars"), h("div.scroll", h("table.data", cols(["Years"], ["Against"], ["Declared by"], ["Kills", 1], ["Losses", 1]),
        h("tbody", data.wars.filter(w => w.a === id || w.b === id).map(w => { const k = w.a === id ? 0 : 1; return h("tr",
          h("td", `${w.start} to ${w.open ? "now" : w.end}`), h("td", data.names[k ? w.a : w.b]), h("td", w.by ? data.names[w.by] : ""),
          h("td.n", String(w.kills[k])), h("td.n", String(w.kills[1 - k]))); }))))),
      h("div.panel", h("h3", "Building types"), h("p.hint", "Building tiles in two years of your choice."), types));
    return h("div", h("div.row-flex.empire-pick", h("span.muted", "Empire"), swatch(data.styles[id]), select), grid);
  }

  loader.append(h("div.msg.warn", { html: "<b>Spoilers:</b> this shows what every empire does, including the ones you haven't met or spied on." }), drop, linkForm,
    h("p.hint", { html: "To share a game: press <b>Export to share</b>, upload the file to Dropbox or as a " +
      `<a href="https://gist.github.com" target="_blank" rel="noreferrer">gist</a> and open its public link here. You get a link to the graphs.` }),
    shared, msgs, gameBox);
  root.append(loader, body);
  openLink();
}
