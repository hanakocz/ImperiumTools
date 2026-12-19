// Small SVG charts over game years: lines, stacked areas, bars, and a strip of wars and events.
// Charts that share an Axis zoom together and show the same year while hovering.
import { h } from "./ui.js";

export const PALETTE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const SURFACE = [13, 22, 32];           // --panel
const LEFT = 58, TOP = 10, BOTTOM = 24;

function s(tag, attrs, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}

export function formatNumber(v, decimals = 0) {
  if (v == null) return "–";
  return v.toLocaleString("en-US", { maximumFractionDigits: Math.abs(v) >= 1000 ? 0 : decimals });
}
function shortNumber(v) {
  const a = Math.abs(v);
  return a >= 1e6 ? +(v / 1e6).toFixed(2) + "M" : a >= 1e4 ? +(v / 1e3).toFixed(1) + "k" : +v.toFixed(2) + "";
}
export function formatDelta(now, before, decimals = 0) {
  if (now == null || before == null) return "";
  const d = now - before;
  if (Math.abs(d) < 0.5 / 10 ** decimals) return "±0";
  return (d > 0 ? "+" : "−") + formatNumber(Math.abs(d), decimals);
}

// ---------------------------------------------------------------- empire colours
const lin = c => (c /= 255) <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
const lum = c => .2126 * lin(c[0]) + .7152 * lin(c[1]) + .0722 * lin(c[2]);
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
function oklab(c) {
  const [r, g, b] = c.map(lin);
  const l = Math.cbrt(.4122 * r + .5363 * g + .0815 * b), m = Math.cbrt(.2119 * r + .6807 * g + .1074 * b),
    n = Math.cbrt(.0883 * r + .2817 * g + .63 * b);
  return [.2105 * l + .7936 * m - .0041 * n, 1.978 * l - 2.4286 * m + .4506 * n, .0259 * l + .7828 * m - .8087 * n];
}
/** The game's colours, lightened where they would be too dark to see. Look-alikes get a dashed line. */
export function empireStyles(empires) {
  const out = {}, seen = [];
  for (const e of empires) {
    let c = e.color.map(v => v * 255);
    while (contrast(c, SURFACE) < 3.2) c = c.map(v => v + (255 - v) * .08);
    const lab = oklab(c), twin = seen.find(o => Math.hypot(...o.lab.map((v, i) => v - lab[i])) < .07 && !o.dash);
    out[e.id] = { color: `rgb(${c.map(Math.round).join(",")})`, dash: twin ? "7 4" : null };
    seen.push({ lab, dash: !!twin });
  }
  return out;
}

// ---------------------------------------------------------------- shared years
export class Axis {
  constructor(days) {
    this.days = days;
    this.pad = days.length > 1 ? 0 : 5;
    this.listeners = new Set();
    this.hoverIndex = null;
    this.until = null;              // playback: number of the last save to show, null for all
    this.full = [days[0] - this.pad, days[days.length - 1] + this.pad];
    [this.lo, this.hi] = this.full;
  }
  on(f) { this.listeners.add(f); return () => this.listeners.delete(f); }
  zoom(lo, hi) {
    lo = Math.max(this.full[0], lo); hi = Math.min(this.full[1], hi);
    if (hi - lo < 2) return;
    this.lo = lo; this.hi = hi; this.listeners.forEach(f => f("zoom"));
  }
  reset() { this.zoom(...this.full); }
  show(until) {
    this.until = until;
    if (until != null && this.hoverIndex > until) this.hoverIndex = null;
    this.listeners.forEach(f => f("zoom"));
  }
  shown(i) { return this.until == null || i <= this.until; }
  get zoomed() { return this.lo > this.full[0] || this.hi < this.full[1]; }
  hover(i) { if (i !== this.hoverIndex) { this.hoverIndex = i; this.listeners.forEach(f => f("hover")); } }
  nearest(x) {
    let best = null;
    this.days.forEach((d, i) => {
      if (this.shown(i) && d >= this.lo && d <= this.hi && (best == null || Math.abs(d - x) < Math.abs(this.days[best] - x))) best = i;
    });
    return best;
  }
}

// ---------------------------------------------------------------- tooltip (one for the page)
const tip = h("div.chart-tip");
document.body.append(tip);
export function showTip(ev, ...content) {
  tip.replaceChildren(...content.flat().filter(Boolean));
  tip.style.display = "block";
  const w = tip.offsetWidth, t = tip.offsetHeight;
  const x = ev.clientX + 18 + w > innerWidth ? ev.clientX - w - 18 : ev.clientX + 18;
  tip.style.left = Math.max(4, x) + "px";
  tip.style.top = Math.max(4, Math.min(innerHeight - t - 4, ev.clientY - t / 3)) + "px";
}
export function hideTip() { tip.style.display = "none"; }

export function swatch(style) {
  return h("span.swatch" + (style.dash ? ".dashed" : ""), { style: `--c:${style.color}` });
}

function niceTicks(lo, hi, count) {
  const raw = (hi - lo) / count || 1, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(m => m >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-6; v += step) out.push(+v.toPrecision(12));
  return out;
}

/**
 * spec: {kind: "line" | "stack" | "bars", series: [{id, name, color, dash, width, values}],
 *        labels: names at the line ends instead of a legend, tooltip(i, nearestId) -> nodes,
 *        step: smallest step of the value axis}
 */
export class Chart {
  constructor(axis, { height = 260, label = "" } = {}) {
    this.axis = axis;
    this.minHeight = this.height = height;
    this.legend = h("div.legend");
    this.svg = s("svg", { role: "img", tabindex: "0", "aria-label": label });
    this.el = h("div.chart", this.legend, this.svg);
    this.clipId = "clip" + Math.random().toString(36).slice(2);
    this.off = axis.on(what => what === "zoom" ? this.draw() : this.drawHover());
    this.observer = new ResizeObserver(() => {
      const w = this.el.clientWidth;
      if (w && w !== this.width) { this.width = w; this.draw(); }
    });
    this.observer.observe(this.el);
    this.listen();
  }
  destroy() { this.off(); this.observer.disconnect(); }
  set(spec) { this.spec = spec; this.focus = null; this.draw(); }

  px(day) { return LEFT + (day - this.axis.lo) / (this.axis.hi - this.axis.lo) * this.plotW; }
  py(v) { return TOP + (1 - (v - this.yLo) / (this.yHi - this.yLo)) * this.plotH; }
  day(px) { return this.axis.lo + (px - LEFT) / this.plotW * (this.axis.hi - this.axis.lo); }

  /** Stacks turn values into [from, to] bands; lines keep plain values. */
  bands() {
    const n = this.axis.days.length, up = Array(n).fill(0), down = Array(n).fill(0);
    return this.series.map(se => se.values.map((v, i) => {
      if (v == null) return null;
      const base = v < 0 ? down : up, from = base[i];
      base[i] += v;
      return [from, base[i]];
    }));
  }

  range() {
    const { days, lo, hi } = this.axis, all = [0];
    const at = (vals, i, j, x) => vals[i] + (vals[j] - vals[i]) * (x - days[i]) / (days[j] - days[i]);
    const scan = vals => vals.forEach((v, i) => {
      if (v == null) return;
      if (days[i] >= lo && days[i] <= hi) all.push(v);
      // lines that cross the edge of the zoomed range
      if (i + 1 < vals.length && vals[i + 1] != null)
        for (const x of [lo, hi]) if (days[i] < x && x < days[i + 1]) all.push(at(vals, i, i + 1, x));
    });
    if (this.spec.kind === "line") this.series.forEach(se => scan(se.values));
    else this.bandList.forEach(b => { scan(b.map(v => v && v[1])); });
    let min = Math.min(...all), max = Math.max(...all);
    if (max === min) max = min + 1;
    const span = max - min;
    return [min < 0 ? min - span * .04 : 0, max > 0 ? max + span * .05 : 0];
  }

  draw() {
    if (!this.spec || !this.width) return;
    const { kind, labels } = this.spec, { axis } = this, { days, lo, hi } = axis;
    const series = this.series = axis.until == null ? this.spec.series
      : this.spec.series.map(se => ({ ...se, values: se.values.map((v, i) => axis.shown(i) ? v : null) }));
    const right = labels ? Math.min(128, this.width * .24) : 14;
    this.plotW = this.width - LEFT - right;
    this.height = labels ? Math.max(this.minHeight, series.length * 13.5 + TOP + BOTTOM + 10) : this.minHeight;   // room for every name
    this.plotH = this.height - TOP - BOTTOM;
    this.bandList = kind === "line" ? null : this.bands();
    [this.yLo, this.yHi] = this.range();
    const { svg } = this;
    svg.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
    svg.setAttribute("height", this.height);
    svg.replaceChildren(s("clipPath", { id: this.clipId },
      s("rect", { x: LEFT - 4, y: TOP - 5, width: this.plotW + 8, height: this.plotH + 10 })));

    const grid = s("g", { class: "grid" });
    const step = this.spec.step || 0;
    for (const v of niceTicks(this.yLo, this.yHi, this.plotH / 48).filter(v => !step || Number.isInteger(v / step))) {
      const y = this.py(v);
      grid.append(s("line", { x1: LEFT, x2: LEFT + this.plotW, y1: y, y2: y, class: v === 0 ? "zero" : null }),
        s("text", { x: LEFT - 8, y: y + 4, "text-anchor": "end" }, shortNumber(v)));
    }
    for (const d of niceTicks(lo, hi, Math.max(2, this.plotW / 90)).filter(Number.isInteger))
      grid.append(s("text", { x: this.px(d), y: this.height - 6, "text-anchor": "middle" }, d));
    const saves = s("g", { class: "save-ticks" });
    for (const [i, d] of days.entries()) if (d >= lo && d <= hi && axis.shown(i))
      saves.append(s("line", { x1: this.px(d), x2: this.px(d), y1: TOP + this.plotH, y2: TOP + this.plotH + 4 }));
    svg.append(grid, saves);

    const marks = s("g", { "clip-path": `url(#${this.clipId})` });
    this.groups = new Map();
    const visible = days.filter(d => d >= lo && d <= hi).length;
    const dot = this.plotW / Math.max(1, visible) > 14 ? 2.6 : 1.6;
    series.forEach((se, k) => {
      const g = s("g", { class: "series" });
      if (kind === "line") this.drawLine(g, se, dot);
      else if (kind === "stack") this.drawBand(g, se, this.bandList[k]);
      else this.drawBars(g, se, this.bandList[k], visible);
      this.groups.set(se.id, g); marks.append(g);
    });
    svg.append(marks);
    if (labels) this.drawLabels();
    this.legend.replaceChildren(...(labels || series.length < 2 ? [] : series.map(se => h("span", swatch(se), se.name))));
    this.over = s("g", { class: "over" });
    svg.append(this.over);
    this.drawHover();
  }

  runs(values) {           // stretches without gaps: a line must not bridge years in which an empire was gone
    const out = []; let run = [];
    values.forEach((v, i) => { if (v == null) { if (run.length) out.push(run); run = []; } else run.push(i); });
    if (run.length) out.push(run);
    return out;
  }
  drawLine(g, se, dot) {
    const { days } = this.axis;
    for (const run of this.runs(se.values)) {
      g.append(s("path", { d: "M" + run.map(i => `${this.px(days[i]).toFixed(1)},${this.py(se.values[i]).toFixed(1)}`).join("L"),
        fill: "none", stroke: se.color, "stroke-width": se.width || 2, "stroke-dasharray": se.dash, "stroke-linejoin": "round" }));
      for (const i of run) g.append(s("circle", { cx: this.px(days[i]), cy: this.py(se.values[i]), r: dot + ((se.width || 2) > 2 ? .8 : 0), fill: se.color }));
    }
  }
  drawBand(g, se, band) {
    const { days } = this.axis, p = (i, k) => `${this.px(days[i]).toFixed(1)},${this.py(band[i][k]).toFixed(1)}`;
    for (const run of this.runs(band)) {
      if (run.length === 1) {
        const i = run[0], y = this.py(band[i][1]);
        g.append(s("rect", { x: this.px(days[i]) - 5, width: 10, y, height: Math.max(0, this.py(band[i][0]) - y), fill: se.color }));
      } else g.append(s("path", { fill: se.color, "fill-opacity": .85, class: "band",
        d: "M" + run.map(i => p(i, 1)).join("L") + "L" + [...run].reverse().map(i => p(i, 0)).join("L") + "Z" }));
    }
  }
  drawBars(g, se, band, visible) {
    const w = Math.max(2, Math.min(14, this.plotW / Math.max(1, visible) - 2));
    band.forEach((b, i) => {
      if (!b || b[0] === b[1]) return;
      const [y1, y2] = [this.py(b[0]), this.py(b[1])].sort((p, q) => p - q);
      g.append(s("rect", { x: this.px(this.axis.days[i]) - w / 2, width: w, y: y1, height: Math.max(1, y2 - y1 - 1), fill: se.color, rx: 1.5 }));
    });
  }
  drawLabels() {
    const { days, hi, lo, until } = this.axis, rows = [];
    for (const se of this.series) {
      let last = -1;
      se.values.forEach((v, i) => { if (v != null && days[i] <= hi) last = i; });
      if (last < 0 || days[last] < lo) continue;
      let v = se.values[last];
      const next = se.values[last + 1];
      if (next != null && days[last] < hi) v += (next - v) * (hi - days[last]) / (days[last + 1] - days[last]);
      rows.push({ se, y: this.py(v), ended: next == null && last < (until ?? days.length - 1) });
    }
    rows.sort((a, b) => a.y - b.y);
    const gap = 13.5, bottom = TOP + this.plotH + 6;
    rows.forEach((r, i) => { r.at = Math.max(r.y, i ? rows[i - 1].at + gap : TOP + 2); });
    for (let i = rows.length - 1, max = bottom; i >= 0; i--, max -= gap) rows[i].at = Math.min(rows[i].at, max);
    // during playback the names travel with the line ends
    const x = until == null ? LEFT + this.plotW : Math.max(LEFT, Math.min(LEFT + this.plotW, this.px(days[until])));
    for (const r of rows) {
      const g = s("g", { class: "end-label" },
        s("path", { d: `M${x + 4},${r.y}L${x + 12},${r.at}H${x + 18}`, fill: "none", stroke: r.se.color, "stroke-width": 1.5 }),
        s("text", { x: x + 22, y: r.at + 4 }, r.se.name + (r.ended ? " ✕" : "")));
      if (r.se.width > 2) g.classList.add("me");
      g.addEventListener("pointerenter", () => this.emphasize(r.se.id));
      g.addEventListener("pointerleave", () => this.emphasize(null));
      this.svg.append(g);
    }
  }

  emphasize(id) {
    if (id === this.focus) return;
    this.focus = id;
    for (const [k, g] of this.groups) g.style.opacity = id == null || k === id ? 1 : .22;
  }

  drawHover() {
    if (!this.over) return;
    this.over.replaceChildren();
    const i = this.axis.hoverIndex, { days, lo, hi } = this.axis;
    if (this.drag) {
      const [a, b] = [this.drag.from, this.drag.to].sort((p, q) => p - q);
      this.over.append(s("rect", { x: a, width: b - a, y: TOP, height: this.plotH, class: "select" }));
    }
    if (i == null || days[i] < lo || days[i] > hi) return;
    const x = this.px(days[i]);
    this.over.append(s("line", { x1: x, x2: x, y1: TOP, y2: TOP + this.plotH, class: "cross" }));
    if (this.spec.kind === "line") for (const se of this.spec.series)
      if (se.values[i] != null && (this.focus == null || this.focus === se.id))
        this.over.append(s("circle", { cx: x, cy: this.py(se.values[i]), r: 4.5, fill: se.color, class: "ring" }));
  }

  listen() {
    const { svg } = this;
    const at = ev => { const r = svg.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; };
    const clamp = x => Math.max(LEFT, Math.min(LEFT + this.plotW, x));
    svg.addEventListener("pointerdown", ev => {
      const [x] = at(ev);
      if (ev.button || !this.spec || x < LEFT || x > LEFT + this.plotW) return;
      this.down = x; svg.setPointerCapture(ev.pointerId);
    });
    svg.addEventListener("pointermove", ev => {
      if (!this.spec || !this.plotW) return;
      const [x, y] = at(ev);
      if (this.down != null && (this.drag || Math.abs(x - this.down) > 6)) {
        this.drag = { from: this.down, to: clamp(x) };
        hideTip(); this.drawHover();
        return;
      }
      if (x < LEFT - 10 || x > LEFT + this.plotW + 6) { this.leave(); return; }
      const i = this.axis.nearest(this.day(x));
      let near = null, dist = 26;
      if (i != null && this.spec.kind === "line") for (const se of this.spec.series) {
        const d = se.values[i] == null ? Infinity : Math.abs(this.py(se.values[i]) - y);
        if (d < dist) { dist = d; near = se.id; }
      }
      if (this.spec.series.length > 1) this.emphasize(near);
      this.axis.hover(i);
      this.drawHover();
      if (i != null && this.spec.tooltip) showTip(ev, this.spec.tooltip(i, near));
    });
    const up = ev => {
      if (this.drag && ev.type === "pointerup") {
        const [a, b] = [this.drag.from, this.drag.to].sort((p, q) => p - q).map(x => this.day(x));
        this.drag = null; this.down = null;
        this.axis.zoom(a, b);
      }
      this.drag = null; this.down = null;
    };
    svg.addEventListener("pointerup", up);
    svg.addEventListener("pointercancel", up);
    svg.addEventListener("pointerleave", () => this.leave());
    svg.addEventListener("dblclick", () => this.axis.reset());
    svg.addEventListener("keydown", ev => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
      if (ev.key === "Escape") { this.leave(); return; }
      if (!step || !this.spec) return;
      ev.preventDefault();
      const n = this.axis.days.length, i = this.axis.hoverIndex;
      const j = i == null ? (step > 0 ? 0 : n - 1) : Math.max(0, Math.min(n - 1, i + step));
      this.axis.hover(j);
      const r = svg.getBoundingClientRect();
      if (this.spec.tooltip) showTip({ clientX: r.left + this.px(this.axis.days[j]), clientY: r.top + this.height / 2 }, this.spec.tooltip(j, null));
    });
    svg.addEventListener("blur", () => this.leave());
  }
  leave() { if (this.drag) return; this.emphasize(null); this.axis.hover(null); hideTip(); }
}

// ---------------------------------------------------------------- wars and events under a chart
const MARKS = { senate: "◆", capital: "⚑", eliminated: "✕", imperium: "♛", victory: "★" };

/** Lines up with Charts that have end labels. set({wars: [{a, b, start, end, open, tip, label}], events: [{day, kind, text}], styles, names}) */
// `b` can be a list: several empires on the same side.
export class WarStrip {
  constructor(axis) {
    this.axis = axis;
    this.svg = s("svg", { role: "img", "aria-label": "Wars and events over time" });
    this.el = h("div.chart.war-strip", this.svg);
    this.off = axis.on(what => what === "zoom" ? this.draw() : this.drawHover());
    this.observer = new ResizeObserver(() => {
      const w = this.el.clientWidth;
      if (w && w !== this.width) { this.width = w; this.draw(); }
    });
    this.observer.observe(this.el);
  }
  destroy() { this.off(); this.observer.disconnect(); }
  set(spec) { this.spec = spec; this.draw(); }
  px(day) { return LEFT + (day - this.axis.lo) / (this.axis.hi - this.axis.lo) * this.plotW; }

  draw() {
    if (!this.spec || !this.width) return;
    const { lo, hi, days, until } = this.axis, { wars, events, styles, names } = this.spec;
    const now = until == null ? Infinity : days[until];
    this.plotW = this.width - LEFT - Math.min(128, this.width * .24);
    const body = s("g"), rowH = 20, first = 24, rows = [];
    for (const w of wars) {
      if (w.end < lo || w.start > hi || w.start > now) continue;
      const x = Math.max(LEFT, this.px(w.start)), x2 = Math.max(x + 5, Math.min(LEFT + this.plotW, this.px(Math.min(w.end, now))));
      let r = rows.findIndex(end => end + 3 < x);
      if (r < 0) r = rows.push(0) - 1;
      rows[r] = x2;
      const y = first + r * rowH, width = x2 - x;
      const g = s("g", { class: "war" }, s("rect", { x, y, width, height: 17, rx: 2, class: "war-bg" }),
        s("rect", { x, y, width, height: 3, rx: 1, fill: styles[w.a].color }),
        ...[w.b].flat().map((id, k, all) => s("rect", { x: x + width * k / all.length, y: y + 14, width: width / all.length, height: 3, rx: 1, fill: styles[id].color })));
      const text = w.label || `${names[w.a]} → ${names[w.b]}`;
      if (width > text.length * 6 + 8) g.append(s("text", { x: x + 5, y: y + 12 }, text));
      g.addEventListener("pointermove", ev => showTip(ev, w.tip()));
      g.addEventListener("pointerleave", hideTip);
      body.append(g);
    }
    const marks = [];
    for (const e of events) {
      if (e.day < lo || e.day > hi || e.day > now) continue;
      const x = this.px(e.day), last = marks[marks.length - 1];
      if (last && x - last.x < 15) last.list.push(e); else marks.push({ x, list: [e] });
    }
    for (const m of marks) {
      const g = s("g", { class: "event" }, s("rect", { x: m.x - 8, y: 0, width: 16, height: 18, fill: "transparent" }),
        s("text", { x: m.x, y: 14, "text-anchor": "middle" }, m.list.length > 1 ? "●" : MARKS[m.list[0].kind]));
      g.addEventListener("pointermove", ev => showTip(ev, m.list.map(e => h("div", h("b", `${e.day} `), `${MARKS[e.kind]} ${e.text}`))));
      g.addEventListener("pointerleave", hideTip);
      body.append(g);
    }
    this.height = first + Math.max(1, rows.length) * rowH;
    const label = (y, t) => s("text", { x: LEFT - 8, y, "text-anchor": "end", class: "strip-label" }, t);
    this.over = s("g", { class: "over" });
    this.svg.setAttribute("viewBox", `0 0 ${this.width} ${this.height}`);
    this.svg.setAttribute("height", this.height);
    this.svg.replaceChildren(label(14, "Events"), label(first + 12, "Wars"), body, this.over);
    if (!rows.length) this.svg.append(s("text", { x: LEFT, y: first + 12, class: "strip-label" }, "none in these years"));
    this.drawHover();
  }
  drawHover() {
    if (!this.over) return;
    this.over.replaceChildren();
    const i = this.axis.hoverIndex, d = this.axis.days[i];
    if (i != null && d >= this.axis.lo && d <= this.axis.hi)
      this.over.append(s("line", { x1: this.px(d), x2: this.px(d), y1: 0, y2: this.height, class: "cross" }));
  }
}
