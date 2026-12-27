"""Markdown report with Mermaid diagrams, written from the model alone."""

from __future__ import annotations


def _cell(value) -> str:
    if value is None or value == "":
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ")


def _code(value) -> str:
    if not value:
        return ""
    return "`" + str(value).replace("`", "'").replace("|", "\\|") + "`"


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(_cell(c) for c in r) + " |")
    return out


def _mermaid_label(text: str) -> str:
    return text.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _who(ref: dict) -> str:
    return f"{ref['file']} / {ref.get('step') or ref.get('entry')}"


JOB_EDGE = {"success": "-->|ok|", "failure": "-.->|fail|", "unconditional": "-->"}


def _job_mermaid(f: dict) -> list[str]:
    ids = {e["name"]: f"e{i}" for i, e in enumerate(f["entries"])}
    lines = ["```mermaid", "flowchart LR"]
    for e in f["entries"]:
        label = _mermaid_label(e["name"]) + "<br/>" + _mermaid_label(e["label"])
        shape = f'(("{label}"))' if e["start"] else f'["{label}"]'
        lines.append(f"    {ids[e['name']]}{shape}")
    for h in f["hops"]:
        if h["broken"]:
            continue
        arrow = JOB_EDGE[h["condition"]] if h["enabled"] else "-.-x"
        lines.append(f"    {ids[h['from']]} {arrow} {ids[h['to']]}")
    lines.append("```")
    return lines


def _trans_mermaid(f: dict) -> list[str]:
    ids = {s["name"]: f"s{i}" for i, s in enumerate(f["steps"])}
    lines = ["```mermaid", "flowchart LR"]
    for s in f["steps"]:
        label = _mermaid_label(s["name"]) + "<br/>" + _mermaid_label(s["label"])
        lines.append(f'    {ids[s["name"]]}["{label}"]')
    for h in f["hops"]:
        if h["broken"]:
            continue
        if h["error"]:
            arrow = "-.->|error|"
        elif h["label"]:
            arrow = f"-->|{h['label']}|"
        else:
            arrow = "-->" if h["enabled"] else "-.-x"
        lines.append(f"    {ids[h['from']]} {arrow} {ids[h['to']]}")
    lines.append("```")
    return lines


def _call_tree(model: dict, path: str, depth: int, seen: set) -> list[str]:
    f = model["files"].get(path)
    pad = "  " * depth
    if not f:
        return [f"{pad}- {path} (not found)"]
    line = f"{pad}- **{f['name']}** ({f['kind']}, `{path}`)"
    if path in seen:
        return [line + " (loop)"]
    out = [line]
    for c in f["calls"]:
        target = c.get("path")
        if c.get("status") == "found":
            out += _call_tree(model, target, depth + 1, seen | {path})
        else:
            out.append(f"{'  ' * (depth + 1)}- {c['entry']}: {c.get('status')} {_code(c.get('path') or c['filename'])}")
    return out


def render(model: dict, title: str | None = None) -> str:
    s = model["summary"]
    out = [f"# {title or 'PDI estate map'}", ""]
    out.append(f"Mapped by {model['tool']['name']} {model['tool']['version']} (schema {model['schema_version']}).")
    out.append("")
    out += _table(["Jobs", "Transformations", "Job entries", "Steps", "Hops", "Tables", "Files", "Variables",
                   "Errors", "Warnings"],
                  [[s["jobs"], s["transformations"], s["entries"], s["steps"], s["hops"], s["tables"],
                    s["files_read_or_written"], s["variables"], s["issues"]["error"], s["issues"]["warning"]]])
    out += ["", "## What runs what", ""]
    for root in model["roots"]:
        out += _call_tree(model, root, 0, set())
    out += ["", "## Issues", ""]
    if model["issues"]:
        out += _table(["Severity", "Code", "File", "Where", "What"],
                      [[i["severity"], i["code"], i["file"], i["where"] or "", i["message"]] for i in model["issues"]])
    else:
        out.append("No issues found.")

    jobs = [f for f in model["files"].values() if f["kind"] == "job"]
    trans = [f for f in model["files"].values() if f["kind"] == "transformation"]
    if jobs:
        out += ["", "## Jobs"]
    for f in jobs:
        out += ["", f"### {f['name']}", "", f"`{f['path']}`" + (f": {f['description']}" if f["description"] else ""), ""]
        if f.get("parse_error"):
            out += [f"Could not be read: {f['parse_error']}"]
            continue
        if f["parameters"]:
            out.append("Parameters: " + ", ".join(f"`{p['name']}`" + (f" (default {p['default']})" if p["default"] else "")
                                                  for p in f["parameters"]))
            out.append("")
        if f["called_by"]:
            out.append("Run by: " + ", ".join(f"{c['file']} ({c['entry']})" for c in f["called_by"]))
            out.append("")
        out += _job_mermaid(f)
        out.append("")
        rows = []
        for e in f["entries"]:
            what = ""
            if e["call"] or e["type"] in ("TRANS", "JOB"):
                call = next((c for c in f["calls"] if c["entry"] == e["name"]), {})
                what = f"runs {call.get('path') or call.get('filename')} ({call.get('status')})"
            elif e["sql"]:
                what = "SQL: " + e["sql"][:80]
            elif e["start"]:
                sched = e["details"].get("schedule", {})
                what = "schedule: " + sched.get("type", "none") + (f" at {sched['at']}" if sched.get("at") else "") + \
                       (f" on {sched['day']}" if sched.get("day") else "")
            fail = ", ".join(h["to"] for h in f["hops"] if h["from"] == e["name"] and h["condition"] == "failure")
            rows.append([e["name"], e["label"], what, fail])
        out += _table(["Entry", "Type", "What it does", "On failure"], rows)
    if trans:
        out += ["", "## Transformations"]
    for f in trans:
        out += ["", f"### {f['name']}", "", f"`{f['path']}`" + (f": {f['description']}" if f["description"] else ""), ""]
        if f.get("parse_error"):
            out += [f"Could not be read: {f['parse_error']}"]
            continue
        if f["parameters"]:
            out.append("Parameters: " + ", ".join(f"`{p['name']}`" for p in f["parameters"]))
            out.append("")
        if f["called_by"]:
            out.append("Run by: " + ", ".join(f"{c['file']} ({c['entry']})" for c in f["called_by"]))
            out.append("")
        out += _trans_mermaid(f)
        out.append("")
        rows = []
        for st in f["steps"]:
            reads = ", ".join(r["key"] for r in st["reads"])
            writes = ", ".join(w["key"] for w in st["writes"])
            fields = ", ".join(st["fields_out"]) + ("" if st["fields_complete"] else " (incomplete)")
            err = st["error_handling"]["target"] if st["error_handling"] else ""
            rows.append([st["name"], st["label"] + ("" if st["known"] else " (not traced)"), reads, writes, fields, err])
        out += _table(["Step", "Type", "Reads", "Writes", "Fields out", "Errors to"], rows)
        sql_steps = [st for st in f["steps"] if st["sql"]]
        for st in sql_steps:
            out += ["", f"**{st['name']}** SQL:", "", "```sql", st["sql"], "```"]

    out += ["", "## Tables and files", ""]
    out += _table(["Object", "Kind", "Read by", "Written by"],
                  [[o["key"], o["kind"], "; ".join(_who(r) for r in o["read_by"]),
                    "; ".join(_who(w) for w in o["written_by"])] for o in model["objects"].values()])
    out += ["", "## Variables", ""]
    out += _table(["Variable", "Comes from", "Set or passed by", "Read by"],
                  [[v["name"], v["source"],
                    "; ".join(sorted({f"{x['file']} ({x['where']})" for x in v["set_by"] + v["passed_by"]})),
                    "; ".join(sorted({f"{x['file']} ({x['where']})" for x in v["read_by"]}))]
                   for v in model["variables"].values()])
    out += ["", "## Connections", "", "Passwords are never shown. The column says where each one lives.", ""]
    rows = []
    for f in model["files"].values():
        for c in f["connections"]:
            rows.append([f["path"], c["name"], c["type"], c["host"], c["database"], c["username"], c["password"]["kind"]])
    out += _table(["File", "Connection", "Type", "Host", "Database", "User", "Password"], rows)
    if model["unknown_types"]:
        out += ["", "## Step and entry types not traced yet", ""]
        out += _table(["Kind", "Type", "Count", "Files"],
                      [[u["kind"], u["type"], u["count"], ", ".join(u["files"])] for u in model["unknown_types"]])
    return "\n".join(out) + "\n"
