// 3D galaxy map viewer (canvas 2D, no libraries).
// Shows stars and starlanes from a tool result; the map itself is read-only.
// Drag: rotate · Right-drag / Shift-drag: pan · Wheel: zoom.

const U = 190;            // save units per viewer unit (the reshaper's default system spacing)
const STAR = {            // colour, size by the save's star_type
  yellow: ["#ffe9b0", 1.0], red: ["#ff7a52", 0.85], white: ["#f4f6ff", 0.95], blue: ["#a9c4ff", 1.1],
  binary: ["#d8f0ff", 1.05], neutron: ["#b8f3ff", 0.7], giant: ["#ffb070", 1.5],
};
const WARDEN_COL = { 0: "#ff8c28", 1: "#e0409a", 2: "#dc28c8", 3: "#b020ff" };
const TIER_RANK = { weak: 0, minor: 0, normal: 1, medium: 1, moderate: 1, strong: 2, major: 2, elite: 3, ancient: 3 };

function mulberry32(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

export class GalaxyViewer {
  constructor(canvas, tip) {
    this.cv = canvas; this.tip = tip; this.ctx = canvas.getContext("2d");
    this.opt = { homes: false, wardens: false, realNames: false, grid: true };
    this.stars = []; this.lanes = []; this.adj = []; this.R = 10;
    this.cam = { tx: 0, ty: 0, yaw: 0, pitch: 58 * Math.PI / 180, dist: 30, distRatio: 2.6 };
    this.hover = -1; this.drag = null; this.pitchGoal = null; this.dirty = true; this.sprites = {};
    this.W = 0; this.H = 0; this.F = 1; this.bg = null;
    this._bind();
    new ResizeObserver(() => this._resize()).observe(canvas);
    this._resize();
    const loop = () => {
      if (this.pitchGoal !== null) {
        this.cam.pitch += (this.pitchGoal - this.cam.pitch) * 0.12;
        if (Math.abs(this.pitchGoal - this.cam.pitch) < 0.002) { this.cam.pitch = this.pitchGoal; this.pitchGoal = null; }
        this.dirty = true;
      }
      if (this.dirty) { this.dirty = false; this._draw(); }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  /** map = {radius, systems:[{id,name,x,y,z,home,warden,star}], lanes:[{a,b,type,days}]} (save coordinates) */
  setMap(map) {
    const index = new Map(map.systems.map((s, i) => [s.id, i]));
    // save: x/z horizontal, y up  ->  viewer: x/y horizontal, z up
    this.stars = map.systems.map(s => ({
      ...s, vx: s.x / U, vy: s.z / U, vz: s.y / U,
      num: (s.id.match(/\d+/) || [""])[0],
      col: (STAR[s.star] || STAR.yellow)[0], size: 1.9 * (STAR[s.star] || STAR.yellow)[1],
      rank: TIER_RANK[s.warden] ?? 1,
    }));
    this.lanes = map.lanes.map(l => ({ a: index.get(l.a), b: index.get(l.b), red: l.type === "red", days: l.days }));
    this.adj = this.stars.map(() => []);
    for (const l of this.lanes) { this.adj[l.a].push(l); this.adj[l.b].push(l); }
    const first = this.R === 10 && this.cam.dist === 30;
    this.R = map.radius / U;
    if (first) this.cam.dist = this.cam.distRatio * this.R;
    this.hover = -1; this.dirty = true;
  }

  clear() { this.stars = []; this.lanes = []; this.adj = []; this.dirty = true; }
  set(option, value) { this.opt[option] = value; this.dirty = true; }
  view(deg) { this.pitchGoal = deg * Math.PI / 180; }
  resetCamera() { Object.assign(this.cam, { tx: 0, ty: 0, yaw: 0, distRatio: 2.6, dist: 2.6 * this.R }); this.view(58); }

  label(s) { return this.opt.realNames && s.name ? s.name : `System ${s.num}`; }

  // ---------- internals ----------
  _resize() {
    const dpr = devicePixelRatio || 1, r = this.cv.getBoundingClientRect();
    this.W = Math.max(1, r.width); this.H = Math.max(1, r.height);
    this.cv.width = this.W * dpr; this.cv.height = this.H * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.F = 1.2 * Math.min(this.W, this.H); this.bg = null; this.dirty = true;
  }

  _proj(x, y, z) {
    const c = this.cam, dx = x - c.tx, dy = y - c.ty, co = Math.cos(c.yaw), si = Math.sin(c.yaw);
    const x1 = dx * co - dy * si, y1 = dx * si + dy * co, sp = Math.sin(c.pitch), cp = Math.cos(c.pitch);
    const ry = y1 + c.dist * cp, rz = z - c.dist * sp;
    const sy = ry * sp + rz * cp, sz = ry * cp - rz * sp;
    if (sz < 0.05) return null;
    return [this.W / 2 + x1 * this.F / sz, this.H / 2 - sy * this.F / sz, sz];
  }

  _sprite(col) {
    if (this.sprites[col]) return this.sprites[col];
    const c = document.createElement("canvas"); c.width = c.height = 64; const g = c.getContext("2d");
    const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, "#ffffff"); gr.addColorStop(0.08, col); gr.addColorStop(0.25, col + "88");
    gr.addColorStop(0.55, col + "22"); gr.addColorStop(1, col + "00");
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    g.globalCompositeOperation = "lighter"; g.strokeStyle = col + "aa"; g.lineWidth = 1;
    g.beginPath(); g.moveTo(32, 14); g.lineTo(32, 50); g.moveTo(14, 32); g.lineTo(50, 32); g.stroke();
    return (this.sprites[col] = c);
  }

  _buildBg() {
    const W = this.W, H = this.H;
    this.bg = document.createElement("canvas"); this.bg.width = W; this.bg.height = H;
    const g = this.bg.getContext("2d"); g.fillStyle = "#04060b"; g.fillRect(0, 0, W, H);
    const r = mulberry32(42);
    for (let i = 0; i < 5; i++) {
      const x = r() * W, y = r() * H, rad = (0.25 + r() * 0.4) * Math.max(W, H), hue = [210, 265, 190, 300, 230][i];
      const gr = g.createRadialGradient(x, y, 0, x, y, rad);
      gr.addColorStop(0, `hsla(${hue},45%,22%,0.22)`); gr.addColorStop(1, `hsla(${hue},45%,10%,0)`);
      g.fillStyle = gr; g.fillRect(0, 0, W, H);
    }
    for (let i = 0; i < W * H / 1400; i++) {
      g.fillStyle = `rgba(200,220,255,${r() * 0.35})`; const s = r() < 0.97 ? 0.8 : 1.6;
      g.fillRect(r() * W, r() * H, s, s);
    }
  }

  _draw() {
    const ctx = this.ctx, cam = this.cam, R = this.R;
    if (!this.bg) this._buildBg();
    ctx.drawImage(this.bg, 0, 0, this.W, this.H);
    if (!this.stars.length) { this.tip.style.display = "none"; return; }
    const ps = this.stars.map(s => this._proj(s.vx, s.vy, s.vz));

    if (this.opt.grid) {                               // galactic plane rings and spokes
      ctx.lineWidth = 1;
      for (let k = 1; k <= 4; k++) {
        const rr = R * k / 4 * 1.05; ctx.beginPath(); let first = true;
        for (let t = 0; t <= 96; t++) {
          const a = t / 96 * Math.PI * 2, p = this._proj(Math.cos(a) * rr, Math.sin(a) * rr, 0);
          if (!p) { first = true; continue; }
          first ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1]); first = false;
        }
        ctx.strokeStyle = `rgba(90,150,180,${k === 4 ? 0.18 : 0.08})`; ctx.stroke();
      }
    }

    const hl = this.hover >= 0 ? this.hover : -1;
    for (const l of this.lanes) {                      // lanes
      const p = ps[l.a], q = ps[l.b]; if (!p || !q) continue;
      const depth = Math.min(1.3, Math.max(0.45, cam.dist / ((p[2] + q[2]) / 2)));
      const isH = hl >= 0 && (l.a === hl || l.b === hl);
      if (l.red) { ctx.strokeStyle = `rgba(225,70,55,${isH ? 0.95 : 0.6 * depth})`; ctx.lineWidth = isH ? 2 : 1.3; }
      else { ctx.strokeStyle = isH ? "rgba(170,240,255,0.95)" : `rgba(80,165,185,${0.55 * depth})`; ctx.lineWidth = isH ? 2 : 1.1; }
      ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
    }

    const neigh = new Set(hl >= 0 ? this.adj[hl].map(l => l.a === hl ? l.b : l.a) : []);
    const order = this.stars.map((_, i) => i).filter(i => ps[i]).sort((a, b) => ps[b][2] - ps[a][2]);
    const zoomK = Math.max(0.75, Math.min(1.8, 2.9 * R / cam.dist));
    const showNames = cam.dist < R * 1.6;
    ctx.font = "11px Segoe UI, system-ui, sans-serif"; ctx.textAlign = "center";
    for (const i of order) {                           // stars, back to front
      const s = this.stars[i], p = ps[i];
      const persp = Math.pow(cam.dist / p[2], 0.85);
      const sz = s.size * persp * zoomK * (i === hl ? 1.5 : neigh.has(i) ? 1.2 : 1);
      const g = sz * 7;
      ctx.globalCompositeOperation = "lighter";
      ctx.drawImage(this._sprite(s.col), p[0] - g / 2, p[1] - g / 2, g, g);
      ctx.globalCompositeOperation = "source-over";
      let ring = null;
      if (this.opt.homes && s.home) ring = ["#ffd23c", 2];
      else if (this.opt.wardens && s.warden) ring = [WARDEN_COL[Math.min(s.rank, 3)], 1.6];
      if (ring) {
        ctx.strokeStyle = ring[0]; ctx.lineWidth = ring[1];
        ctx.beginPath(); ctx.arc(p[0], p[1], sz * 2.6 + 3, 0, Math.PI * 2); ctx.stroke();
      }
      if (showNames || i === hl || neigh.has(i)) {
        ctx.fillStyle = i === hl ? "#ffffff" : "rgba(190,215,225,0.75)";
        ctx.fillText(this.label(s), p[0], p[1] + sz * 2.4 + 13);
      }
    }

    const tip = this.tip;                              // tooltip
    if (hl >= 0 && ps[hl]) {
      const s = this.stars[hl], p = ps[hl];
      const rows = this.adj[hl].map(l => [l.a === hl ? l.b : l.a, l]).sort((x, y) => x[1].days - y[1].days);
      let html = `<b>${esc(this.label(s))}</b>`;
      if (this.opt.homes && s.home) html += `<br><span class="t-home">Starting position: ${esc(s.home)}</span>`;
      if (this.opt.wardens && s.warden) html += `<br><span class="t-warden">Wardens (${esc(s.warden)})</span>`;
      html += `<br>${rows.length} lane${rows.length === 1 ? "" : "s"}`;
      for (const [j, l] of rows.slice(0, 8))
        html += `<br><span class="${l.red ? "t-red" : ""}">→ ${esc(this.label(this.stars[j]))}: ${l.days} d${l.red ? " (red)" : ""}</span>`;
      if (rows.length > 8) html += `<br>…`;
      tip.innerHTML = html; tip.style.display = "block";
      const x = Math.min(p[0] + 14, this.W - tip.offsetWidth - 4), y = Math.min(p[1] - 10, this.H - tip.offsetHeight - 4);
      tip.style.left = x + "px"; tip.style.top = Math.max(4, y) + "px";
    } else tip.style.display = "none";
  }

  _bind() {
    const cv = this.cv;
    const at = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    cv.addEventListener("contextmenu", e => e.preventDefault());
    cv.addEventListener("pointerdown", e => {
      cv.setPointerCapture(e.pointerId);
      this.drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey };
      cv.classList.add("drag"); this.pitchGoal = null;
    });
    const end = () => { this.drag = null; cv.classList.remove("drag"); };
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end);
    cv.addEventListener("pointerleave", () => { if (!this.drag && this.hover !== -1) { this.hover = -1; this.dirty = true; } });
    cv.addEventListener("pointermove", e => {
      const cam = this.cam;
      if (this.drag) {
        const dx = e.clientX - this.drag.x, dy = e.clientY - this.drag.y; this.drag.x = e.clientX; this.drag.y = e.clientY;
        if (this.drag.pan) {
          const s = cam.dist / this.F, sp = Math.max(0.3, Math.sin(cam.pitch)), c = Math.cos(cam.yaw), sn = Math.sin(cam.yaw);
          const mx = -dx * s, my = dy * s / sp; cam.tx += mx * c + my * sn; cam.ty += -mx * sn + my * c;
        } else {
          cam.yaw += dx * 0.006; cam.pitch = Math.max(0.03, Math.min(Math.PI / 2, cam.pitch + dy * 0.006));
        }
        this.dirty = true; return;
      }
      const [mx, my] = at(e); let best = -1, bd = 196;
      for (let i = 0; i < this.stars.length; i++) {
        const s = this.stars[i], p = this._proj(s.vx, s.vy, s.vz); if (!p) continue;
        const d = (p[0] - mx) ** 2 + (p[1] - my) ** 2; if (d < bd) { bd = d; best = i; }
      }
      if (best !== this.hover) { this.hover = best; this.dirty = true; }
    });
    cv.addEventListener("wheel", e => {
      e.preventDefault(); const cam = this.cam;
      cam.dist = Math.max(this.R * 0.25, Math.min(this.R * 7, cam.dist * Math.exp(e.deltaY * 0.0012)));
      cam.distRatio = cam.dist / this.R; this.dirty = true;
    }, { passive: false });
  }
}

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }
