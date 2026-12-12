/* PULSE web client. Draws what /api returns; computes nothing it shows
   except unit conversions. All text goes through textContent. */
"use strict";

const app = document.getElementById("app");
const tip = document.getElementById("tooltip");
const SVGNS = "http://www.w3.org/2000/svg";
const PHASES = [
  ["running", "running_ns", "Running"],
  ["runnable", "runnable_ns", "Runnable (waiting for CPU)"],
  ["blocked", "blocked_ns", "Blocked (sleeping)"],
  ["unknown", "unknown_ns", "Unknown"],
];
const LIVE_POLL_MS = 1000;

let runsCache = null;
let liveTimer = null;
let renderToken = 0;

// ------------------------------------------------------------------ utils

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v; // CSSOM: allowed under the page's CSP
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
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  return el;
}

function fmtNs(ns) {
  if (ns === null || ns === undefined) return "–";
  const a = Math.abs(ns);
  if (a >= 1e9) return `${(ns / 1e9).toFixed(a >= 1e11 ? 0 : 2)} s`;
  if (a >= 1e6) return `${(ns / 1e6).toFixed(a >= 1e8 ? 0 : 2)} ms`;
  if (a >= 1e3) return `${(ns / 1e3).toFixed(a >= 1e5 ? 0 : 1)} µs`;
  return `${Math.round(ns)} ns`;
}
const fmtInt = (n) => (n === null || n === undefined ? "–" : Math.round(n).toLocaleString("en-US"));
const pct = (part, whole) => (whole ? `${((100 * part) / whole).toFixed(1)}%` : "–");

async function getJSON(url) {
  const res = await fetch(url, { cache: "no-store" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

function showTip(evt, title, rows) {
  tip.replaceChildren(h("div", { class: "t-title" }, title));
  for (const [cls, value, name] of rows) {
    const key = h("span", { class: `t-key ${cls ? "sw-" + cls : ""}` });
    tip.append(h("div", { class: "t-row" }, key, h("b", {}, value), h("span", { class: "t-name" }, name)));
  }
  tip.hidden = false;
  moveTip(evt);
}
function moveTip(evt) {
  const pad = 14;
  const r = tip.getBoundingClientRect();
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  if (x + r.width > window.innerWidth - 8) x = evt.clientX - r.width - pad;
  if (y + r.height > window.innerHeight - 8) y = evt.clientY - r.height - pad;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
function hideTip() { tip.hidden = true; }
function attachTip(el, title, rows) {
  el.setAttribute("tabindex", "0");
  el.addEventListener("pointermove", (e) => showTip(e, title, rows()));
  el.addEventListener("pointerleave", hideTip);
  el.addEventListener("focus", () => {
    const b = el.getBoundingClientRect();
    showTip({ clientX: b.right, clientY: b.top }, title, rows());
  });
  el.addEventListener("blur", hideTip);
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  // four gridlines: these maxima give round quarter steps
  for (const m of [1, 2, 4, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function legend(items) {
  return h("div", { class: "legend" },
    items.map(([cls, label]) => h("span", {}, h("i", { class: `sw-${cls}` }), label)));
}

// --------------------------------------------------------------- charts

/* Vertical stacked bars over intervals. series: [cls, key, label];
   rows: {label, values: {key: number}}. One tooltip per bar lists every series. */
function stackedBars({ series, rows, format, title }) {
  const W = 760, H = 220, m = { l: 56, r: 8, t: 10, b: 26 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const totalsArr = rows.map((r) => series.reduce((a, [, k]) => a + (r.values[k] || 0), 0));
  const max = niceMax(Math.max(0, ...totalsArr));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title });
  for (let i = 0; i <= 4; i++) {
    const y = m.t + ih - (ih * i) / 4;
    svg.append(s("line", { class: i ? "gridline" : "baseline", x1: m.l, x2: W - m.r, y1: y, y2: y }));
    const t = s("text", { x: m.l - 6, y: y + 4, "text-anchor": "end" });
    t.textContent = format((max * i) / 4);
    svg.append(t);
  }
  const n = Math.max(rows.length, 1);
  const band = iw / n;
  const bw = Math.max(1, Math.min(28, band - Math.max(1, band * 0.2)));
  const every = Math.ceil(n / 12);
  rows.forEach((r, i) => {
    const x = m.l + i * band + (band - bw) / 2;
    let y = m.t + ih;
    const g = s("g", { class: "mark" });
    series.forEach(([cls, k]) => {
      const v = r.values[k] || 0;
      if (!v) return;
      const hh = (ih * v) / max;
      const gap = hh > 3 ? 1 : 0; // 2px surface gap between stacked fills
      g.append(s("rect", { class: `sw-${cls}`, x, y: y - hh + gap, width: bw, height: Math.max(0.5, hh - gap), rx: bw > 6 ? 2 : 0 }));
      y -= hh;
    });
    svg.append(g);
    const hit = s("rect", { class: "hit", x: m.l + i * band, y: m.t, width: band, height: ih });
    attachTip(hit, r.label, () => series.map(([cls, k, label]) => [cls, format(r.values[k] || 0), label]));
    svg.append(hit);
    if (i % every === 0) {
      const t = s("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" });
      t.textContent = r.tick;
      svg.append(t);
    }
  });
  return svg;
}

/* Horizontal bars, one per category, with a direct value label. */
function hBars({ items, title, width = 760 }) {
  const W = width, rowH = 30, m = { l: 84, r: 140 };
  const H = items.length * rowH + 8;
  const max = Math.max(1, ...items.map((d) => d.value));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title });
  svg.append(s("line", { class: "baseline", x1: m.l, x2: m.l, y1: 0, y2: H - 4 }));
  items.forEach((d, i) => {
    const y = 4 + i * rowH;
    const w = ((W - m.l - m.r) * d.value) / max;
    const lab = s("text", { x: m.l - 8, y: y + 15, "text-anchor": "end" });
    lab.textContent = d.label;
    svg.append(lab);
    const g = s("g", { class: "mark" });
    g.append(s("rect", { class: `sw-${d.cls}`, x: m.l, y: y + 4, width: Math.max(d.value ? 2 : 0, w), height: 16, rx: 3 }));
    svg.append(g);
    const val = s("text", { x: m.l + w + 8, y: y + 16 });
    val.textContent = d.text;
    svg.append(val);
    const hit = s("rect", { class: "hit", x: 0, y, width: W, height: rowH });
    attachTip(hit, d.label, () => [[d.cls, d.text, d.tipName || ""]]);
    svg.append(hit);
  });
  return svg;
}

function phaseStrip(phases, duration) {
  const bar = h("div", { class: "phasebar", role: "img" });
  if (!phases) {
    bar.setAttribute("aria-label", "no phase decomposition");
    bar.append(h("span", { style: "width:100%", class: "muted" }));
    return bar;
  }
  const label = PHASES.map(([, k, name]) => `${name} ${fmtNs(phases[k])}`).join(", ");
  bar.setAttribute("aria-label", label);
  for (const [cls, k] of PHASES) {
    const v = phases[k];
    if (!v) continue;
    const w = (100 * v) / duration;
    if (w < 0.2) continue;
    bar.append(h("span", { class: `sw-${cls}`, style: `width:${w}%` }));
  }
  attachTip(bar, `${fmtNs(duration)} call`, () =>
    PHASES.map(([cls, k, name]) => [cls, `${fmtNs(phases[k])} (${pct(phases[k], duration)})`, name]));
  return bar;
}

function bucketCls(i) { return `b${i}`; }

// --------------------------------------------------------------- routing

function route() {
  clearTimeout(liveTimer);
  hideTip();
  const hash = location.hash || "#/overview";
  const [path, query] = hash.slice(1).split("?");
  const parts = path.split("/").filter(Boolean);
  const view = parts[0] || "overview";
  document.querySelectorAll("nav a").forEach((a) =>
    a.classList.toggle("active", a.dataset.view === view));
  const token = ++renderToken;
  const params = new URLSearchParams(query || "");
  const done = (p) => p.catch((err) => {
    if (token === renderToken) app.replaceChildren(h("div", { class: "card error" }, h("h2", {}, "Could not load"), h("p", {}, err.message)));
  });
  if (view === "run") done(renderRun(decodeURIComponent(parts[1] || ""), token));
  else if (view === "compare") done(renderCompare(params.get("a"), params.get("b"), token));
  else done(renderOverview(token));
}

async function runs(force) {
  if (!runsCache || force) runsCache = await getJSON("/api/runs");
  return runsCache;
}

// --------------------------------------------------------------- overview

async function renderOverview(token) {
  const [matrix, list] = await Promise.all([getJSON("/api/matrix"), runs(true)]);
  if (token !== renderToken) return;
  const byKey = new Map(matrix.cells.map((c) => [`${c.workload}|${c.ipc}|${c.role}`, c]));
  const workloads = ["market-data", "cpu-intensive", "io-intensive"];
  const ipcs = ["shm", "unix", "net", "net-iovec"];
  const roles = ["producer", "consumer"];

  const head = h("tr", {}, h("th", {}), ipcs.flatMap((ipc) => roles.map((r) => h("th", {}, `${ipc}`, h("br"), h("span", { class: "muted" }, r)))));
  const body = workloads.map((w) => h("tr", {},
    h("th", { class: "row" }, w),
    ipcs.flatMap((ipc) => roles.map((role) => {
      const c = byKey.get(`${w}|${ipc}|${role}`);
      if (!c) return h("td", {}, h("div", { class: "cell missing" }, ipc === "net-iovec" && w !== "io-intensive" ? "n/a" : "no run"));
      const bar = h("div", { class: "minibar", role: "img",
        "aria-label": matrix.buckets.map((b, i) => `${b}: ${c.histogram[i]}`).join(", ") });
      c.histogram.forEach((v, i) => { if (v) bar.append(h("span", { class: `sw-${bucketCls(i)}`, style: `flex:${v}` })); });
      attachTip(bar, `${w} ${ipc} ${role}`, () => matrix.buckets.map((b, i) => [bucketCls(i), `${fmtInt(c.histogram[i])} (${pct(c.histogram[i], c.calls)})`, b]));
      const inner = [h("div", { class: "calls" }, fmtInt(c.calls), " ", h("small", {}, "calls")),
        h("div", { class: "muted" }, `${c.samples} sample${c.samples === 1 ? "" : "s"} · ${fmtInt(c.errors)} errors`), bar];
      return h("td", {}, c.run_id ? h("a", { class: "cell", href: `#/run/${encodeURIComponent(c.run_id)}` }, inner) : h("div", { class: "cell" }, inner));
    }))));

  const graded = list.filter((r) => r.graded);
  const envs = [...new Set(graded.map((r) => `${r.environment} (${r.kernel})`))];

  app.replaceChildren(
    h("div", { class: "card" },
      h("h2", {}, "Graded runs: syscalls per run"),
      h("p", { class: "hint" }, "Each cell is one results/<workload>-<ipc>-<role>.json. The strip splits its calls by duration bucket. Open a cell for intervals, phases and diagnosis."),
      h("div", { style: "overflow:auto" }, h("table", { class: "matrix" }, h("thead", {}, head), h("tbody", {}, body))),
      legend(matrix.buckets.map((b, i) => [bucketCls(i), b])),
      h("p", { class: "hint", style: "margin-top:12px" }, `Measured on: ${envs.join("; ") || "–"}. ${list.length} recordings on disk, ${graded.length} behind grading files.`)));
}

// --------------------------------------------------------------- run view

function runList(list, current) {
  const filter = h("input", { type: "search", placeholder: "Filter runs…", "aria-label": "Filter runs" });
  const box = h("div");
  const draw = () => {
    const q = filter.value.toLowerCase();
    box.replaceChildren();
    let group = null;
    for (const r of list) {
      if (q && !r.run_id.toLowerCase().includes(q)) continue;
      if (r.workload !== group) { group = r.workload; box.append(h("div", { class: "group" }, group || "other")); }
      const badges = [];
      if (r.status === "recording") badges.push(h("span", { class: "badge live" }, "live"));
      else if (r.status !== "complete") badges.push(h("span", { class: "badge" }, r.status));
      if (r.graded) badges.push(h("span", { class: "badge" }, "graded"));
      box.append(h("a", { href: `#/run/${encodeURIComponent(r.run_id)}`, class: r.run_id === current ? "active" : "" },
        `${r.ipc} ${r.role} `, ...badges,
        h("span", { class: "meta mono" }, r.run_id.slice(-12), r.duration_ns ? ` · ${fmtNs(r.duration_ns)}` : "")));
    }
  };
  filter.addEventListener("input", draw);
  draw();
  return h("aside", { class: "card runlist" }, filter, box);
}

function tile(label, value, note) {
  return h("div", { class: "tile" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), note ? h("div", { class: "note" }, note) : null);
}

async function renderRun(runId, token) {
  const list = await runs(!runId);
  if (token !== renderToken) return;
  if (!runId) {
    const first = list.find((r) => r.graded) || list[0];
    if (first) { location.replace(`#/run/${encodeURIComponent(first.run_id)}`); return; }
    app.replaceChildren(h("div", { class: "empty" }, "No recordings found."));
    return;
  }
  const main = h("section", { class: "stack" }, h("div", { class: "empty" }, "Loading…"));
  app.replaceChildren(h("div", { class: "layout" }, runList(list, runId), main));
  let selected = null;

  const load = async () => {
    main.classList.add("refreshing");
    const v = await getJSON(`/api/runs/${encodeURIComponent(runId)}`);
    if (token !== renderToken) return;
    main.classList.remove("refreshing");
    drawRun(main, v, selected, (id) => { selected = id; });
    if (v.live) liveTimer = setTimeout(() => load().catch(() => {}), LIVE_POLL_MS);
    else if (list.find((r) => r.run_id === runId)?.status === "recording") runs(true);
  };
  await load();
}

function drawRun(main, v, selectedId, onSelect) {
  const m = v.metadata || {};
  const t = v.totals;
  const sc = v.scheduler;
  const scrollY = window.scrollY;

  const badges = [];
  if (v.live) badges.push(h("span", { class: "badge live" }, "recording"));
  else if (m.status) badges.push(h("span", { class: "badge" }, m.status));
  if (m.mode) badges.push(h("span", { class: "badge" }, `${m.mode} mode`));
  if (m.threshold_ns !== undefined) badges.push(h("span", { class: "badge" }, `events ≥ ${fmtNs(m.threshold_ns)}`));
  if (m.environment) badges.push(h("span", { class: "badge" }, `${m.environment} · ${m.kernel}`));

  const head = h("div", { class: "card runhead" },
    h("h2", { class: "mono" }, v.run_id),
    h("p", { class: "meta" }, m.workload ? `${m.workload} / ${m.ipc} / ${m.role} · pid ${m.pid}` : "grading file"),
    h("div", { class: "badges" }, badges));

  const tiles = h("div", { class: "tiles" },
    tile("Lifetime", fmtNs(t.duration_ns), `${v.samples.length} interval${v.samples.length === 1 ? "" : "s"}`),
    tile("Syscalls", fmtInt(t.calls), t.calls_per_s !== null ? `${fmtInt(t.calls_per_s)} / s` : null),
    tile("Errors", fmtInt(t.errors), t.error_rate !== null ? `${(100 * t.error_rate).toFixed(2)}% of calls` : null),
    sc ? tile("CPU time", fmtNs(sc.cpu_ns), t.duration_ns ? `${pct(sc.cpu_ns, t.duration_ns)} of lifetime` : null) : null,
    sc ? tile("Blocked", fmtNs(sc.blocked_ns), "off-CPU, sleeping") : null,
    sc ? tile("Runnable", fmtNs(sc.runnable_ns), "off-CPU, waiting for a CPU") : null,
    sc ? tile("Switch-outs", fmtInt(sc.context_switches), sc.migrations !== null ? `${fmtInt(sc.migrations)} migrations` : null) : null,
    tile("Slow-call events", fmtInt(v.events_total), m.dropped_events !== undefined ? `${fmtInt(m.dropped_events)} dropped` : null));

  const issues = v.issues.length ? h("div", { class: "card" }, h("h2", {}, "Notes"), h("ul", { class: "issues" }, v.issues.map((i) => h("li", {}, i)))) : null;

  // time per interval: where the wall clock went
  const hasSched = v.samples.some((x) => x.cpu_percent !== null);
  const tick = (x) => (x.start_ns !== null ? `${(x.start_ns / 1e9).toFixed(x.start_ns < 1e10 ? 1 : 0)}s` : `#${x.i}`);
  const timeChart = hasSched ? h("div", { class: "card" },
    h("h2", {}, "Where the time went, per interval"),
    h("p", { class: "hint" }, "Thread time in each interval, from the scheduler hooks. Blocked = sleeping (I/O, waiting for a peer); runnable = ready but waiting for a CPU."),
    stackedBars({
      title: "time per interval",
      series: [["running", "run", "Running"], ["runnable", "runnable", "Runnable"], ["blocked", "blocked", "Blocked"]],
      rows: v.samples.map((x) => ({
        label: `Interval ${x.i} · starts ${tick(x)} · ${fmtNs(x.elapsed_ns)}`, tick: tick(x),
        values: { run: x.cpu_percent === null ? 0 : (x.cpu_percent / 100) * x.elapsed_ns, runnable: x.runnable_ns || 0, blocked: x.blocked_ns || 0 },
      })),
      format: fmtNs,
    }),
    legend([["running", "Running"], ["runnable", "Runnable"], ["blocked", "Blocked"]])) : null;

  const callsChart = h("div", { class: "card" },
    h("h2", {}, "Syscalls per interval, by duration"),
    h("p", { class: "hint" }, "Counts per sampling interval, stacked by duration bucket (darker = slower)."),
    stackedBars({
      title: "syscalls per interval",
      series: v.buckets.map((b, i) => [bucketCls(i), `b${i}`, b]),
      rows: v.samples.map((x) => ({
        label: `Interval ${x.i} · starts ${tick(x)} · ${fmtInt(x.calls)} calls`, tick: tick(x),
        values: Object.fromEntries(x.histogram.map((c, i) => [`b${i}`, c])),
      })),
      format: (n) => fmtInt(n),
    }),
    legend(v.buckets.map((b, i) => [bucketCls(i), b])));

  const hist = h("div", { class: "card" },
    h("h2", {}, "Duration histogram"),
    h("p", { class: "hint" }, "All matched calls of the run."),
    hBars({ title: "duration histogram", width: 460, items: v.buckets.map((b, i) => ({
      label: b, value: t.histogram[i], cls: bucketCls(i),
      text: `${fmtInt(t.histogram[i])} (${pct(t.histogram[i], t.calls)})`, tipName: "calls" })) }));

  const tail = h("div", { class: "card" },
    h("h2", {}, "Tail latency"),
    h("p", { class: "hint" }, "Exact from lossless slow-call events when possible; otherwise the histogram bin that holds the rank."),
    h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "percentile"), h("th", { class: "num" }, "value"), h("th", {}, "source"))),
      h("tbody", {}, v.tail.map((x) => h("tr", {},
        h("td", {}, `p${+(x.p * 100).toFixed(1)}`),
        h("td", { class: "num" }, x.n === 0 ? "no calls" : x.exact_ns !== null ? fmtNs(x.exact_ns) : x.interval.text),
        h("td", { class: "muted" }, x.source + (x.poorly_sampled ? " · poorly sampled" : "")))))));

  // findings
  const a = v.analysis;
  const findings = h("div", { class: "card" },
    h("h2", {}, "Diagnosis"),
    h("p", { class: "hint" }, a.summary),
    a.findings.length ? a.findings.map((f) => h("div", { class: "finding" },
      h("h3", {}, h("span", { class: `sev ${f.severity}` }, f.severity), f.title),
      h("p", {}, f.explanation),
      f.alternatives && f.alternatives.length ? h("ul", {}, f.alternatives.map((x) => h("li", {}, x))) : null,
      f.next_experiment ? h("p", {}, h("b", {}, "Next experiment: "), f.next_experiment) : null,
      f.evidence && f.evidence.length ? h("div", { class: "evidence" }, "Evidence: ", f.evidence.map((p) => {
        const m2 = /^\/events\/(\d+)/.exec(p);
        const target = m2 ? v.slowest.find((e) => e.index === +m2[1]) : null;
        return target ? h("a", { href: "#", class: "mono", onclick: (e) => { e.preventDefault(); onSelect(target.id); highlight(target.id); } }, h("code", {}, p)) : h("code", {}, p);
      })) : null)) : h("p", { class: "muted" }, "No findings."),
    a.limitations && a.limitations.length ? h("details", {}, h("summary", {}, "Limitations"), h("ul", {}, a.limitations.map((x) => h("li", {}, x)))) : null);

  // slowest calls with phases
  const detail = h("div");
  const showDetail = (e) => {
    if (!e) { detail.replaceChildren(); return; }
    detail.replaceChildren(h("div", { class: "card" },
      h("h2", {}, `Call #${e.id}: ${e.syscall} took ${fmtNs(e.duration_ns)}`),
      h("p", { class: "hint" }, `tid ${e.tid} · started ${fmtNs(e.start_ns)} after launch · returned ${e.ret}` + (e.context_switches !== null ? ` · ${e.context_switches} switch-out(s)` : "")),
      e.phases ? h("div", {},
        hBars({ title: "phases of the call", items: PHASES.map(([cls, k, name]) => ({
          label: cls, value: e.phases[k], cls, text: `${fmtNs(e.phases[k])} (${pct(e.phases[k], e.duration_ns)})`, tipName: name })) }),
        h("p", { class: "hint", style: "margin-top:8px" }, "Totals per phase; they add up to the duration exactly. They do not show the order of the transitions."))
        : h("p", { class: "muted" }, "No phase decomposition for this call.")));
  };
  const rows = v.slowest.map((e) => {
    const tr = h("tr", { class: "clickable", "data-id": e.id, tabindex: "0",
      onclick: () => { onSelect(e.id); highlight(e.id); } },
      h("td", { class: "num mono" }, `#${e.id}`),
      h("td", {}, e.syscall),
      h("td", { class: "num" }, fmtNs(e.duration_ns)),
      h("td", { class: "num muted" }, fmtNs(e.start_ns)),
      h("td", { style: "width:35%" }, phaseStrip(e.phases, e.duration_ns)),
      h("td", { class: "num" }, e.ret));
    tr.addEventListener("keydown", (k) => { if (k.key === "Enter") tr.click(); });
    return tr;
  });
  const highlight = (id) => {
    rows.forEach((r) => r.classList.toggle("selected", +r.dataset.id === id));
    showDetail(v.slowest.find((e) => e.id === id));
    const row = rows.find((r) => +r.dataset.id === id);
    if (row) row.scrollIntoView({ block: "nearest" });
  };
  const slow = h("div", { class: "card" },
    h("h2", {}, `Slowest calls (${Math.min(v.slowest.length, v.events_total)} of ${fmtInt(v.events_total)} events)`),
    h("p", { class: "hint" }, "Each bar splits one call into running, runnable, blocked and unknown time. Click a row for details."),
    v.slowest.length ? h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { class: "num" }, "id"), h("th", {}, "syscall"), h("th", { class: "num" }, "duration"), h("th", { class: "num" }, "start"), h("th", {}, "phases"), h("th", { class: "num" }, "ret"))),
      h("tbody", {}, rows))) : h("p", { class: "muted" }, m.threshold_ns === undefined ? "Basic mode: no per-call events." : "No call reached the threshold."),
    legend(PHASES.map(([cls, , name]) => [cls, name])));

  // syscall table
  const sys = v.syscalls;
  const maxTotal = Math.max(1, ...sys.rows.map((r) => r.total_ns));
  const sysCard = h("div", { class: "card" },
    h("h2", {}, "Per-syscall breakdown"),
    h("p", { class: "hint" }, sys.covered_calls === t.calls ? "Sorted by total time spent in the call." :
      `Covers ${fmtInt(sys.covered_calls)} of ${fmtInt(t.calls)} calls (${pct(sys.covered_calls, t.calls)}): some intervals omitted the optional breakdown. Totals above are complete.`),
    sys.rows.length ? h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "syscall"), h("th", { class: "num" }, "calls"), h("th", { class: "num" }, "errors"), h("th", { class: "num" }, "total"), h("th", { class: "num" }, "max"), h("th", {}, "share of syscall time"))),
      h("tbody", {}, sys.rows.map((r) => h("tr", {},
        h("td", { class: "mono" }, r.name), h("td", { class: "num" }, fmtInt(r.count)), h("td", { class: "num" }, fmtInt(r.errors)),
        h("td", { class: "num" }, fmtNs(r.total_ns)), h("td", { class: "num" }, fmtNs(r.max_ns)),
        h("td", { style: "width:30%" }, h("div", { class: "phasebar", style: "min-width:60px" }, h("span", { class: "sw-b2", style: `width:${(100 * r.total_ns) / maxTotal}%` })))))))) : h("p", { class: "muted" }, "No per-syscall data (basic mode or grading file)."));

  main.replaceChildren(...[head, tiles, issues, timeChart, callsChart,
    h("div", { class: "grid2" }, hist, tail), findings, slow, detail, sysCard].filter(Boolean));
  if (selectedId !== null && v.slowest.some((e) => e.id === selectedId)) highlight(selectedId);
  window.scrollTo(0, scrollY);
}

// --------------------------------------------------------------- compare

async function renderCompare(a, b, token) {
  const list = await runs(true);
  if (token !== renderToken) return;
  const done = list.filter((r) => r.status !== "failed");
  const pick = (name, value) => h("select", { "aria-label": `Run ${name}`, onchange: go },
    h("option", { value: "" }, `choose run ${name}…`),
    done.map((r) => h("option", { value: r.run_id, selected: r.run_id === value }, `${r.workload} ${r.ipc} ${r.role}${r.graded ? " ★" : ""} · ${r.run_id.slice(-12)}`)));
  const selA = pick("A", a), selB = pick("B", b);
  function go() {
    if (selA.value && selB.value) location.hash = `#/compare?a=${encodeURIComponent(selA.value)}&b=${encodeURIComponent(selB.value)}`;
  }
  const presets = [
    ["TCP vs vectored TCP (io consumer)", "io-intensive", "net", "net-iovec", "consumer"],
    ["UNIX vs TCP (cpu consumer)", "cpu-intensive", "unix", "net", "consumer"],
    ["shm vs TCP (io producer)", "io-intensive", "shm", "net", "producer"],
  ].map(([label, w, i1, i2, role]) => {
    const x = list.find((r) => r.graded && r.workload === w && r.ipc === i1 && r.role === role);
    const y = list.find((r) => r.graded && r.workload === w && r.ipc === i2 && r.role === role);
    return x && y ? h("a", { href: `#/compare?a=${encodeURIComponent(x.run_id)}&b=${encodeURIComponent(y.run_id)}`, class: "badge" }, label) : null;
  });
  const top = h("div", { class: "card" }, h("h2", {}, "Compare two runs"),
    h("div", { class: "pickers" }, h("label", {}, h("i", { class: "legend-key sw-a", style: "width:12px;height:12px;border-radius:3px;display:inline-block" }), selA),
      h("label", {}, h("i", { class: "legend-key sw-b", style: "width:12px;height:12px;border-radius:3px;display:inline-block" }), selB)),
    h("div", { class: "pickers" }, h("span", { class: "muted" }, "Examples:"), presets));
  if (!a || !b) { app.replaceChildren(top, h("div", { class: "empty" }, "Pick two runs.")); return; }

  const c = await getJSON(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
  if (token !== renderToken) return;
  const table = h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "metric"), h("th", { class: "num" }, "A"), h("th", { class: "num" }, "B"), h("th", { class: "num" }, "change B vs A"))),
    h("tbody", {}, c.rows.map((r) => h("tr", {},
      h("td", {}, r.metric),
      h("td", { class: "num", title: r.a_reason || "" }, r.a_text),
      h("td", { class: "num", title: r.b_reason || "" }, r.b_text),
      h("td", { class: "num" }, r.delta_percent === null ? "–" :
        h("span", {}, h("span", { class: "arrow", "aria-hidden": "true" }, r.delta_percent > 0 ? "▲" : r.delta_percent < 0 ? "▼" : "="), `${r.delta_percent > 0 ? "+" : ""}${r.delta_percent.toFixed(1)}%`))))));

  const ha = c.histograms.a, hb = c.histograms.b;
  const sa = ha.reduce((x, y) => x + y, 0), sb = hb.reduce((x, y) => x + y, 0);
  const items = [];
  c.buckets.forEach((bk, i) => {
    items.push({ label: `${bk} A`, value: sa ? ha[i] / sa : 0, cls: "a", text: `${pct(ha[i], sa)} (${fmtInt(ha[i])})`, tipName: "A" });
    items.push({ label: `${bk} B`, value: sb ? hb[i] / sb : 0, cls: "b", text: `${pct(hb[i], sb)} (${fmtInt(hb[i])})`, tipName: "B" });
  });
  app.replaceChildren(top,
    h("div", { class: "grid2" },
      h("div", { class: "card" }, h("h2", {}, "Metrics"),
        h("p", { class: "hint" }, "Single runs: an exploratory comparison, not a regression verdict (that needs ≥3 runs per side: pulse check)."),
        table,
        c.differences.length ? h("div", { class: "evidence", style: "margin-top:10px" }, "Also different: ", c.differences.join("; ")) : null),
      h("div", { class: "card" }, h("h2", {}, "Duration mix"),
        h("p", { class: "hint" }, "Share of each run's calls per bucket, so runs of different size compare by shape."),
        hBars({ title: "duration mix A vs B", width: 460, items }),
        legend([["a", `A · ${c.a}`], ["b", `B · ${c.b}`]]))));
}

// --------------------------------------------------------------- theme

function applyTheme(t) {
  if (t) document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
}
document.getElementById("theme").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  const next = dark ? "light" : "dark";
  try { localStorage.setItem("pulse-theme", next); } catch (e) { /* private mode */ }
  applyTheme(next);
});
try { applyTheme(localStorage.getItem("pulse-theme")); } catch (e) { /* ignore */ }

window.addEventListener("hashchange", route);
route();
