"""Self-contained interactive HTML page, written from the model alone.

The page embeds the model as JSON and draws it in the browser: an estate graph (jobs, then the
transformations they run, then the tables and files those read and write), and a flow view per job or
transformation laid out from the positions Spoon saved. No outside scripts, fonts or requests.
All text from the model is inserted as text, never as HTML.
"""

from __future__ import annotations

import html
import json

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { --bg:#f7f7f5; --panel:#fff; --ink:#1d2330; --muted:#5d6577; --line:#d8dbe2; --job:#e8eefc; --jobb:#3b5bdb;
  --tr:#e9f6ef; --trb:#2b8a3e; --tab:#fff4e6; --tabb:#d9480f; --file:#f3f0ff; --fileb:#6741d9; --miss:#ffe3e3; --missb:#c92a2a;
  --read:#1c7ed6; --write:#e8590c; --err:#c92a2a; --warn:#e67700; --ok:#2b8a3e; }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; color:var(--ink); background:var(--bg); }
header { padding:12px 18px; background:var(--panel); border-bottom:1px solid var(--line); display:flex; flex-wrap:wrap; gap:8px 18px; align-items:center; }
header h1 { font-size:18px; margin:0; }
header .stats { display:flex; gap:6px; flex-wrap:wrap; }
.chip { padding:2px 8px; border-radius:10px; background:#eef0f4; font-size:12px; color:var(--muted); }
.chip.err { background:#ffe3e3; color:#a61e1e; } .chip.warn { background:#fff3bf; color:#8a5300; }
header nav { margin-left:auto; display:flex; gap:12px; flex-wrap:wrap; }
header nav a { color:#1c5fc4; text-decoration:none; } header nav a:hover { text-decoration:underline; }
main { display:grid; grid-template-columns:250px 1fr 360px; height:calc(100vh - 58px); min-height:480px; }
aside, section#detail { overflow:auto; background:var(--panel); }
aside { border-right:1px solid var(--line); padding:10px; }
section#detail { border-left:1px solid var(--line); padding:12px 14px; }
aside input { width:100%; padding:6px 8px; border:1px solid var(--line); border-radius:6px; margin-bottom:8px; }
aside h3 { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:12px 0 4px; }
aside ul { list-style:none; margin:0; padding:0; }
aside li { padding:3px 6px; border-radius:5px; cursor:pointer; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
aside li:hover, aside li.sel { background:#eef3ff; }
aside li .n { float:right; font-size:11px; color:var(--muted); }
aside li.issue { white-space:normal; font-size:12.5px; }
#canvas { position:relative; overflow:auto; }
#toolbar { position:sticky; top:0; left:0; z-index:2; display:flex; gap:10px; align-items:center; padding:8px 12px; background:rgba(247,247,245,.94); border-bottom:1px solid var(--line); }
#toolbar button { border:1px solid var(--line); background:var(--panel); border-radius:6px; padding:4px 10px; cursor:pointer; }
#toolbar .crumb { font-weight:600; }
.legend { display:flex; gap:12px; flex-wrap:wrap; font-size:12px; color:var(--muted); }
.legend i { display:inline-block; width:18px; height:0; border-top:2px solid; vertical-align:middle; margin-right:4px; }
svg { display:block; }
.node rect { stroke-width:1.5; rx:7; }
.node text { font-size:12.5px; fill:var(--ink); pointer-events:none; }
.node text.sub { font-size:10.5px; fill:var(--muted); }
.node { cursor:pointer; }
.node.job rect { fill:var(--job); stroke:var(--jobb); } .node.transformation rect { fill:var(--tr); stroke:var(--trb); }
.node.table rect { fill:var(--tab); stroke:var(--tabb); } .node.file rect { fill:var(--file); stroke:var(--fileb); }
.node.missing rect { fill:var(--miss); stroke:var(--missb); stroke-dasharray:4 3; }
.node.src rect { fill:#e7f5ff; stroke:#1c7ed6; } .node.sink rect { fill:var(--tab); stroke:var(--tabb); }
.node.step rect { fill:var(--tr); stroke:var(--trb); } .node.entry rect { fill:#f1f3f5; stroke:#868e96; }
.edge.broken { stroke:var(--err); stroke-dasharray:3 3; }
.node.unknown rect { stroke-dasharray:3 3; }
.node.sel rect { stroke-width:3.2; }
.edge { fill:none; stroke:#8a93a6; stroke-width:1.4; }
.edge.read { stroke:var(--read); stroke-dasharray:5 3; } .edge.write { stroke:var(--write); }
.edge.failure, .edge.error { stroke:var(--err); stroke-dasharray:5 3; } .edge.success { stroke:var(--ok); }
.edge.disabled { stroke:#c4c8d0; stroke-dasharray:2 4; }
.dim .node:not(.hl) { opacity:.25; } .dim .edge:not(.hl) { opacity:.12; } .dim .elabel:not(.hl) { opacity:.15; }
.edge.hl { stroke-width:2.6; }
.elabel { font-size:10.5px; fill:var(--muted); }
.badge circle { stroke:#fff; stroke-width:1.5; } .badge text { font-size:10px; fill:#fff; font-weight:700; text-anchor:middle; }
#detail h2 { font-size:16px; margin:0 0 2px; word-break:break-word; } #detail .kind { color:var(--muted); font-size:12px; margin-bottom:10px; }
#detail h4 { margin:14px 0 4px; font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
#detail table { border-collapse:collapse; width:100%; font-size:12.5px; }
#detail td, #detail th { border-bottom:1px solid #eceef2; padding:3px 4px; text-align:left; vertical-align:top; word-break:break-word; }
#detail pre { background:#f4f5f8; padding:8px; border-radius:6px; overflow:auto; font-size:12px; white-space:pre-wrap; }
#detail a, #detail button.link { color:#1c5fc4; cursor:pointer; background:none; border:0; padding:0; font:inherit; text-align:left; }
#detail .tag { display:inline-block; padding:0 6px; margin:1px 2px 1px 0; border-radius:8px; background:#eef0f4; font-size:12px; }
#detail .iss { margin:4px 0; padding:5px 7px; border-radius:6px; font-size:12.5px; }
#detail .iss.error { background:#fff0f0; border-left:3px solid var(--err); } #detail .iss.warning { background:#fff8e6; border-left:3px solid var(--warn); }
#detail .iss.info { background:#f1f3f5; border-left:3px solid #868e96; }
#detail .open { display:inline-block; margin:8px 0; padding:5px 10px; border:1px solid var(--jobb); border-radius:6px; color:var(--jobb); background:#fff; cursor:pointer; }
.empty { color:var(--muted); }
@media (max-width: 980px) { main { grid-template-columns:1fr; height:auto; } aside { max-height:220px; } #canvas { height:70vh; } }
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <div class="stats" id="stats"></div>
  <nav id="links"></nav>
</header>
<main>
  <aside>
    <input id="search" type="search" placeholder="Filter jobs, steps, tables" aria-label="Filter">
    <div id="lists"></div>
  </aside>
  <div id="canvas">
    <div id="toolbar"></div>
    <div id="graph"></div>
  </div>
  <section id="detail"></section>
</main>
<script id="model" type="application/json">__MODEL__</script>
<script id="config" type="application/json">__CONFIG__</script>
<script>
"use strict";
const M = JSON.parse(document.getElementById("model").textContent);
const CFG = JSON.parse(document.getElementById("config").textContent);
const SVGNS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
  }
  return el;
}
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined) continue;
    el.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid);
  }
  return el;
}
function clip(t, n) { t = String(t || ""); return t.length > n ? t.slice(0, n - 1) + "\u2026" : t; }
function issuesFor(file, where) {
  return M.issues.filter(i => i.file === file && (where === undefined || i.where === where));
}

// ---------------------------------------------------------------- header and lists
document.title = CFG.title;
$("title").textContent = CFG.title;
const S = M.summary;
for (const [label, n, cls] of [["jobs", S.jobs], ["transformations", S.transformations], ["steps", S.steps],
     ["tables", S.tables], ["files", S.files_read_or_written], ["errors", S.issues.error, "err"],
     ["warnings", S.issues.warning, "warn"]]) {
  $("stats").appendChild(h("span", {class: "chip " + (n && cls ? cls : "")}, `${n} ${label}`));
}
for (const l of CFG.links) $("links").appendChild(h("a", {href: l.url}, l.label));

const files = M.files;
const jobs = Object.values(files).filter(f => f.kind === "job");
const trans = Object.values(files).filter(f => f.kind === "transformation");
const objects = Object.values(M.objects);

function renderLists(filter) {
  const q = (filter || "").toLowerCase();
  const box = $("lists");
  box.textContent = "";
  const match = (...t) => !q || t.some(x => String(x || "").toLowerCase().includes(q));
  const section = (title, items) => {
    if (!items.length) return;
    box.appendChild(h("h3", {}, `${title} (${items.length})`));
    box.appendChild(h("ul", {}, items));
  };
  const count = (f) => (f.issue_count && (f.issue_count.error + f.issue_count.warning)) || "";
  const fileItem = (f) => h("li", {title: f.path, onclick: () => go({f: f.path})}, f.name, h("span", {class: "n"}, String(count(f))));
  section("Jobs", jobs.filter(f => match(f.name, f.path, ...(f.entries || []).map(e => e.name))).map(fileItem));
  section("Transformations", trans.filter(f => match(f.name, f.path, ...(f.steps || []).map(e => e.name))).map(fileItem));
  const objItem = (o) => h("li", {title: o.key, onclick: () => go({o: o.key})}, o.kind === "file" ? o.name : `${o.name}`,
    h("span", {class: "n"}, o.connection || ""));
  section("Tables", objects.filter(o => o.kind === "table" && match(o.key)).map(objItem));
  section("Files", objects.filter(o => o.kind === "file" && match(o.key)).map(objItem));
  section("Issues", M.issues.filter(i => i.severity !== "info" && match(i.code, i.message, i.file)).map(i =>
    h("li", {class: "issue", onclick: () => go(i.where_kind === "variable" || !i.where ? {f: i.file} : {f: i.file, s: i.where})},
      h("b", {style: `color:${i.severity === "error" ? "var(--err)" : "var(--warn)"}`}, i.code), " ", i.message)));
}
$("search").addEventListener("input", (e) => renderLists(e.target.value));

// ---------------------------------------------------------------- estate graph
const NW = 230, NH = 38, GAPY = 12, COLW = 300;

function estateGraph() {
  const nodes = new Map(), edges = [];
  const add = (id, kind, label, sub, ref) => { if (!nodes.has(id)) nodes.set(id, {id, kind, label, sub, ref}); return nodes.get(id); };
  for (const f of Object.values(files)) {
    const n = add("f:" + f.path, f.kind, f.name, f.path, f);
    n.unknown = (f.steps || f.entries || []).some(x => !x.known);
    for (const c of f.calls) {
      if (c.status === "found") edges.push({from: "f:" + f.path, to: "f:" + c.path, kind: "call", label: c.entry});
      else {
        const id = "m:" + (c.path || c.filename);
        add(id, "missing", (c.path || c.filename || "").split("/").pop(), c.status === "missing" ? "missing file" : c.status,
            {missing: true, path: c.path || c.filename, status: c.status, from: f.path, entry: c.entry});
        edges.push({from: "f:" + f.path, to: id, kind: "call", label: c.entry});
      }
    }
    for (const item of (f.steps || f.entries || [])) {
      for (const r of item.reads) edges.push({from: "o:" + r.key, to: "f:" + f.path, kind: "read", label: item.name});
      for (const w of item.writes) edges.push({from: "f:" + f.path, to: "o:" + w.key, kind: "write", label: item.name});
    }
  }
  for (const o of objects) add("o:" + o.key, o.kind, o.kind === "file" ? o.name.split("/").pop() : o.name,
    o.kind === "file" ? o.name : o.connection, o);
  // de-duplicate edges between the same pair
  const seen = new Map();
  for (const e of edges) {
    const k = e.from + "|" + e.to + "|" + e.kind;
    if (seen.has(k)) seen.get(k).labels.push(e.label); else seen.set(k, {...e, labels: [e.label]});
  }
  return {nodes, edges: [...seen.values()]};
}

function layoutEstate(G) {
  const depth = new Map();
  const callees = (id) => G.edges.filter(e => e.kind === "call" && e.from === id).map(e => e.to);
  const order = [];
  const visit = (id, d, stack) => {
    const n = G.nodes.get(id);
    if (n.kind === "job" || n.kind === "missing" && n.ref && n.ref.path && n.ref.path.endsWith(".kjb")) {
      depth.set(id, Math.max(depth.get(id) || 0, d));
    }
    if (!order.includes(id)) order.push(id);
    if (stack.includes(id)) return;
    for (const c of callees(id)) visit(c, d + 1, [...stack, id]);
  };
  for (const r of M.roots) visit("f:" + r, 0, []);
  for (const id of G.nodes.keys()) if (id.startsWith("f:") && !order.includes(id)) visit(id, 0, []);
  const maxJob = Math.max(0, ...[...depth.values()]);
  const col = new Map();
  for (const n of G.nodes.values()) {
    if (n.kind === "job" || (n.kind === "missing" && depth.has(n.id))) col.set(n.id, depth.get(n.id) || 0);
    else if (n.kind === "transformation" || n.kind === "missing") col.set(n.id, maxJob + 1);
    else col.set(n.id, maxJob + 2);
  }
  const columns = [];
  for (const id of order) { const c = col.get(id); (columns[c] = columns[c] || []).push(id); }
  // objects: order by the average row of what touches them
  const rowOf = new Map();
  columns.forEach(ids => ids.forEach((id, i) => rowOf.set(id, i)));
  const objIds = [...G.nodes.keys()].filter(id => id.startsWith("o:"));
  const bary = (id) => {
    const near = G.edges.filter(e => e.from === id || e.to === id).map(e => e.from === id ? e.to : e.from)
      .filter(x => rowOf.has(x)).map(x => rowOf.get(x));
    return near.length ? near.reduce((a, b) => a + b, 0) / near.length : 999;
  };
  objIds.sort((a, b) => bary(a) - bary(b) || a.localeCompare(b));
  columns[maxJob + 2] = objIds;
  const heights = columns.map(c => (c || []).length);
  const maxRows = Math.max(...heights);
  const pos = new Map();
  columns.forEach((ids, c) => {
    const offset = ((maxRows - ids.length) * (NH + GAPY)) / 2;
    ids.forEach((id, i) => pos.set(id, {x: 20 + c * COLW, y: 20 + offset + i * (NH + GAPY)}));
  });
  return {pos, width: 40 + columns.length * COLW - (COLW - NW), height: 40 + maxRows * (NH + GAPY)};
}

function markers(svg) {
  const defs = s("defs");
  for (const [id, color] of [["a-gray", "#8a93a6"], ["a-read", "#1c7ed6"], ["a-write", "#e8590c"], ["a-red", "#c92a2a"],
                             ["a-green", "#2b8a3e"], ["a-light", "#c4c8d0"]]) {
    defs.appendChild(s("marker", {id, viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7",
      orient: "auto-start-reverse"}, s("path", {d: "M0,0 L10,5 L0,10 z", fill: color})));
  }
  svg.appendChild(defs);
}

function badge(f, x, y, where) {
  const list = where === undefined ? M.issues.filter(i => i.file === f) : issuesFor(f, where);
  const err = list.filter(i => i.severity === "error").length, warn = list.filter(i => i.severity === "warning").length;
  if (!err && !warn) return null;
  return s("g", {class: "badge"}, s("circle", {cx: x, cy: y, r: 9, fill: err ? "#c92a2a" : "#e67700"}),
    s("text", {x, y: y + 3.5}, String(err || warn)));
}

let state = {};
function drawEstate(selected) {
  const G = estateGraph(), L = layoutEstate(G);
  const svg = s("svg", {width: L.width, height: L.height, role: "img", "aria-label": "Estate graph"});
  markers(svg);
  const gEdges = s("g"), gNodes = s("g");
  const edgeEls = [];
  for (const e of G.edges) {
    const a = L.pos.get(e.from), b = L.pos.get(e.to);
    if (!a || !b) continue;
    let x1, y1, x2, y2;
    if (e.kind === "read") { x1 = a.x; y1 = a.y + NH / 2; x2 = b.x + NW; y2 = b.y + NH * 0.3; }
    else if (e.kind === "write") { x1 = a.x + NW; y1 = a.y + NH * 0.7; x2 = b.x; y2 = b.y + NH / 2; }
    else { x1 = a.x + NW; y1 = a.y + NH / 2; x2 = b.x; y2 = b.y + NH / 2; }
    const dx = Math.max(40, Math.abs(x2 - x1) / 2) * (e.kind === "read" ? -1 : 1);
    const d = e.kind === "read" && x1 > x2
      ? `M${x1},${y1} C${x1 - 60},${y1} ${x2 + 60},${y2} ${x2},${y2}`
      : `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
    const marker = e.kind === "read" ? "a-read" : e.kind === "write" ? "a-write" : "a-gray";
    const p = s("path", {d, class: "edge " + (e.kind === "call" ? "" : e.kind), "marker-end": `url(#${marker})`},
      s("title", {}, `${e.kind === "call" ? "runs" : e.kind === "read" ? "read by" : "writes"}: ${e.labels.join(", ")}`));
    p.dataset.from = e.from; p.dataset.to = e.to;
    edgeEls.push(p);
    gEdges.appendChild(p);
  }
  for (const n of G.nodes.values()) {
    const p = L.pos.get(n.id);
    if (!p) continue;
    const g = s("g", {class: `node ${n.kind}${n.unknown ? " unknown" : ""}`, transform: `translate(${p.x},${p.y})`, tabindex: "0",
      onclick: (ev) => { ev.stopPropagation(); go(n.id.startsWith("o:") ? {o: n.id.slice(2)} : n.id.startsWith("f:") ? {f: n.id.slice(2), view: "estate"} : {m: n.id.slice(2)}); },
      onkeydown: (ev) => { if (ev.key === "Enter") ev.target.dispatchEvent(new Event("click")); }});
    g.dataset.id = n.id;
    g.appendChild(s("rect", {width: NW, height: NH}));
    g.appendChild(s("text", {x: 10, y: 16}, clip(n.label, 30)));
    g.appendChild(s("text", {x: 10, y: 30, class: "sub"}, clip(n.sub || n.kind, 36)));
    g.appendChild(s("title", {}, n.sub ? `${n.label}\n${n.sub}` : n.label));
    if (n.id.startsWith("f:")) { const b = badge(n.id.slice(2), NW - 2, 2); if (b) g.appendChild(b); }
    gNodes.appendChild(g);
  }
  svg.appendChild(gEdges); svg.appendChild(gNodes);
  svg.addEventListener("click", () => go({}));
  if (selected) {
    svg.classList.add("dim");
    const hl = new Set([selected]);
    for (const p of edgeEls) {
      if (p.dataset.from === selected || p.dataset.to === selected) {
        p.classList.add("hl"); hl.add(p.dataset.from); hl.add(p.dataset.to);
      }
    }
    for (const g of gNodes.children) {
      if (hl.has(g.dataset.id)) g.classList.add("hl");
      if (g.dataset.id === selected) g.classList.add("sel");
    }
  }
  return svg;
}

// ---------------------------------------------------------------- file flow view
const FW = 160, FH = 46;
function flowLayout(f) {
  const items = f.kind === "job" ? f.entries : f.steps;
  const pos = new Map();
  if (items.length && items.every(i => i.gui)) {
    const minX = Math.min(...items.map(i => i.gui.x)), minY = Math.min(...items.map(i => i.gui.y));
    const xs = [...new Set(items.map(i => i.gui.x))].sort((a, b) => a - b);
    let gap = Infinity;
    for (let i = 1; i < xs.length; i++) gap = Math.min(gap, xs[i] - xs[i - 1]);
    const sx = gap < FW + 70 ? (FW + 70) / gap : 1;
    const ys = [...new Set(items.map(i => i.gui.y))].sort((a, b) => a - b);
    let gy = Infinity;
    for (let i = 1; i < ys.length; i++) gy = Math.min(gy, ys[i] - ys[i - 1]);
    const sy = gy < FH + 44 ? (FH + 44) / gy : 1;
    for (const i of items) pos.set(i.name, {x: 30 + (i.gui.x - minX) * sx, y: 30 + (i.gui.y - minY) * sy});
  } else {
    const rank = new Map(items.map(i => [i.name, 0]));
    for (let k = 0; k < items.length; k++) for (const hp of f.hops) {
      if (!hp.broken && rank.has(hp.from) && rank.has(hp.to) && rank.get(hp.to) < rank.get(hp.from) + 1 && k < items.length - 1)
        rank.set(hp.to, rank.get(hp.from) + 1);
    }
    const rows = new Map();
    for (const i of items) { const r = rank.get(i.name); const n = rows.get(r) || 0; rows.set(r, n + 1);
      pos.set(i.name, {x: 30 + r * (FW + 60), y: 30 + n * (FH + 40)}); }
  }
  const w = Math.max(...[...pos.values()].map(p => p.x)) + FW + 40, hgt = Math.max(...[...pos.values()].map(p => p.y)) + FH + 40;
  return {pos, width: w, height: hgt};
}

function boxEdge(p, q) {
  // point on the border of box p toward the center of box q
  const cx = p.x + FW / 2, cy = p.y + FH / 2, tx = q.x + FW / 2, ty = q.y + FH / 2;
  const dx = tx - cx, dy = ty - cy;
  if (!dx && !dy) return {x: cx, y: cy};
  const sx = (FW / 2) / Math.abs(dx || 1e-9), sy = (FH / 2) / Math.abs(dy || 1e-9);
  const t = Math.min(sx, sy);
  return {x: cx + dx * t, y: cy + dy * t};
}

function drawFlow(f, selected) {
  if (f.parse_error) return h("p", {class: "empty", style: "padding:16px"}, "This file could not be read: " + f.parse_error);
  const items = f.kind === "job" ? f.entries : f.steps;
  if (!items.length) return h("p", {class: "empty", style: "padding:16px"}, "No steps or entries.");
  const L = flowLayout(f);
  const svg = s("svg", {width: L.width, height: L.height, role: "img", "aria-label": `Flow of ${f.name}`});
  markers(svg);
  const gE = s("g"), gN = s("g");
  for (const hp of f.hops) {
    const a = L.pos.get(hp.from), b = L.pos.get(hp.to);
    if (!a && !b) continue;
    if (!a || !b) {
      // a broken hop: draw a stub from or to the side of the step that exists
      const p = a || b, missing = a ? hp.to : hp.from;
      const y = p.y + FH + 14, x1 = a ? p.x + FW : p.x - 50, x2 = a ? p.x + FW + 50 : p.x;
      gE.appendChild(s("line", {x1, y1: a ? p.y + FH / 2 : y, x2, y2: a ? y : p.y + FH / 2, class: "edge broken",
        "marker-end": "url(#a-red)"}));
      gE.appendChild(s("text", {x: a ? x2 + 4 : x1 - 4, y: y + 12, class: "elabel", "text-anchor": a ? "start" : "end",
        fill: "#c92a2a"}, `hop ${a ? "to" : "from"} missing step "${clip(missing, 24)}"`));
      continue;
    }
    const p1 = boxEdge(a, b), p2 = boxEdge(b, a);
    let cls = "edge", mk = "a-gray", label = "";
    if (f.kind === "job") {
      cls += " " + hp.condition; mk = hp.condition === "failure" ? "a-red" : hp.condition === "success" ? "a-green" : "a-gray";
      label = hp.condition === "failure" ? "fail" : hp.condition === "success" ? "ok" : "";
    } else if (hp.error) { cls += " error"; mk = "a-red"; label = "error rows"; }
    else if (hp.label) { label = hp.label; }
    if (!hp.enabled) { cls += " disabled"; mk = "a-light"; label = "disabled"; }
    const line = s("line", {x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, class: cls, "marker-end": `url(#${mk})`});
    line.dataset.from = hp.from; line.dataset.to = hp.to;
    gE.appendChild(line);
    if (label) {
      const t = s("text", {x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 - 5, class: "elabel", "text-anchor": "middle"}, label);
      t.dataset.from = hp.from; t.dataset.to = hp.to;
      gE.appendChild(t);
    }
  }
  for (const it of items) {
    const p = L.pos.get(it.name);
    const kind = f.kind === "job" ? (it.type === "TRANS" ? "transformation" : it.type === "JOB" ? "job" : "entry")
      : (it.writes.length ? "sink" : it.reads.length ? "src" : "step");
    const g = s("g", {class: `node ${kind}${it.known ? "" : " unknown"}`, transform: `translate(${p.x},${p.y})`, tabindex: "0",
      onclick: (ev) => { ev.stopPropagation(); go({f: f.path, s: it.name}); }});
    g.dataset.id = it.name;
    g.appendChild(s("rect", {width: FW, height: FH}));
    g.appendChild(s("text", {x: 9, y: 19}, clip(it.name, 22)));
    g.appendChild(s("text", {x: 9, y: 35, class: "sub"}, clip(it.label + (it.known ? "" : " (not traced)"), 26)));
    g.appendChild(s("title", {}, `${it.name}\n${it.label}`));
    const b = badge(f.path, FW - 2, 2, it.name);
    if (b) g.appendChild(b);
    gN.appendChild(g);
  }
  svg.appendChild(gE); svg.appendChild(gN);
  svg.addEventListener("click", () => go({f: f.path}));
  if (selected) {
    svg.classList.add("dim");
    const hl = new Set([selected]);
    for (const el of gE.children) if (el.dataset.from === selected || el.dataset.to === selected) {
      el.classList.add("hl"); hl.add(el.dataset.from); hl.add(el.dataset.to);
    }
    for (const g of gN.children) { if (hl.has(g.dataset.id)) g.classList.add("hl"); if (g.dataset.id === selected) g.classList.add("sel"); }
  }
  return svg;
}

// ---------------------------------------------------------------- detail panel
function fileLink(path, label) { return h("button", {class: "link", onclick: () => go({f: path})}, label || path); }
function stepLink(path, name) { return h("button", {class: "link", onclick: () => go({f: path, s: name})}, `${files[path] ? files[path].name : path} / ${name}`); }
function objLink(key) { return h("button", {class: "link", onclick: () => go({o: key})}, key); }
function kv(rows) {
  return h("table", {}, rows.filter(r => r[1] !== undefined && r[1] !== null && r[1] !== "" && !(Array.isArray(r[1]) && !r[1].length))
    .map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v instanceof Node ? v : Array.isArray(v) ? v.join(", ") : String(v)))));
}
function issueList(list) {
  if (!list.length) return null;
  return [h("h4", {}, "Issues"), ...list.map(i => h("div", {class: "iss " + i.severity}, h("b", {}, i.code), " ", i.message))];
}
function value(v) {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) {
    if (!v.length) return null;
    if (v.every(x => typeof x !== "object")) return v.join(", ");
    return h("pre", {}, v.map(x => typeof x === "object" ? Object.entries(x).filter(([, y]) => y !== "" && y !== null).map(([k, y]) => `${k}: ${typeof y === "object" ? JSON.stringify(y) : y}`).join("  ") : String(x)).join("\n"));
  }
  if (typeof v === "object") return h("pre", {}, JSON.stringify(v, null, 1));
  return String(v);
}
function details(obj, skip) {
  const rows = [];
  for (const [k, v] of Object.entries(obj || {})) {
    if (skip && skip.includes(k)) continue;
    const val = value(v);
    if (val !== null) rows.push([k.replace(/_/g, " "), val]);
  }
  return rows.length ? kv(rows) : null;
}
function tags(list) { return list && list.length ? h("div", {}, list.map(x => h("span", {class: "tag"}, x))) : h("span", {class: "empty"}, "none"); }

function showFile(f) {
  const d = $("detail");
  d.textContent = "";
  d.append(h("h2", {}, f.name), h("div", {class: "kind"}, `${f.kind} \u00b7 ${f.path}`));
  if (f.description) d.append(h("p", {}, f.description));
  d.append(h("button", {class: "open", onclick: () => go({f: f.path})}, f.kind === "job" ? "Open the job flow" : "Open the step flow"));
  if (f.parameters.length) d.append(h("h4", {}, "Parameters"), kv(f.parameters.map(p => [p.name, p.default ? `default ${p.default}` : "no default"])));
  if (f.called_by.length) d.append(h("h4", {}, "Run by"), h("div", {}, f.called_by.map(c => h("div", {}, stepLink(c.file, c.entry)))));
  if (f.calls.length) d.append(h("h4", {}, "Runs"), h("div", {}, f.calls.map(c => h("div", {},
    c.status === "found" ? fileLink(c.path) : h("span", {style: "color:var(--err)"}, `${c.path || c.filename} (${c.status})`),
    h("span", {class: "empty"}, ` from ${c.entry}`)))));
  const reads = new Set(), writes = new Set();
  for (const it of (f.steps || f.entries)) { it.reads.forEach(r => reads.add(r.key)); it.writes.forEach(w => writes.add(w.key)); }
  if (reads.size) d.append(h("h4", {}, "Reads"), h("div", {}, [...reads].sort().map(k => h("div", {}, objLink(k)))));
  if (writes.size) d.append(h("h4", {}, "Writes"), h("div", {}, [...writes].sort().map(k => h("div", {}, objLink(k)))));
  if (f.connections.length) d.append(h("h4", {}, "Connections"), h("table", {},
    h("tr", {}, h("th", {}, "name"), h("th", {}, "type"), h("th", {}, "host / database"), h("th", {}, "password")),
    f.connections.map(c => h("tr", {}, h("td", {}, c.name), h("td", {}, c.type), h("td", {}, `${c.host} / ${c.database}`),
      h("td", {}, c.password.kind.replace("_", " "))))));
  const iss = issueList(issuesFor(f.path));
  if (iss) d.append(...iss);
}

function showItem(f, name) {
  const it = (f.steps || f.entries).find(x => x.name === name);
  if (!it) return showFile(f);
  const d = $("detail");
  d.textContent = "";
  d.append(h("h2", {}, it.name), h("div", {class: "kind"}, `${it.label}${it.known ? "" : " (not traced yet)"} \u00b7 in `, fileLink(f.path, f.name)));
  if (it.description) d.append(h("p", {}, it.description));
  if (f.kind === "job" && it.call) d.append(h("button", {class: "open", onclick: () => go({f: it.call})}, "Open " + it.call.split("/").pop()));
  if (f.kind === "job") {
    const call = f.calls.find(c => c.entry === it.name);
    if (call) {
      d.append(h("h4", {}, "Runs"), kv([["file", call.path || call.filename], ["status", call.status],
        ["pass all parameters", call.pass_all ? "yes" : "no"]]));
      if (call.parameters.length) d.append(kv(call.parameters.map(p => [p.name, p.value || (p.from_field ? "field " + p.from_field : "")])));
    }
    const next = f.hops.filter(x => x.from === it.name);
    if (next.length) d.append(h("h4", {}, "Next"), kv(next.map(x => [x.condition === "unconditional" ? "always" : "on " + x.condition, x.to + (x.broken ? " (missing)" : "")])));
  }
  if (it.connection) d.append(kv([["connection", it.connection]]));
  if (it.sql) d.append(h("h4", {}, "SQL"), h("pre", {}, it.sql));
  if (it.reads.length) d.append(h("h4", {}, "Reads"), h("div", {}, it.reads.map(r => h("div", {}, objLink(r.key)))));
  if (it.writes.length) d.append(h("h4", {}, "Writes"), h("div", {}, it.writes.map(r => h("div", {}, objLink(r.key)))));
  if (f.kind === "transformation") {
    d.append(h("h4", {}, "Fields in"), tags(it.fields_in));
    if (it.fields_lookup) d.append(h("h4", {}, "Lookup fields"), tags(it.fields_lookup));
    d.append(h("h4", {}, "Fields out" + (it.fields_complete ? "" : " (incomplete)")), tags(it.fields_out));
    if (it.error_handling) d.append(h("h4", {}, "Error rows go to"), h("div", {}, stepLink(f.path, it.error_handling.target)));
  }
  if (it.variables_read.length) d.append(h("h4", {}, "Variables read"), tags(it.variables_read));
  if (it.variables_set.length) d.append(h("h4", {}, "Variables set"), tags(it.variables_set.map(v => `${v.name} (${v.scope})`)));
  if (it.secrets.length) d.append(h("h4", {}, "Credentials"), kv(it.secrets.map(x => [x.field, x.kind.replace("_", " ")])));
  const det = details(it.details, ["scripts"]);
  if (det) d.append(h("h4", {}, "Settings"), det);
  for (const sc of (it.details.scripts || [])) d.append(h("h4", {}, "Script: " + sc.name), h("pre", {}, sc.script));
  if (it.handler_error) d.append(h("div", {class: "iss info"}, "The handler could not read this step: " + it.handler_error));
  const iss = issueList(issuesFor(f.path, it.name));
  if (iss) d.append(...iss);
}

function showObject(o) {
  const d = $("detail");
  d.textContent = "";
  d.append(h("h2", {}, o.name), h("div", {class: "kind"}, o.kind === "file" ? "file" : `table \u00b7 connection ${o.connection}`));
  if (o.database) d.append(kv([["type", o.database.type], ["host", o.database.host], ["database", o.database.database]]));
  const list = (title, refs) => {
    d.append(h("h4", {}, `${title} (${refs.length})`));
    if (!refs.length) d.append(h("div", {class: "empty"}, "nothing in this estate"));
    for (const r of refs) d.append(h("div", {}, stepLink(r.file, r.step || r.entry), h("span", {class: "empty"}, ` ${r.type}`)));
  };
  list("Written by", o.written_by);
  list("Read by", o.read_by);
}

function showMissing(id) {
  const d = $("detail");
  d.textContent = "";
  const f = Object.values(files).flatMap(f => f.calls.map(c => ({f, c}))).find(x => (x.c.path || x.c.filename) === id);
  d.append(h("h2", {}, id.split("/").pop()), h("div", {class: "kind"}, f ? f.c.status : "missing"));
  if (f) d.append(kv([["path", f.c.path || f.c.filename], ["run by", f.f.path], ["entry", f.c.entry]]));
}

function showOverview() {
  const d = $("detail");
  d.textContent = "";
  d.append(h("h2", {}, "Estate"), h("div", {class: "kind"}, `${M.tool.name} ${M.tool.version} \u00b7 schema ${M.schema_version}`));
  d.append(h("p", {}, "Jobs on the left run the transformations in the middle, which read and write the tables and files on the right. Click anything for details; click a table to see every step that reads or writes it."));
  d.append(h("h4", {}, "Starts here"), h("div", {}, M.roots.map(r => h("div", {}, fileLink(r)))));
  const counts = {};
  for (const i of M.issues) counts[i.code] = (counts[i.code] || 0) + 1;
  if (M.issues.length) d.append(h("h4", {}, "Issues by code"), kv(Object.entries(counts).map(([k, v]) => [k, v])));
  if (M.unknown_types.length) d.append(h("h4", {}, "Not traced yet"), kv(M.unknown_types.map(u => [u.type, `${u.count} ${u.kind}${u.count > 1 ? "s" : ""}`])));
}

// ---------------------------------------------------------------- routing
function go(target) {
  const parts = [];
  if (target.f) parts.push("f=" + encodeURIComponent(target.f));
  if (target.s) parts.push("s=" + encodeURIComponent(target.s));
  if (target.o) parts.push("o=" + encodeURIComponent(target.o));
  if (target.m) parts.push("m=" + encodeURIComponent(target.m));
  if (target.view) parts.push("view=" + target.view);
  const hash = parts.join("&");
  if (location.hash.slice(1) === hash) render(); else location.hash = hash;
}
function parseHash() {
  const out = {};
  for (const part of location.hash.slice(1).split("&")) {
    const i = part.indexOf("=");
    if (i > 0) out[part.slice(0, i)] = decodeURIComponent(part.slice(i + 1));
  }
  return out;
}
let lastView = null;
function newView(key) {
  // a different graph starts at its top left, not at the old graph's scroll position
  if (key === lastView) return;
  lastView = key;
  $("canvas").scrollTop = 0;
  $("canvas").scrollLeft = 0;
}
function reveal(id) {
  // scroll the canvas so the selected box is in view, centred when it was off screen
  const canvas = $("canvas");
  const node = id ? [...$("graph").querySelectorAll("g.node")].find(g => g.dataset.id === id) : null;
  if (!node) return;
  const m = /translate\(([-\d.]+),([-\d.]+)\)/.exec(node.getAttribute("transform") || "");
  if (!m) return;
  const rect = node.querySelector("rect");
  const x = +m[1], y = +m[2], w = +(rect && rect.getAttribute("width")) || 0, hgt = +(rect && rect.getAttribute("height")) || 0;
  const bar = $("toolbar").offsetHeight || 0, vw = canvas.clientWidth, vh = canvas.clientHeight - bar;
  if (!vw || !vh) return;
  if (x < canvas.scrollLeft || x + w > canvas.scrollLeft + vw) canvas.scrollLeft = Math.max(0, x - (vw - w) / 2);
  if (y < canvas.scrollTop || y + hgt > canvas.scrollTop + vh) canvas.scrollTop = Math.max(0, y - (vh - hgt) / 2);
}
function render() {
  const t = parseHash();
  const graph = $("graph"), bar = $("toolbar");
  graph.textContent = ""; bar.textContent = "";
  const legendEstate = h("div", {class: "legend"}, h("span", {}, h("i", {style: "border-color:#8a93a6"}), "runs"),
    h("span", {}, h("i", {style: "border-color:var(--read);border-top-style:dashed"}), "read by"),
    h("span", {}, h("i", {style: "border-color:var(--write)"}), "writes"));
  const f = t.f && files[t.f];
  if (f && t.view !== "estate") {
    bar.append(h("button", {onclick: () => go({f: f.path, view: "estate"})}, "\u2190 Estate graph"), h("span", {class: "crumb"}, f.name),
      f.kind === "job" ? h("div", {class: "legend"}, h("span", {}, h("i", {style: "border-color:var(--ok)"}), "on success"),
        h("span", {}, h("i", {style: "border-color:var(--err);border-top-style:dashed"}), "on failure"),
        h("span", {}, h("i", {style: "border-color:#8a93a6"}), "always"))
        : h("div", {class: "legend"}, h("span", {}, h("i", {style: "border-color:#8a93a6"}), "rows"),
          h("span", {}, h("i", {style: "border-color:var(--err);border-top-style:dashed"}), "error rows")));
    graph.appendChild(drawFlow(f, t.s));
    if (t.s) showItem(f, t.s); else showFile(f);
    newView("f:" + f.path);
    reveal(t.s);
  } else {
    bar.append(h("span", {class: "crumb"}, "Estate graph"), legendEstate);
    const sel = t.o ? "o:" + t.o : t.f ? "f:" + t.f : t.m ? "m:" + t.m : null;
    graph.appendChild(drawEstate(sel));
    if (t.o && M.objects[t.o]) showObject(M.objects[t.o]);
    else if (f) showFile(f);
    else if (t.m) showMissing(t.m);
    else showOverview();
    newView("estate");
    reveal(sel);
  }
  document.querySelectorAll("aside li").forEach(li => li.classList.toggle("sel", li.title === (t.o || t.f)));
}
window.addEventListener("hashchange", render);
renderLists("");
render();
</script>
</body>
</html>
"""


def render(model: dict, title: str | None = None, links: list[tuple[str, str]] | None = None) -> str:
    config = {"title": title or "PDI estate map", "links": [{"label": l, "url": u} for l, u in (links or [])]}
    data = json.dumps(model, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    conf = json.dumps(config, ensure_ascii=True).replace("<", "\\u003c")
    head, _, rest = PAGE.partition("__TITLE__")
    middle, _, rest = rest.partition("__MODEL__")
    between, _, tail = rest.partition("__CONFIG__")
    return head + html.escape(config["title"]) + middle + data + between + conf + tail
