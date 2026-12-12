/* PULSE web client: a vital-signs monitor for processes.
   Draws what /api returns; the only arithmetic here is unit conversion and
   layout. Every piece of text from the data goes through textContent. */
"use strict";

const app = document.getElementById("app");
const tip = document.getElementById("tooltip");
const SVGNS = "http://www.w3.org/2000/svg";
const PHASES = [
  ["running", "running_ns", "running"],
  ["runnable", "runnable_ns", "runnable · waiting for a CPU"],
  ["blocked", "blocked_ns", "blocked · sleeping"],
  ["unknown", "unknown_ns", "unknown"],
];
const LIVE_POLL_MS = 1000;
const STAGGER_MS = 14;

let runsCache = null;
let liveTimer = null;
let renderToken = 0;

// ------------------------------------------------------------------ dom

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v; // CSSOM: allowed by the page's CSP
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
function s(tag, attrs) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v);
  }
  return el;
}
const delay = (el, ms) => { el.style.setProperty("--d", `${Math.round(ms)}ms`); return el; };
const rise = (el, i) => { el.classList.add("rise"); return delay(el, i * 70); };

// ---------------------------------------------------------------- units

function fmtNs(ns) {
  if (ns === null || ns === undefined) return "–";
  const a = Math.abs(ns);
  if (a >= 1e9) return `${(ns / 1e9).toFixed(a >= 1e11 ? 0 : 2)}s`;
  if (a >= 1e6) return `${(ns / 1e6).toFixed(a >= 1e8 ? 0 : a >= 1e7 ? 1 : 2)}ms`;
  if (a >= 1e3) return `${(ns / 1e3).toFixed(a >= 1e5 ? 0 : 1)}µs`;
  return `${Math.round(ns)}ns`;
}
const fmtInt = (n) => (n === null || n === undefined ? "–" : Math.round(n).toLocaleString("en-US"));
const pct = (part, whole) => (whole ? `${((100 * part) / whole).toFixed(1)}%` : "–");
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Numbers roll up from zero on first paint, like an instrument settling. */
function countUp(el, value, fmt, animate) {
  if (value === null || value === undefined || !animate || reducedMotion()) {
    el.textContent = fmt(value);
    return el;
  }
  const t0 = performance.now(), dur = 900;
  const step = (now) => {
    const p = Math.min(1, (now - t0) / dur);
    const e = 1 - (1 - p) ** 3;
    el.textContent = fmt(p < 1 ? value * e : value);
    if (p < 1 && el.isConnected) requestAnimationFrame(step);
    else el.textContent = fmt(value);
  };
  el.textContent = fmt(0);
  requestAnimationFrame(step);
  return el;
}

async function getJSON(url) {
  const res = await fetch(url, { cache: "no-store" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

// -------------------------------------------------------------- tooltip

function showTip(evt, title, rows) {
  tip.replaceChildren(h("div", { class: "t-title" }, title));
  for (const [cls, value, name] of rows) {
    tip.append(h("div", { class: "t-row" }, h("span", { class: `t-key ${cls ? "sw-" + cls : ""}` }), h("b", {}, value), h("span", { class: "t-name" }, name)));
  }
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  let x = evt.clientX + 14, y = evt.clientY + 14;
  if (x + r.width > innerWidth - 8) x = evt.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = evt.clientY - r.height - 14;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };
function attachTip(el, title, rows) {
  el.setAttribute("tabindex", "0");
  el.addEventListener("pointermove", (e) => showTip(e, title, rows()));
  el.addEventListener("pointerleave", hideTip);
  el.addEventListener("focus", () => { const b = el.getBoundingClientRect(); showTip({ clientX: b.right, clientY: b.top }, title, rows()); });
  el.addEventListener("blur", hideTip);
}

// --------------------------------------------------------------- charts

/* Small line for the overview cells: calls per interval, linear, scaled to
   the cell's own peak (printed next to it). */
function spark(series, W, H, d0) {
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  const n = series.length, max = Math.max(1, ...series), pad = 3;
  const x = (i) => (n === 1 ? W / 2 : pad + ((W - 2 * pad) * i) / (n - 1));
  const y = (v) => H - pad - ((H - 2 * pad) * v) / max;
  svg.append(s("line", { class: "spark-base", x1: 0, x2: W, y1: H - pad, y2: H - pad }));
  if (n === 1) {
    svg.append(s("circle", { class: "spark-dot", cx: x(0), cy: y(series[0]), r: 2.5 }));
    return svg;
  }
  const pts = series.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
  svg.append(s("path", { class: "spark-area", d: `M${x(0)},${H - pad} L${pts.join(" L")} L${x(n - 1)},${H - pad} Z` }));
  svg.append(delay(s("path", { class: "spark-line draw", d: `M${pts.join(" L")}`, pathLength: 1000, "vector-effect": "non-scaling-stroke" }), d0));
  return svg;
}

/* Line chart in the style of a training curve: linear axes, gridlines,
   markers, and a crosshair that reads out the nearest point. */
function lineChart({ points, label, yFmt, animate }) {
  const W = 1100, H = 240, m = { l: 62, r: 16, t: 14, b: 30 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const xmax = Math.max(1e-9, ...points.map((p) => p.x));
  const ymax = niceMax(Math.max(0, ...points.map((p) => p.y)));
  const X = (v) => m.l + (points.length === 1 ? iw / 2 : (iw * v) / xmax);
  const Y = (v) => m.t + ih - (ih * v) / ymax;
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label });
  for (let i = 0; i <= 4; i++) {
    const y = m.t + ih - (ih * i) / 4;
    svg.append(s("line", { class: i ? "gl" : "bl", x1: m.l, x2: W - m.r, y1: y, y2: y }));
    const t = s("text", { x: m.l - 8, y: y + 4, "text-anchor": "end" });
    t.textContent = yFmt((ymax * i) / 4);
    svg.append(t);
  }
  const xstep = niceMax(xmax / 6) / 2 || 1;
  for (let v = 0; v <= xmax + 1e-9 && points.length > 1; v += xstep) {
    svg.append(s("line", { class: "gl", x1: X(v), x2: X(v), y1: m.t, y2: m.t + ih }));
    const t = s("text", { x: X(v), y: H - 10, "text-anchor": "middle" });
    t.textContent = `${+v.toFixed(2)}s`;
    svg.append(t);
  }
  const pts = points.map((p) => `${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`);
  if (points.length > 1) {
    svg.append(s("path", { class: "line-area", d: `M${X(points[0].x)},${Y(0)} L${pts.join(" L")} L${X(points.at(-1).x)},${Y(0)} Z` }));
    svg.append(s("path", { class: `line ${animate ? "draw" : ""}`, d: `M${pts.join(" L")}`, pathLength: 1000 }));
  }
  const dots = points.length <= 120;
  if (dots) points.forEach((p) => svg.append(s("circle", { class: "dot", cx: X(p.x), cy: Y(p.y), r: points.length > 40 ? 2 : 3 })));
  // crosshair
  const cross = s("line", { class: "cross", x1: 0, x2: 0, y1: m.t, y2: m.t + ih, visibility: "hidden" });
  const ring = s("circle", { class: "ring", r: 5, visibility: "hidden" });
  svg.append(cross, ring);
  const hit = s("rect", { class: "hit", x: m.l, y: m.t, width: iw, height: ih });
  const nearest = (evt) => {
    const box = svg.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * W;
    let best = 0;
    points.forEach((p, i) => { if (Math.abs(X(p.x) - px) < Math.abs(X(points[best].x) - px)) best = i; });
    return best;
  };
  const show = (evt) => {
    const i = nearest(evt), p = points[i];
    cross.setAttribute("x1", X(p.x)); cross.setAttribute("x2", X(p.x)); cross.setAttribute("visibility", "visible");
    ring.setAttribute("cx", X(p.x)); ring.setAttribute("cy", Y(p.y)); ring.setAttribute("visibility", "visible");
    showTip(evt, p.title, [["b2", yFmt(p.y), p.unit || ""]]);
  };
  hit.addEventListener("pointermove", show);
  hit.addEventListener("pointerleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); ring.setAttribute("visibility", "hidden"); });
  svg.append(hit);
  return svg;
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 4, 6, 8, 10]) if (m * p >= v) return m * p; // quarter steps stay round
  return 10 * p;
}

/* Stacked columns per interval with one tooltip per column. */
function columns({ series, rows, fmt, label, animate }) {
  const W = 1100, H = 230, m = { l: 62, r: 10, t: 12, b: 24 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const sums = rows.map((r) => series.reduce((a, [, k]) => a + (r.values[k] || 0), 0));
  const max = niceMax(Math.max(0, ...sums));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label });
  for (let i = 0; i <= 4; i++) {
    const y = m.t + ih - (ih * i) / 4;
    svg.append(s("line", { class: i ? "gl" : "bl", x1: m.l, x2: W - m.r, y1: y, y2: y }));
    const t = s("text", { x: m.l - 8, y: y + 4, "text-anchor": "end" });
    t.textContent = fmt((max * i) / 4);
    svg.append(t);
  }
  const n = Math.max(rows.length, 1), band = iw / n;
  const bw = Math.max(1.5, Math.min(34, band * 0.72));
  const every = Math.ceil(n / 14);
  rows.forEach((r, i) => {
    const x = m.l + i * band + (band - bw) / 2;
    let y = m.t + ih;
    const g = s("g", { class: animate ? "grow" : "" });
    delay(g, Math.min(i * STAGGER_MS, 900));
    for (const [cls, k] of series) {
      const v = r.values[k] || 0;
      if (!v) continue;
      const hh = (ih * v) / max, gap = hh > 3 ? 1.5 : 0;
      g.append(s("rect", { class: `sw-${cls}`, x, y: y - hh + gap, width: bw, height: Math.max(0.6, hh - gap) }));
      y -= hh;
    }
    svg.append(g);
    const hit = s("rect", { class: "hit", x: m.l + i * band, y: m.t, width: band, height: ih });
    attachTip(hit, r.title, () => series.map(([cls, k, name]) => [cls, fmt(r.values[k] || 0), name]));
    svg.append(hit);
    if (i % every === 0) {
      const t = s("text", { x: x + bw / 2, y: H - 6, "text-anchor": "middle" });
      t.textContent = r.tick;
      svg.append(t);
    }
  });
  return svg;
}

/* Horizontal bars with a direct value label. */
function bars({ items, label, width = 620, animate }) {
  const W = width, rowH = 30, m = { l: 86, r: 150 };
  const H = items.length * rowH + 4;
  const max = Math.max(1e-12, ...items.map((d) => d.value));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label });
  svg.append(s("line", { class: "bl", x1: m.l, x2: m.l, y1: 0, y2: H }));
  items.forEach((d, i) => {
    const y = 2 + i * rowH, w = ((W - m.l - m.r) * d.value) / max;
    const lab = s("text", { x: m.l - 10, y: y + 18, "text-anchor": "end" });
    lab.textContent = d.label;
    svg.append(lab);
    const r = s("rect", { class: `sw-${d.cls} ${animate ? "grow-x" : ""}`, x: m.l, y: y + 8, width: Math.max(d.value ? 2 : 0, w), height: 14 });
    svg.append(delay(r, i * 60));
    const val = s("text", { x: m.l + w + 10, y: y + 19 });
    val.textContent = d.text;
    svg.append(val);
    const hit = s("rect", { class: "hit", x: 0, y, width: W, height: rowH });
    attachTip(hit, d.label, () => [[d.cls, d.text, d.name || ""]]);
    svg.append(hit);
  });
  return svg;
}

function phaseStrip(phases, duration, i) {
  const bar = h("div", { class: "phases", role: "img" });
  if (!phases) { bar.setAttribute("aria-label", "no phase split"); return bar; }
  bar.setAttribute("aria-label", PHASES.map(([, k, n]) => `${n} ${fmtNs(phases[k])}`).join(", "));
  for (const [cls, k] of PHASES) {
    const w = (100 * phases[k]) / duration;
    if (w >= 0.2) bar.append(delay(h("span", { class: `sw-${cls}`, style: `width:${w}%` }), i * 25));
  }
  attachTip(bar, `${fmtNs(duration)} in the kernel`, () =>
    PHASES.map(([cls, k, n]) => [cls, `${fmtNs(phases[k])} · ${pct(phases[k], duration)}`, n]));
  return bar;
}

const kicker = (...parts) => h("div", { class: "kicker" }, ...parts);
const keys = (items, cls = "") => h("div", { class: `keys ${cls}` }, items.map(([c, l]) => h("span", {}, h("i", { class: `sw-${c}` }), l)));
const bucketCls = (i) => `b${i}`;

// -------------------------------------------------------------- routing

function route() {
  clearTimeout(liveTimer);
  hideTip();
  const hash = location.hash || "#/overview";
  const [path, query] = hash.slice(1).split("?");
  const parts = path.split("/").filter(Boolean);
  const view = parts[0] || "overview";
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  const token = ++renderToken;
  const params = new URLSearchParams(query || "");
  app.replaceChildren(h("div", { class: "loading" }, "loading"));
  const fail = (err) => {
    if (token === renderToken) app.replaceChildren(h("div", { class: "oops" }, h("b", {}, "error  "), err.message));
  };
  if (view === "run") renderRun(decodeURIComponent(parts[1] || ""), token).catch(fail);
  else if (view === "compare") renderCompare(params.get("a"), params.get("b"), token).catch(fail);
  else renderOverview(token).catch(fail);
}

async function runs(force) {
  if (!runsCache || force) runsCache = await getJSON("/api/runs");
  return runsCache;
}

// ------------------------------------------------------------ overview

const WORKLOADS = [["market-data", "100 updates"], ["cpu-intensive", "collatz"], ["io-intensive", "fsync / update"]];
const IPCS = ["shm", "unix", "net", "net-iovec"];
const ROLES = ["producer", "consumer"];

async function renderOverview(token) {
  const [matrix, list] = await Promise.all([getJSON("/api/matrix"), runs(true)]);
  if (token !== renderToken) return;
  const byKey = new Map(matrix.cells.map((c) => [`${c.workload}|${c.ipc}|${c.role}`, c]));
  const graded = list.filter((r) => r.graded);
  const selected = list.find((r) => r.selected);
  const envs = [...new Set(graded.map((r) => `${r.environment} · ${r.kernel}`))];
  const total = matrix.cells.reduce((a, c) => a + c.calls, 0);

  const head = h("div", { class: "ward-row cols" }, h("div"),
    IPCS.flatMap((ipc) => ROLES.map((role) => h("div", { class: "col" }, h("b", {}, ipc), role))));
  let k = 0;
  const rows = WORKLOADS.map(([w, what]) => h("div", { class: "ward-row" },
    h("div", { class: "wl" }, w, h("small", {}, what)),
    IPCS.flatMap((ipc) => ROLES.map((role) => {
      const c = byKey.get(`${w}|${ipc}|${role}`);
      const i = k++;
      if (!c) return rise(h("div", { class: "bed empty" }, ipc === "net-iovec" && w !== "io-intensive" ? "—" : "no run"), i * 0.25);
      const strip = h("div", { class: "strip", role: "img", "aria-label": matrix.buckets.map((b, j) => `${b} ${c.histogram[j]}`).join(", ") });
      c.histogram.forEach((v, j) => { if (v) strip.append(h("span", { class: `sw-${bucketCls(j)}`, style: `flex:${v}` })); });
      const n = h("span", { class: "n" });
      countUp(n, c.calls, fmtInt, true);
      const inner = [h("div", {}, n, h("span", { class: "u" }, "calls")), spark(c.series, 200, 40, 200 + i * 40), strip,
        h("div", { class: "sub" }, `${c.samples} interval${c.samples === 1 ? "" : "s"} · peak ${fmtInt(Math.max(...c.series))}`)];
      const bed = c.run_id ? h("a", { class: "bed", href: `#/run/${encodeURIComponent(c.run_id)}` }, inner) : h("div", { class: "bed" }, inner);
      attachTip(strip, `${w} · ${ipc} · ${role}`, () => matrix.buckets.map((b, j) => [bucketCls(j), `${fmtInt(c.histogram[j])} · ${pct(c.histogram[j], c.calls)}`, b]));
      return rise(bed, i * 0.25);
    }))));

  app.replaceChildren(
    rise(h("div", { class: "ward-head" }, h("h2", {}, "Overview"),
      h("p", {}, `${matrix.cells.length} runs, ${fmtInt(total)} syscalls. Each line is syscalls per interval (about 1 s), scaled to its own peak.`)), 0),
    rise(h("div", { class: "ward-env" }, envs.join("   ·   "),
      selected && h("a", { class: "session-run", href: `#/run/${encodeURIComponent(selected.run_id)}` },
        `Open terminal ${selected.graded ? "replay" : "capture"}  ·  ${selected.workload} / ${selected.ipc} / ${selected.role} →`)), 1),
    head, ...rows,
    rise(keys(matrix.buckets.map((b, i) => [bucketCls(i), b])), 4));
}

// ------------------------------------------------------------- run view

function runList(list, current) {
  const filter = h("input", { type: "search", placeholder: "filter…", "aria-label": "Filter runs" });
  const box = h("div");
  const draw = () => {
    const q = filter.value.toLowerCase();
    box.replaceChildren();
    let group = null;
    for (const r of list) {
      if (q && !r.run_id.toLowerCase().includes(q)) continue;
      if (r.workload !== group) { group = r.workload; box.append(h("div", { class: "grp" }, group || "other")); }
      const tag = r.status === "recording" ? h("span", { class: "tag f" }, "● rec")
        : r.status !== "complete" ? h("span", { class: "tag f" }, r.status)
          : r.graded ? h("span", { class: "tag g" }, "graded") : h("span", { class: "tag" }, "");
      box.append(h("a", { href: `#/run/${encodeURIComponent(r.run_id)}`, class: r.run_id === current ? "on" : "" },
        h("span", {}, `${r.ipc} ${r.role}`), tag,
        h("span", { class: "id" }, `${r.run_id.slice(-12)}${r.duration_ns ? "  " + fmtNs(r.duration_ns) : ""}`)));
    }
  };
  filter.addEventListener("input", draw);
  draw();
  return h("aside", { class: "chart-list" }, filter, box);
}

async function renderRun(runId, token) {
  const list = await runs(!runId);
  if (token !== renderToken) return;
  if (!runId) {
    const first = list.find((r) => r.graded) || list[0];
    if (first) location.replace(`#/run/${encodeURIComponent(first.run_id)}`);
    else app.replaceChildren(h("div", { class: "loading" }, "no recordings"));
    return;
  }
  const main = h("section");
  app.replaceChildren(h("div", { class: "runs-layout" }, runList(list, runId), main));
  const state = { selected: null, first: true };
  const load = async () => {
    const v = await getJSON(`/api/runs/${encodeURIComponent(runId)}`);
    if (token !== renderToken) return;
    drawRun(main, v, state);
    state.first = false;
    if (v.live) liveTimer = setTimeout(() => load().catch(() => {}), LIVE_POLL_MS);
  };
  await load();
}

function vital(label, cls, value, fmt, sub, animate) {
  return h("div", { class: "vital" }, h("div", { class: `k ${cls}` }, label),
    countUp(h("div", { class: "v" }), value, fmt, animate), h("div", { class: "s" }, sub || " "));
}

function groupFindings(findings) {
  const groups = [];
  for (const f of findings) {
    const g = groups.find((x) => x.title === f.title && x.severity === f.severity);
    if (g) g.items.push(f);
    else groups.push({ title: f.title, severity: f.severity, items: [f] });
  }
  return groups;
}

function drawRun(main, v, state) {
  const animate = state.first;
  const m = v.metadata || {};
  const t = v.totals;
  const sc = v.scheduler;
  const scrollY = window.scrollY;
  main.classList.toggle("static", !animate);

  const tags = [];
  if (v.live) tags.push(h("span", { class: "rec" }, "REC"));
  else if (m.status && m.status !== "complete") tags.push(h("span", { class: "rec" }, m.status));
  if (m.mode) tags.push(h("span", {}, `${m.mode} mode`));
  if (m.threshold_ns !== undefined) tags.push(h("span", {}, `events ≥ ${fmtNs(m.threshold_ns)}`));
  if (m.environment) tags.push(h("span", {}, m.environment), h("span", {}, m.kernel));

  const patient = h("div", { class: "patient" },
    h("div", {}, h("h2", {}, m.workload || "grading file", h("span", {}, m.ipc ? ` / ${m.ipc} / ${m.role}` : "")),
      h("div", { class: "id" }, `${v.run_id}${m.pid ? "   pid " + m.pid : ""}`)),
    h("div", { class: "tags" }, tags));

  const cpuShare = sc && t.duration_ns ? `${pct(sc.cpu_ns, t.duration_ns)} of lifetime` : "";
  const vitals = h("div", { class: "vitals" },
    vital("lifetime", "k-dim", t.duration_ns, fmtNs, `${v.samples.length} interval${v.samples.length === 1 ? "" : "s"}`, animate),
    vital("syscalls", "k-green", t.calls, fmtInt, t.calls_per_s !== null ? `${fmtInt(t.calls_per_s)}/s` : "", animate),
    sc ? vital("on cpu", "k-run", sc.cpu_ns, fmtNs, cpuShare, animate) : null,
    sc ? vital("blocked", "k-blk", sc.blocked_ns, fmtNs, "sleeping", animate) : null,
    sc ? vital("runnable", "k-rbl", sc.runnable_ns, fmtNs, "waiting for cpu", animate) : null,
    sc ? vital("switches", "k-dim", sc.context_switches, fmtInt, sc.migrations !== null ? `${fmtInt(sc.migrations)} migr.` : "", animate) : null,
    v.page_faults ? vital("page faults", "k-dim", v.page_faults.total, fmtInt, `${fmtInt(v.page_faults.major)} major`, animate) : null,
    vital("errors", t.errors ? "k-red" : "k-dim", t.errors, fmtInt, t.error_rate !== null ? `${(100 * t.error_rate).toFixed(2)}%` : "", animate));

  const trace = h("div", { class: "section" },
    kicker(h("b", {}, "syscalls over time"), "per interval · x = seconds since exec"),
    lineChart({
      label: "syscalls per interval over time", animate, yFmt: fmtInt,
      points: v.samples.map((x) => ({
        x: x.start_ns === null ? x.i : x.start_ns / 1e9, y: x.calls, unit: "syscalls",
        title: x.start_ns === null ? `interval ${x.i}` : `${(x.start_ns / 1e9).toFixed(2)}s · ${fmtNs(x.elapsed_ns)} interval`,
      })),
    }));
  const tick = (x) => (x.start_ns !== null ? `${(x.start_ns / 1e9).toFixed(x.start_ns < 1e10 ? 1 : 0)}s` : `#${x.i}`);
  const hasSched = v.samples.some((x) => x.cpu_percent !== null);
  const time = hasSched ? h("div", { class: "section" },
    kicker(h("b", {}, "where the time went"), "per interval"),
    columns({
      label: "time per interval", animate, fmt: fmtNs,
      series: [["running", "run", "running"], ["runnable", "rbl", "runnable"], ["blocked", "blk", "blocked"]],
      rows: v.samples.map((x) => ({
        title: `${tick(x)} · ${fmtNs(x.elapsed_ns)} interval`, tick: tick(x),
        values: { run: x.cpu_percent === null ? 0 : (x.cpu_percent / 100) * x.elapsed_ns, rbl: x.runnable_ns || 0, blk: x.blocked_ns || 0 },
      })),
    }),
    keys([["running", "running"], ["runnable", "runnable"], ["blocked", "blocked"]])) : null;

  const pf = v.page_faults;
  const faults = pf ? h("div", { class: "section" },
    kicker(h("b", {}, "page faults"), `per interval · ${fmtInt(pf.in_syscall)} of ${fmtInt(pf.total)} taken inside a syscall`),
    columns({
      label: "page faults per interval", animate, fmt: fmtInt,
      series: [[bucketCls(2), "minor", "minor"], ["blocked", "major", "major (disk I/O)"]],
      rows: v.samples.map((x) => ({
        title: `${tick(x)} · ${fmtInt(x.faults_in_syscall || 0)} inside syscalls`, tick: tick(x),
        values: { minor: x.faults_minor || 0, major: x.faults_major || 0 },
      })),
    }),
    keys([[bucketCls(2), "minor"], ["blocked", "major (disk I/O)"]])) : null;

  const calls = h("div", { class: "section" },
    kicker(h("b", {}, "syscalls"), "per interval, by duration"),
    columns({
      label: "syscalls per interval", animate, fmt: fmtInt,
      series: v.buckets.map((b, i) => [bucketCls(i), `b${i}`, b]),
      rows: v.samples.map((x) => ({ title: `${tick(x)} · ${fmtInt(x.calls)} calls`, tick: tick(x),
        values: Object.fromEntries(x.histogram.map((c, i) => [`b${i}`, c])) })),
    }),
    keys(v.buckets.map((b, i) => [bucketCls(i), b])));

  const hist = h("div", {}, kicker(h("b", {}, "histogram"), "whole run"),
    bars({ label: "duration histogram", animate, items: v.buckets.map((b, i) => ({
      label: b, value: t.histogram[i], cls: bucketCls(i), name: "calls",
      text: `${fmtInt(t.histogram[i])}  ${pct(t.histogram[i], t.calls)}` })) }));
  const tails = h("div", {}, kicker(h("b", {}, "tail"), "nearest rank"),
    h("div", { class: "readout" }, v.tail.map((x) => h("div", {},
      h("div", { class: "p" }, `p${+(x.p * 100).toFixed(1)}`),
      x.n === 0 ? h("div", { class: "v" }, "–")
        : x.exact_ns !== null ? countUp(h("div", { class: "v" }), x.exact_ns, fmtNs, animate)
          : h("div", { class: "v range" }, x.interval.text),
      h("div", { class: "src" }, x.exact_ns !== null ? "exact · from events" : `somewhere in this bin · ${x.source}`, x.poorly_sampled ? " · thin" : "")))));

  // alarms
  const a = v.analysis;
  const alarms = h("div", { class: "section" }, kicker(h("b", {}, "alarms")),
    h("p", { class: "summary-line" }, a.summary),
    groupFindings(a.findings).map((g) => {
      const f = g.items[0];
      return h("div", { class: "alarm" },
        h("div", { class: `lvl ${g.severity}` }, g.severity === "critical" ? "▲ CRIT" : g.severity === "warning" ? "▲ WARN" : "● INFO"),
        h("div", {},
          h("h4", {}, g.title, g.items.length > 1 ? h("em", {}, `×${g.items.length}`) : null),
          h("p", {}, f.explanation, g.items.length > 1 ? h("span", { class: "dim" }, ` (worst of ${g.items.length})`) : null),
          f.alternatives?.length ? h("div", { class: "why" }, "could be: ", f.alternatives.join(" · ")) : null,
          f.next_experiment ? h("div", { class: "next" }, h("b", {}, "try → "), f.next_experiment) : null,
          h("div", { class: "ev" }, g.items.flatMap((it) => (it.evidence || []).filter((p) => !p.includes("/phases/")).map((p) => {
            const mm = /^\/events\/(\d+)/.exec(p);
            const ev = mm ? v.slowest.find((e) => e.index === +mm[1]) : null;
            return ev ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); select(ev.id, true); } }, `#${ev.id} ${fmtNs(ev.duration_ns)}`) : h("span", {}, p);
          })))));
    }),
    a.findings.length ? null : h("p", { class: "dim" }, "Nothing to report."),
    a.limitations?.length ? h("details", {}, h("summary", {}, "limits of this reading"), h("ul", {}, a.limitations.map((x) => h("li", {}, x)))) : null);

  // slowest calls
  const card = h("div");
  const rows = v.slowest.map((e, i) => {
    const tr = h("tr", { class: "go", tabindex: "0", onclick: () => select(e.id, false) },
      h("td", { class: "r dim" }, `#${e.id}`), h("td", {}, e.syscall),
      h("td", { class: "r" }, fmtNs(e.duration_ns)), h("td", { class: "r dim" }, `+${fmtNs(e.start_ns)}`),
      h("td", { style: "width:38%" }, phaseStrip(e.phases, e.duration_ns, animate ? i : 0)),
      h("td", { class: "r dim" }, e.ret));
    tr.dataset.id = e.id;
    tr.addEventListener("keydown", (k) => { if (k.key === "Enter") tr.click(); });
    return tr;
  });
  function select(id, scroll) {
    state.selected = id;
    rows.forEach((r) => r.classList.toggle("sel", +r.dataset.id === id));
    const e = v.slowest.find((x) => x.id === id);
    if (!e) { card.replaceChildren(); return; }
    card.replaceChildren(h("div", { class: "callcard rise" },
      h("h3", {}, `${e.syscall} `, h("span", {}, `#${e.id} · ${fmtNs(e.duration_ns)}`)),
      h("div", { class: "meta" }, `tid ${e.tid} · +${fmtNs(e.start_ns)} after exec · returned ${e.ret}${e.context_switches !== null ? ` · ${e.context_switches} switch-out(s)` : ""}`),
      e.phases ? bars({ label: "phases of the call", animate: true, width: 900, items: PHASES.map(([cls, k, name]) => ({
        label: cls, value: e.phases[k], cls, name, text: `${fmtNs(e.phases[k])}  ${pct(e.phases[k], e.duration_ns)}` })) })
        : h("p", { class: "dim" }, "No phase split for this call."),
      e.phases ? h("p", { class: "note" }, "Totals per state; they add up to the duration exactly but say nothing about the order.") : null));
    const row = rows.find((r) => +r.dataset.id === id);
    if (scroll && row) row.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
  }
  const slow = h("div", { class: "section" },
    kicker(h("b", {}, "slowest calls"), `${Math.min(v.slowest.length, v.events_total)} of ${fmtInt(v.events_total)} recorded`),
    v.slowest.length ? h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { class: "r" }, "id"), h("th", {}, "call"), h("th", { class: "r" }, "took"), h("th", { class: "r" }, "at"), h("th", {}, "running · runnable · blocked"), h("th", { class: "r" }, "ret"))),
      h("tbody", {}, rows))) : h("p", { class: "dim" }, m.threshold_ns === undefined ? "Basic mode records no individual calls." : "No call crossed the threshold."),
    keys(PHASES.map(([c, , n]) => [c, n]), "phases-keys"), card);

  // per syscall
  const sys = v.syscalls;
  const top = Math.max(1, ...sys.rows.map((r) => r.total_ns));
  const table = h("div", { class: "section" },
    kicker(h("b", {}, "by syscall"), "sorted by time inside the call"),
    sys.rows.length ? h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "syscall"), h("th", { class: "r" }, "calls"), h("th", { class: "r" }, "errors"), h("th", { class: "r" }, "total"), h("th", { class: "r" }, "max"), h("th", {}, ""))),
      h("tbody", {}, sys.rows.map((r, i) => h("tr", {},
        h("td", {}, r.name), h("td", { class: "r" }, fmtInt(r.count)), h("td", { class: "r dim" }, fmtInt(r.errors)),
        h("td", { class: "r" }, fmtNs(r.total_ns)), h("td", { class: "r dim" }, fmtNs(r.max_ns)),
        h("td", { style: "width:28%" }, delay(h("div", { class: "share", style: `width:${(100 * r.total_ns) / top}%` }), animate ? i * 30 : 0))))))) : h("p", { class: "dim" }, "No per-syscall data in this mode."),
    sys.covered_calls !== t.calls && sys.rows.length ? h("p", { class: "note" }, `Names cover ${fmtInt(sys.covered_calls)} of ${fmtInt(t.calls)} calls: a few intervals dropped the optional breakdown. The totals above are complete.`) : null);

  const notes = v.issues.length ? h("div", { class: "section" }, kicker(h("b", {}, "notes")), v.issues.map((i) => h("p", { class: "note" }, `! ${i}`))) : null;

  const parts = [patient, vitals, trace, time, faults, calls, h("div", { class: "section split" }, hist, tails), alarms, slow, table, notes].filter(Boolean);
  if (animate) parts.forEach((p, i) => rise(p, Math.min(i, 6)));
  main.replaceChildren(...parts);
  if (state.selected !== null) select(state.selected, false);
  if (!animate) window.scrollTo(0, scrollY);
}

// -------------------------------------------------------------- compare

async function renderCompare(a, b, token) {
  const list = await runs(true);
  if (token !== renderToken) return;
  const done = list.filter((r) => r.status === "complete");
  const pick = (name, value) => h("select", { "aria-label": `Run ${name}`, onchange: go },
    h("option", { value: "" }, `pick run ${name}`),
    done.map((r) => h("option", { value: r.run_id, selected: r.run_id === value }, `${r.workload} ${r.ipc} ${r.role}${r.graded ? "" : "  (extra)"} · ${r.run_id.slice(-6)}`)));
  const selA = pick("A", a), selB = pick("B", b);
  function go() { if (selA.value && selB.value) location.hash = `#/compare?a=${encodeURIComponent(selA.value)}&b=${encodeURIComponent(selB.value)}`; }
  const presets = [
    ["tcp vs vectored tcp · io consumer", "io-intensive", "net", "net-iovec", "consumer"],
    ["unix vs tcp · cpu consumer", "cpu-intensive", "unix", "net", "consumer"],
    ["shm vs tcp · io producer", "io-intensive", "shm", "net", "producer"],
  ].map(([label, w, i1, i2, role]) => {
    const x = list.find((r) => r.graded && r.workload === w && r.ipc === i1 && r.role === role);
    const y = list.find((r) => r.graded && r.workload === w && r.ipc === i2 && r.role === role);
    return x && y ? h("a", { href: `#/compare?a=${encodeURIComponent(x.run_id)}&b=${encodeURIComponent(y.run_id)}` }, label) : null;
  });
  const head = rise(h("div", {},
    h("div", { class: "ward-head" }, h("h2", {}, "Side by side")),
    h("div", { class: "pick" }, h("label", {}, h("i", { class: "sw sw-a" }), "A", selA), h("label", {}, h("i", { class: "sw sw-b" }), "B", selB)),
    h("div", { class: "presets" }, presets)), 0);
  if (!a || !b) { app.replaceChildren(head); return; }

  const c = await getJSON(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
  if (token !== renderToken) return;
  const table = h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "metric"), h("th", { class: "r" }, "A"), h("th", { class: "r" }, "B"), h("th", { class: "r" }, "B vs A"))),
    h("tbody", {}, c.rows.map((r) => h("tr", {},
      h("td", {}, r.metric.replaceAll("_", " ")),
      h("td", { class: "r", title: r.a_reason || "" }, r.a_text),
      h("td", { class: "r", title: r.b_reason || "" }, r.b_text),
      h("td", { class: "r" }, r.delta_percent === null ? "–" : h("span", { class: `delta ${r.delta_percent > 0 ? "up" : r.delta_percent < 0 ? "down" : ""}` },
        `${r.delta_percent > 0 ? "+" : ""}${r.delta_percent.toFixed(1)}%`))))));
  const ha = c.histograms.a, hb = c.histograms.b;
  const sa = ha.reduce((x, y) => x + y, 0), sb = hb.reduce((x, y) => x + y, 0);
  const items = c.buckets.flatMap((bk, i) => [
    { label: `${bk}  A`, value: sa ? ha[i] / sa : 0, cls: "a", name: "A", text: `${pct(ha[i], sa)}  (${fmtInt(ha[i])})` },
    { label: "B", value: sb ? hb[i] / sb : 0, cls: "b", name: "B", text: `${pct(hb[i], sb)}  (${fmtInt(hb[i])})` },
  ]);
  app.replaceChildren(head,
    rise(h("div", { class: "section split" },
      h("div", {}, kicker(h("b", {}, "numbers"), "one run each side"), table,
        c.differences.length ? h("p", { class: "note" }, `Also different: ${c.differences.join("; ")}.`) : null,
        h("p", { class: "note" }, "Single runs, so read this as a hint, not a verdict. `pulse check` wants three runs a side.")),
      h("div", {}, kicker(h("b", {}, "duration mix"), "share of each run's calls"),
        bars({ label: "duration mix", items, animate: true }),
        keys([["a", `A  ${c.a}`], ["b", `B  ${c.b}`]]))), 1));
}

// ---------------------------------------------------------------- clock

const clock = document.getElementById("clock");
const tickClock = () => { clock.textContent = new Date().toLocaleTimeString("en-GB"); };
tickClock();
setInterval(tickClock, 1000);

window.addEventListener("hashchange", route);
route();
