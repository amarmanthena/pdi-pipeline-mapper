"""The migration plan as Markdown, a CSV backlog and a self-contained HTML page. Each reads only the plan."""

from __future__ import annotations

import csv
import html
import io
import json

from adf_common import RATING_LABELS, RATINGS


def _h(n: float) -> str:
    return f"{n:g}"


def _md(text) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def render_csv(plan: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "file", "item", "kind", "pdi_type", "adf", "rating", "size", "hours", "why", "todo"])
    for i in plan["items"]:
        w.writerow([i["id"], i["file"] or "setup", i["name"], i["kind"], i["pdi_type"], i["adf"], i["rating"], i["size"],
                    _h(i["hours"]), "; ".join(i["reasons"]), "; ".join(i["todo"])])
    return buf.getvalue()


def render_md(plan: dict, title: str | None = None) -> str:
    s = plan["summary"]
    items = {i["id"]: i for i in plan["items"]}
    out = [f"# {title or 'PDI to ADF migration plan'}", ""]
    src = plan["source"]
    out += [f"{src['jobs']} jobs and {src['transformations']} transformations from `{src['base']}`, converted to "
            f"{s['adf_files'].get('pipeline', 0)} pipelines and {s['adf_files'].get('dataflow', 0)} mapping data flows "
            f"for factory `{plan['options']['factory']}` by {plan['tool']['name']} {plan['tool']['version']}. "
            f"Every step and entry is rated by how much work it needs before it can run in ADF.", ""]
    out += ["| Rating | Steps and entries | All backlog items | Hours |", "|---|---:|---:|---:|"]
    for k in RATINGS:
        out.append(f"| {RATING_LABELS[k]} | {s['steps_and_entries_by_rating'][k]} | {s['by_rating'][k]} | "
                   f"{_h(s['hours_by_rating'][k])} |")
    out.append(f"| **total** | **{s['steps_and_entries']}** | **{s['items']}** | **{_h(s['hours'])}** |")
    out += ["", "Hours are planning estimates: " + ", ".join(f"{k} {_h(v)} h" for k, v in plan["hours_per_size"].items())
            + ". The backlog also has a parity test per pipeline and data flow, and the setup the factory needs.", ""]
    if plan["checks"]:
        out += ["## Checks that failed", ""] + [f"- {c['message']}" for c in plan["checks"]] + [""]
    out += ["## By file", "", "| PDI file | Becomes | Rating | Hours |", "|---|---|---|---:|"]
    for f in plan["files"]:
        target = f"{f['adf_kind']} `{f['adf_name']}`" if f["adf_kind"] else "nothing"
        out.append(f"| `{f['path']}` | {target} | {RATING_LABELS[f['rating']]} | {_h(f['hours'])} |")
    out.append("")
    for f in plan["files"]:
        out += [f"### {f['path']}", ""]
        if f["adf_kind"]:
            out += [f"Becomes {f['adf_kind']} `{f['adf_name']}`.", ""]
        out += ["| # | Item | PDI type | In ADF | Rating | Hours | What to do |", "|---|---|---|---|---|---:|---|"]
        for iid in f["items"]:
            i = items[iid]
            todo = "; ".join(i["todo"]) or "check the converted settings"
            out.append(f"| {i['id']} | {_md(i['name'])} | {_md(i['pdi_type'])} | {_md(i['adf'])} | "
                       f"{RATING_LABELS[i['rating']]} | {_h(i['hours'])} | {_md(todo)} |")
        out.append("")
        notes = [items[iid] for iid in f["items"] if items[iid]["rating"] != "as_is"]
        if notes:
            out += ["Why:", ""]
            for i in notes:
                out.append(f"- **{_md(i['name'])}:** {_md('; '.join(i['reasons']))}.")
            out.append("")
    out += ["## Setup", "", "| # | Item | In ADF | Hours | Why | What to do |", "|---|---|---|---:|---|---|"]
    for iid in plan["setup"]:
        i = items[iid]
        out.append(f"| {i['id']} | {_md(i['name'])} | {_md(i['adf'])} | {_h(i['hours'])} | {_md('; '.join(i['reasons']))} | "
                   f"{_md('; '.join(i['todo']))} |")
    out += ["", "## Variables", "", "| PDI variable | PDI source | In ADF |", "|---|---|---|"]
    for v in plan["variables"]:
        flag = " (never set in PDI)" if v["never_set"] else ""
        out.append(f"| `{v['name']}` | {v['source']}{flag} | {_md('; '.join(v['adf']))} |")
    out += ["", "## Files written", ""]
    groups: dict = {}
    for p in plan["written"]:
        groups.setdefault(p.split("/")[0], []).append(p)
    for g, paths in groups.items():
        out.append(f"- **{g}:** " + ", ".join(f"`{p.split('/', 1)[1]}`" for p in paths))
    out.append("")
    return "\n".join(out)


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { --bg:#f7f7f5; --panel:#fff; --ink:#1d2330; --muted:#5d6577; --line:#d8dbe2; --ok:#2b8a3e; --rev:#e67700; --rw:#c92a2a;
  --okbg:#ebfbee; --revbg:#fff4e6; --rwbg:#fff0f0; --link:#1c5fc4; }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; color:var(--ink); background:var(--bg); }
header { padding:12px 18px; background:var(--panel); border-bottom:1px solid var(--line); display:flex; flex-wrap:wrap; gap:8px 18px; align-items:center; }
header h1 { font-size:18px; margin:0; }
header nav { margin-left:auto; display:flex; gap:12px; flex-wrap:wrap; }
header nav a { color:var(--link); text-decoration:none; } header nav a:hover { text-decoration:underline; }
.tiles { display:flex; gap:10px; flex-wrap:wrap; padding:12px 18px 0; }
.tile { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:8px 12px; min-width:130px; }
.tile b { display:block; font-size:20px; } .tile span { color:var(--muted); font-size:12px; }
.tile.as_is b { color:var(--ok); } .tile.review b { color:var(--rev); } .tile.rewrite b { color:var(--rw); }
.bar { display:flex; height:10px; border-radius:5px; overflow:hidden; margin:10px 18px 0; background:#eef0f4; }
.bar i { display:block; } .bar .as_is { background:var(--ok); } .bar .review { background:var(--rev); } .bar .rewrite { background:var(--rw); }
.barlabel { margin:4px 18px 0; font-size:12px; color:var(--muted); }
main { display:grid; grid-template-columns:270px 1fr 380px; gap:0; margin-top:12px; border-top:1px solid var(--line); height:calc(100vh - 190px); min-height:480px; }
aside, #list, #detail { overflow:auto; background:var(--panel); }
aside { border-right:1px solid var(--line); padding:10px; }
#detail { border-left:1px solid var(--line); padding:12px 14px; }
#list { padding:0 0 20px; background:var(--bg); }
aside input { width:100%; padding:6px 8px; border:1px solid var(--line); border-radius:6px; margin-bottom:8px; }
.filters { display:flex; gap:4px; flex-wrap:wrap; margin-bottom:8px; }
.filters button, #detail button.open { border:1px solid var(--line); background:var(--panel); border-radius:12px; padding:2px 9px; cursor:pointer; font-size:12px; }
.filters button.on { background:#1d2330; color:#fff; border-color:#1d2330; }
aside h3 { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:12px 0 4px; }
aside ul { list-style:none; margin:0; padding:0; }
aside li { padding:4px 6px; border-radius:5px; cursor:pointer; display:flex; gap:6px; align-items:center; }
aside li:hover, aside li.sel { background:#eef3ff; }
aside li .nm { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
aside li .hrs { font-size:11px; color:var(--muted); }
.dot { width:9px; height:9px; border-radius:50%; flex:none; } .dot.as_is { background:var(--ok); } .dot.review { background:var(--rev); } .dot.rewrite { background:var(--rw); }
table.items { border-collapse:collapse; width:100%; background:var(--panel); font-size:13px; }
table.items th { position:sticky; top:0; background:#f1f3f5; text-align:left; padding:6px 8px; font-size:12px; color:var(--muted); border-bottom:1px solid var(--line); z-index:1; }
table.items td { padding:6px 8px; border-bottom:1px solid #eceef2; vertical-align:top; }
table.items tr.file td { background:#f8f9fb; font-weight:600; }
table.items tr.item { cursor:pointer; } table.items tr.item:hover td { background:#f4f7ff; } table.items tr.sel td { background:#e7efff; }
.pill { display:inline-block; padding:0 7px; border-radius:9px; font-size:11.5px; white-space:nowrap; }
.pill.as_is { background:var(--okbg); color:var(--ok); } .pill.review { background:var(--revbg); color:#a35200; } .pill.rewrite { background:var(--rwbg); color:var(--rw); }
td.num, th.num { text-align:right; }
.muted { color:var(--muted); }
#detail h2 { font-size:16px; margin:0 0 2px; word-break:break-word; } #detail .kind { color:var(--muted); font-size:12px; margin-bottom:10px; }
#detail h4 { margin:14px 0 4px; font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
#detail ul { margin:0; padding-left:18px; } #detail li { margin:2px 0; }
#detail pre { background:#f4f5f8; padding:8px; border-radius:6px; overflow:auto; font-size:11.5px; white-space:pre; max-height:420px; }
#detail a { color:var(--link); }
#detail table { border-collapse:collapse; width:100%; font-size:12.5px; }
#detail td, #detail th { border-bottom:1px solid #eceef2; padding:3px 4px; text-align:left; vertical-align:top; word-break:break-word; }
@media (max-width: 1080px) { main { grid-template-columns:1fr; height:auto; } aside { max-height:260px; } #list { max-height:70vh; } }
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <nav id="links"></nav>
</header>
<div class="tiles" id="tiles"></div>
<div class="bar" id="bar"></div>
<div class="barlabel" id="barlabel"></div>
<main>
  <aside>
    <input id="search" type="search" placeholder="Filter steps, types, ADF objects" aria-label="Filter">
    <div class="filters" id="filters"></div>
    <div id="nav"></div>
  </aside>
  <div id="list"></div>
  <section id="detail"></section>
</main>
<script id="plan" type="application/json">__PLAN__</script>
<script id="adf" type="application/json">__FILES__</script>
<script id="config" type="application/json">__CONFIG__</script>
<script>
"use strict";
const P = JSON.parse(document.getElementById("plan").textContent);
const F = JSON.parse(document.getElementById("adf").textContent);
const CFG = JSON.parse(document.getElementById("config").textContent);
const $ = (id) => document.getElementById(id);
const LABEL = {as_is: "converts as is", review: "needs review", rewrite: "rewrite by hand"};
const ITEMS = Object.fromEntries(P.items.map(i => [i.id, i]));
const state = {rating: "", q: "", file: "", item: "", adf: ""};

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
const hrs = (n) => `${Math.round(n * 10) / 10} h`;
const pill = (r) => h("span", {class: "pill " + r}, LABEL[r]);

function header() {
  document.title = CFG.title; $("title").textContent = CFG.title;
  for (const l of CFG.links) $("links").append(h("a", {href: l.url}, l.label));
  const S = P.summary;
  $("tiles").append(
    h("div", {class: "tile"}, h("b", {}, S.steps_and_entries), h("span", {}, `steps and entries from ${P.source.jobs} jobs and ${P.source.transformations} transformations`)),
    ...["as_is", "review", "rewrite"].map(r => h("div", {class: "tile " + r}, h("b", {}, S.steps_and_entries_by_rating[r]), h("span", {}, LABEL[r]))),
    h("div", {class: "tile"}, h("b", {}, hrs(S.hours)), h("span", {}, `${S.items} backlog items, tests and setup included`)),
    h("div", {class: "tile"}, h("b", {}, Object.values(S.adf_files).reduce((a, b) => a + b, 0)), h("span", {}, `ADF files: ${S.adf_files.pipeline || 0} pipelines, ${S.adf_files.dataflow || 0} data flows`)));
  for (const r of ["as_is", "review", "rewrite"]) {
    const w = S.hours ? 100 * S.hours_by_rating[r] / S.hours : 0;
    $("bar").append(h("i", {class: r, style: `width:${w}%`, title: `${LABEL[r]}: ${hrs(S.hours_by_rating[r])}`}));
  }
  $("barlabel").textContent = "Hours by rating: " + ["as_is", "review", "rewrite"].map(r => `${LABEL[r]} ${hrs(S.hours_by_rating[r])}`).join(", ")
    + ". Sizes: " + Object.entries(P.hours_per_size).map(([k, v]) => `${k} ${v} h`).join(", ") + ".";
  for (const [r, label] of [["", "All"], ["review", "Needs review"], ["rewrite", "Rewrite"], ["as_is", "As is"]]) {
    $("filters").append(h("button", {"data-r": r, onclick: () => { state.rating = r; draw(); }}, label));
  }
  $("search").addEventListener("input", (e) => { state.q = e.target.value.toLowerCase(); draw(); });
}

function matches(i) {
  if (state.rating && i.rating !== state.rating) return false;
  if (!state.q) return true;
  return [i.name, i.pdi_type, i.pdi_label, i.adf, i.file || "setup", ...i.reasons, ...i.todo].join(" ").toLowerCase().includes(state.q);
}

function groups() {
  const g = P.files.map(f => ({key: f.path, title: f.path, sub: f.adf_kind ? `${f.adf_kind} ${f.adf_name}` : "not converted",
    rating: f.rating, hours: f.hours, items: f.items.map(id => ITEMS[id])}));
  g.push({key: "setup", title: "Setup", sub: "linked services, Key Vault, lake, runtime",
    rating: P.setup.map(id => ITEMS[id].rating).sort((a, b) => ["as_is", "review", "rewrite"].indexOf(b) - ["as_is", "review", "rewrite"].indexOf(a))[0] || "as_is",
    hours: P.setup.reduce((a, id) => a + ITEMS[id].hours, 0), items: P.setup.map(id => ITEMS[id])});
  return g;
}

function nav() {
  const n = $("nav"); n.textContent = "";
  n.append(h("h3", {}, "PDI files"));
  const ul = h("ul");
  ul.append(h("li", {class: state.file ? "" : "sel", onclick: () => { state.file = ""; state.adf = ""; draw(); }}, h("span", {class: "nm"}, "Everything")));
  for (const g of groups()) {
    ul.append(h("li", {class: state.file === g.key ? "sel" : "", title: g.title, onclick: () => { state.file = g.key; state.adf = ""; draw(); }},
      h("span", {class: "dot " + g.rating}), h("span", {class: "nm"}, g.title.split("/").pop()), h("span", {class: "hrs"}, hrs(g.hours))));
  }
  n.append(ul, h("h3", {}, "ADF files written"));
  const ul2 = h("ul");
  for (const p of Object.keys(F)) ul2.append(h("li", {class: state.adf === p ? "sel" : "", title: p, onclick: () => { state.adf = p; state.item = ""; draw(); }},
    h("span", {class: "nm"}, p)));
  n.append(ul2, h("h3", {}, "Variables"));
  n.append(h("ul", {}, h("li", {class: state.adf === "#vars" ? "sel" : "", onclick: () => { state.adf = "#vars"; state.item = ""; draw(); }},
    h("span", {class: "nm"}, `Where ${P.variables.length} PDI variables went`))));
}

function list() {
  const L = $("list"); L.textContent = "";
  const t = h("table", {class: "items"}, h("tr", {}, h("th", {}, "#"), h("th", {}, "PDI step or entry"), h("th", {}, "In ADF"),
    h("th", {}, "Rating"), h("th", {class: "num"}, "Hours")));
  let shown = 0;
  for (const g of groups()) {
    if (state.file && state.file !== g.key) continue;
    const rows = g.items.filter(matches);
    if (!rows.length) continue;
    t.append(h("tr", {class: "file"}, h("td", {colspan: "3"}, g.title, h("span", {class: "muted"}, "  \u2192 " + g.sub)), h("td", {}, pill(g.rating)),
      h("td", {class: "num"}, hrs(rows.reduce((a, i) => a + i.hours, 0)))));
    for (const i of rows) {
      shown++;
      t.append(h("tr", {class: "item" + (state.item === i.id ? " sel" : ""), onclick: () => { state.item = i.id; state.adf = ""; draw(); }},
        h("td", {class: "muted"}, i.id), h("td", {}, i.name, h("div", {class: "muted"}, i.pdi_label)), h("td", {}, i.adf),
        h("td", {}, pill(i.rating)), h("td", {class: "num"}, hrs(i.hours))));
    }
  }
  L.append(shown ? t : h("p", {class: "muted", style: "padding:16px"}, "Nothing matches the filter."));
}

function adfFileFor(i) {
  if (!i.file) return null;
  const f = P.files.find(x => x.path === i.file);
  return f && f.adf_kind ? `${f.adf_kind}/${f.adf_name}.json` : null;
}

function jsonBlock(p) {
  const obj = F[p];
  const tp = obj && obj.properties && obj.properties.typeProperties;
  const out = [];
  if (p.startsWith("dataflow/") && tp && tp.scriptLines) out.push(h("h4", {}, "Data flow script"), h("pre", {}, tp.scriptLines.join("\n")));
  out.push(h("h4", {}, p), h("pre", {}, JSON.stringify(obj, null, 2)));
  return out;
}

function detail() {
  const d = $("detail"); d.textContent = "";
  if (state.adf === "#vars") {
    d.append(h("h2", {}, "PDI variables in ADF"), h("div", {class: "kind"}, "where each variable lives after the move"),
      h("table", {}, h("tr", {}, h("th", {}, "variable"), h("th", {}, "in ADF")),
        P.variables.map(v => h("tr", {}, h("td", {}, v.name, v.never_set ? h("div", {style: "color:var(--rw);font-size:11px"}, "never set in PDI") : null),
          h("td", {}, v.adf.join("; "))))));
    return;
  }
  if (state.adf) { d.append(h("h2", {}, state.adf.split("/").pop()), h("div", {class: "kind"}, state.adf.split("/")[0]), ...jsonBlock(state.adf)); return; }
  const i = ITEMS[state.item];
  if (!i) {
    d.append(h("h2", {}, "Migration plan"), h("div", {class: "kind"}, `${P.tool.name} ${P.tool.version} \u00b7 factory ${P.options.factory}`),
      h("p", {}, "Every PDI step and job entry is sorted by how much work it needs in Azure Data Factory: converts as is, needs review, or rewrite by hand. Click a row for the reasons, what to do, and the ADF JSON it became."),
      h("p", {}, "The ADF files are ADF git JSON: drop them into a factory's git folder, or point adf-pipeline-mapper at them."));
    if (P.checks.length) d.append(h("h4", {}, "Checks that failed"), h("ul", {}, P.checks.map(c => h("li", {}, c.message))));
    return;
  }
  d.append(h("h2", {}, i.name), h("div", {class: "kind"}, `${i.pdi_label} \u00b7 ${i.file || "setup"}`), pill(i.rating),
    h("span", {class: "muted"}, `  size ${i.size}, ${hrs(i.hours)}`));
  d.append(h("h4", {}, "In ADF"), h("div", {}, i.adf));
  if (i.reasons.length) d.append(h("h4", {}, "Why"), h("ul", {}, i.reasons.map(r => h("li", {}, r))));
  if (i.todo.length) d.append(h("h4", {}, "What to do"), h("ul", {}, i.todo.map(r => h("li", {}, r))));
  if (CFG.map_url && i.file && (i.kind === "step" || i.kind === "entry"))
    d.append(h("p", {}, h("a", {href: `${CFG.map_url}#f=${encodeURIComponent(i.file)}&s=${encodeURIComponent(i.name)}`}, "Open it in the PDI estate map")));
  const p = adfFileFor(i);
  if (p && F[p]) d.append(...jsonBlock(p));
}

function draw() {
  document.querySelectorAll("#filters button").forEach(b => b.classList.toggle("on", b.dataset.r === state.rating));
  nav(); list(); detail();
}
header();
draw();
</script>
</body>
</html>
"""


def _embed(obj) -> str:
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")


def render_html(plan: dict, files: dict, title: str | None = None, links: list | None = None,
                map_url: str | None = None) -> str:
    config = {"title": title or "PDI to ADF migration plan", "links": [{"label": l, "url": u} for l, u in (links or [])],
              "map_url": map_url}
    head, _, rest = PAGE.partition("__TITLE__")
    a, _, rest = rest.partition("__PLAN__")
    b, _, rest = rest.partition("__FILES__")
    c, _, tail = rest.partition("__CONFIG__")
    return head + html.escape(config["title"]) + a + _embed(plan) + b + _embed(files) + c + _embed(config) + tail
