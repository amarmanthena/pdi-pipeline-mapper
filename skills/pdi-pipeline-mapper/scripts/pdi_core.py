"""Core parser: reads Pentaho PDI jobs (.kjb) and transformations (.ktr) into one versioned JSON model.

The model is the only thing the outputs read. Nothing in this module formats output.

    model = build_model(["examples/estate"])           # a folder: every job and transformation in it
    model = build_model(["jobs/jb_nightly.kjb"])        # one job and everything it runs, recursively

Every credential is redacted before the model is returned: password fields become a description of where
the secret lives (typed in, Kettle-obfuscated, or a variable), and a final pass removes any secret value
that is still in a string anywhere in the model.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from collections import defaultdict

from pdi_entries import ENTRY_HANDLERS, ENTRY_LABELS
from pdi_steps import STEP_HANDLERS, STEP_LABELS, flag, text

SCHEMA_VERSION = "1.0"
TOOL_NAME = "pdi-pipeline-mapper"
TOOL_VERSION = "0.2.0"

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

SECRET_TAG = re.compile(r"password|passwd|passphrase|pwd|secret|token|apikey|api_key|keyfilepass", re.I)
VAR_REF = re.compile(r"\$\{([^}]+)\}|%%([^%]+)%%")
ONLY_VARS = re.compile(r"^\s*(?:(?:\$\{[^}]+\}|%%[^%]+%%)\s*)+$")
ENCRYPTED = re.compile(r"Encrypted\s+[0-9A-Fa-f]{6,}")
INLINE_SECRET = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token)\b(\s*[=:]\s*)(['\"]?)([^\s;&'\",)<>]+)")
SECRET_NAME = re.compile(r"password|passwd|pwd|secret|token|api_?key|credential", re.I)

INTERNAL_DIRS = ("Internal.Entry.Current.Directory", "Internal.Job.Filename.Directory",
                 "Internal.Transformation.Filename.Directory")
BUILTIN_VARIABLES = {"user.dir", "user.home", "user.name", "java.io.tmpdir", "os.name", "file.separator",
                     "line.separator", "path.separator", "KETTLE_HOME"}
SKIP_SCAN_TAGS = {"name", "description", "GUI", "xloc", "yloc", "draw", "extended_description", "nr"}


# --- small helpers ----------------------------------------------------------------------------------

def classify_secret(value: str) -> dict:
    """Describe a secret without keeping it: none, variable, Kettle-obfuscated or typed in plain text."""
    value = (value or "").strip()
    if not value:
        return {"present": False, "kind": "none"}
    if ONLY_VARS.match(value):
        return {"present": True, "kind": "variable",
                "variables": [m.group(1) or m.group(2) for m in VAR_REF.finditer(value)]}
    if value.startswith("Encrypted "):
        return {"present": True, "kind": "obfuscated"}
    return {"present": True, "kind": "plain_text"}


def is_builtin(name: str) -> bool:
    return name.startswith("Internal.") or name in BUILTIN_VARIABLES or name.startswith("KETTLE_")


def _scan_vars(el: ET.Element) -> list[str]:
    """Every ${VAR} and %%VAR%% in an element's text, except its own name, description and layout."""
    found = []
    for child in el:
        if child.tag in SKIP_SCAN_TAGS:
            continue
        for node in child.iter():
            if node.text:
                found.extend(m.group(1) or m.group(2) for m in VAR_REF.finditer(node.text))
    return sorted(set(found))


def _gui(el: ET.Element) -> dict | None:
    x, y = text(el, "GUI/xloc") or text(el, "xloc"), text(el, "GUI/yloc") or text(el, "yloc")
    if x.lstrip("-").isdigit() and y.lstrip("-").isdigit():
        return {"x": int(x), "y": int(y)}
    return None


def _parameters(el: ET.Element | None) -> list[dict]:
    if el is None:
        return []
    return [{"name": text(p, "name"), "default": text(p, "default_value"), "description": text(p, "description")}
            for p in el.findall("parameters/parameter") if text(p, "name")]


class _Ctx:
    """State collected while loading files: secrets to scrub and issues to report."""

    def __init__(self):
        self.secrets: set[str] = set()
        self.issues: list[dict] = []

    def issue(self, severity, code, file, message, where=None, where_kind=None):
        self.issues.append({"severity": severity, "code": code, "file": file, "where": where,
                            "where_kind": where_kind, "message": message})

    def secret_fields(self, el: ET.Element) -> list[dict]:
        """Find secret-looking fields in an element, remember their values for scrubbing, return descriptions."""
        out = []
        for node in el.iter():
            tag, value = node.tag, (node.text or "").strip()
            if SECRET_TAG.search(tag) and value and not node.findall("*"):
                self.remember(value)
                out.append({"field": tag, **classify_secret(value)})
        for attr in el.iter("attribute"):
            code = text(attr, "code")
            inner = attr.find("attribute")
            value = (inner.text or "").strip() if inner is not None and inner.text else ""
            if code and value and SECRET_TAG.search(code):
                self.remember(value)
                out.append({"field": code, **classify_secret(value)})
        return out

    def inline_secrets(self, value: str) -> list[str]:
        """Secrets typed into free text (SQL, scripts, URLs). Returns the key names found."""
        keys = []
        for m in INLINE_SECRET.finditer(value or ""):
            secret = m.group(4)
            if secret.startswith(("${", "%%")) or secret in ("?", "''", '""'):
                continue
            self.remember(secret)
            keys.append(m.group(1))
        for m in ENCRYPTED.finditer(value or ""):
            self.remember(m.group(0))
            keys.append("Encrypted")
        return keys

    def remember(self, value: str):
        if classify_secret(value)["kind"] in ("plain_text", "obfuscated"):
            self.secrets.add(value)
            if value.startswith("Encrypted "):
                self.secrets.add(value.split(None, 1)[1])


def scrub(obj, secrets: set[str]):
    """Return a copy of obj with every known secret and every secret-looking assignment replaced by ***."""
    ordered = sorted((s for s in secrets if len(s) >= 3), key=len, reverse=True)

    def clean(s: str) -> str:
        for secret in ordered:
            if secret in s:
                s = s.replace(secret, "***")
        s = ENCRYPTED.sub("Encrypted ***", s)

        def repl(m):
            value = m.group(4)
            if value.startswith(("${", "%%")) or value in ("?", "***"):
                return m.group(0)
            return m.group(1) + m.group(2) + m.group(3) + "***"
        return INLINE_SECRET.sub(repl, s)

    if isinstance(obj, str):
        return clean(obj)
    if isinstance(obj, list):
        return [scrub(v, secrets) for v in obj]
    if isinstance(obj, dict):
        return {clean(k) if isinstance(k, str) else k: scrub(v, secrets) for k, v in obj.items()}
    return obj


# --- connections ------------------------------------------------------------------------------------

def _connection(el: ET.Element, ctx: _Ctx, rel: str) -> dict:
    name = text(el, "name")
    pw = classify_secret(text(el, "password"))
    secrets = ctx.secret_fields(el)
    url_keys = []
    for node in el.iter():
        if node.tag != "password" and node.text:
            url_keys += ctx.inline_secrets(node.text)
    conn = {
        "name": name, "type": text(el, "type"), "access": text(el, "access"), "host": text(el, "server"),
        "database": text(el, "database"), "port": text(el, "port"), "username": text(el, "username"),
        "password": pw, "variables_read": _scan_vars(el),
    }
    for s in secrets:
        if s["kind"] in ("plain_text", "obfuscated"):
            how = "typed in plain text" if s["kind"] == "plain_text" else "stored Kettle-obfuscated, which anyone can reverse"
            ctx.issue("error", "HARDCODED_PASSWORD", rel, f"connection {name}: {s['field']} is {how}; use a variable "
                      "set from kettle.properties or a secrets store", name, "connection")
    if url_keys:
        ctx.issue("error", "HARDCODED_PASSWORD", rel, f"connection {name}: a secret is typed into its settings "
                  f"({', '.join(sorted(set(url_keys)))})", name, "connection")
    return conn


# --- transformations --------------------------------------------------------------------------------

def _parse_transformation(root: ET.Element, rel: str, ctx: _Ctx) -> dict:
    info = root.find("info")
    model = {
        "kind": "transformation", "path": rel, "name": text(info, "name") or os.path.splitext(os.path.basename(rel))[0],
        "description": text(info, "description"), "parameters": _parameters(info),
        "connections": [_connection(c, ctx, rel) for c in root.findall("connection")],
        "steps": [], "hops": [], "calls": [], "called_by": [],
    }
    seen = set()
    for s in root.findall("step"):
        name, type_id = text(s, "name"), text(s, "type")
        if name in seen:
            continue
        seen.add(name)
        handler = STEP_HANDLERS.get(type_id)
        part, handler_error = {}, None
        if handler:
            try:
                part = handler(s) or {}
            except Exception as exc:  # degrade, never crash
                handler_error = f"{type(exc).__name__}: {exc}"
                part = {}
        known = handler is not None and handler_error is None
        fields_rule = part.get("fields") or {"mode": "passthrough", "complete": False}
        if not known:
            fields_rule = {"mode": "passthrough", "complete": False}
        step = {
            "name": name, "type": type_id, "label": STEP_LABELS.get(type_id, type_id), "known": known,
            "description": text(s, "description"), "copies": text(s, "copies", "1"),
            "distribute": text(s, "distribute", "Y") == "Y",
            "connection": part.get("connection") or (text(s, "connection") or None),
            "sql": part.get("sql") or None,
            "reads": part.get("reads", []), "writes": part.get("writes", []),
            "fields_in": [], "fields_out": [], "fields_complete": True,
            "details": part.get("details", {}), "targets": part.get("targets", {}),
            "variables_read": sorted(set(_scan_vars(s)) | set(part.get("variables_read", []))),
            "variables_set": part.get("variables_set", []),
            "secrets": [], "error_handling": None, "gui": _gui(s),
        }
        if handler_error:
            step["handler_error"] = handler_error
        step["_fields"] = fields_rule
        step["secrets"] = [x for x in ctx.secret_fields(s) if x["kind"] != "none"]
        for x in step["secrets"]:
            if x["kind"] in ("plain_text", "obfuscated"):
                ctx.issue("error", "HARDCODED_PASSWORD", rel, f"step {name}: {x['field']} holds a password typed into "
                          "the step", name, "step")
        free_text = (step["sql"] or "") + "\n" + "\n".join(
            sc.get("script", "") for sc in step["details"].get("scripts", []))
        keys = ctx.inline_secrets(free_text)
        if keys:
            ctx.issue("error", "HARDCODED_PASSWORD", rel, f"step {name}: a secret is typed into its "
                      f"{'script' if step['details'].get('scripts') else 'SQL'} ({', '.join(sorted(set(keys)))})",
                      name, "step")
        if not known:
            reason = f"its handler failed ({handler_error})" if handler_error else "no handler for this step type yet"
            ctx.issue("info", "UNKNOWN_STEP", rel, f"step {name} has type {type_id}: {reason}; it is listed, and "
                      "its fields and lineage are not traced", name, "step")
        model["steps"].append(step)

    names = {s["name"] for s in model["steps"]}
    errors = {}
    for e in root.findall("step_error_handling/error"):
        src, tgt = text(e, "source_step"), text(e, "target_step")
        errors[(src, tgt)] = {
            "target": tgt, "enabled": flag(e, "is_enabled"),
            "error_fields": [v for v in (text(e, "nr_valuename"), text(e, "descriptions_valuename"),
                                         text(e, "fields_valuename"), text(e, "codes_valuename")) if v],
            "max_errors": text(e, "max_errors") or None,
        }
    for h in root.findall("order/hop"):
        frm, to = text(h, "from"), text(h, "to")
        hop = {"from": frm, "to": to, "enabled": text(h, "enabled", "Y") == "Y", "error": (frm, to) in errors,
               "label": None, "broken": frm not in names or to not in names}
        model["hops"].append(hop)
    by_name = {s["name"]: s for s in model["steps"]}
    for (src, tgt), eh in errors.items():
        if src in by_name:
            by_name[src]["error_handling"] = eh
    for s in model["steps"]:
        for label, target in s["targets"].items():
            if label not in ("true", "false"):
                continue
            for hop in model["hops"]:
                if hop["from"] == s["name"] and hop["to"] == target:
                    hop["label"] = label
            if target not in names:
                ctx.issue("error", "BROKEN_HOP", rel, f"step {s['name']} sends {label} rows to step {target}, "
                          "which does not exist", s["name"], "step")
    for hop in model["hops"]:
        if hop["broken"]:
            missing = [n for n in (hop["from"], hop["to"]) if n not in names]
            ctx.issue("error", "BROKEN_HOP", rel, f"hop {hop['from']} -> {hop['to']} points at "
                      f"{' and '.join(missing)}, which is not a step in this transformation", hop["from"], "hop")
        elif not hop["enabled"]:
            ctx.issue("info", "DISABLED_HOP", rel, f"hop {hop['from']} -> {hop['to']} is disabled", hop["from"], "hop")
    _propagate_fields(model)
    connected = {h["from"] for h in model["hops"]} | {h["to"] for h in model["hops"]}
    if len(model["steps"]) > 1:
        for s in model["steps"]:
            # An Execute SQL script step with no hops is a real pattern: it runs once when the transformation starts.
            if s["type"] == "ExecSQL" and not s["details"].get("execute_each_row"):
                continue
            if s["name"] not in connected:
                ctx.issue("warning", "ORPHAN_STEP", rel, f"step {s['name']} has no hops, so no rows reach it or "
                          "leave it", s["name"], "step")
    return model


def _propagate_fields(model: dict):
    steps = model["steps"]
    by = {s["name"]: s for s in steps}
    normal = defaultdict(list)
    error_in = defaultdict(list)
    for h in model["hops"]:
        if h["broken"] or not h["enabled"]:
            continue
        (error_in if h["error"] else normal)[h["to"]].append(h["from"])
    indeg = {s["name"]: 0 for s in steps}
    out_edges = defaultdict(list)
    for to, frms in list(normal.items()) + list(error_in.items()):
        for f in frms:
            indeg[to] += 1
            out_edges[f].append(to)
    order, ready = [], [s["name"] for s in steps if indeg[s["name"]] == 0]
    while ready:
        n = ready.pop(0)
        order.append(n)
        for t in out_edges[n]:
            indeg[t] -= 1
            if indeg[t] == 0:
                ready.append(t)
    order += [s["name"] for s in steps if s["name"] not in order]  # loops: best effort in file order
    done = set()
    for name in order:
        s = by[name]
        rule = s.pop("_fields")
        ins, complete = [], True
        lookup_step = s["targets"].get("lookup")
        lookup_names: list[str] = []
        for frm in normal[name]:
            up = by[frm]
            if frm not in done:
                complete = False
            if frm == lookup_step:
                lookup_names = up["fields_out"]
                continue
            ins.extend(f for f in up["fields_out"] if f not in ins)
            complete = complete and up["fields_complete"]
        for frm in error_in[name]:
            up = by[frm]
            eh = up["error_handling"] or {}
            ins.extend(f for f in up["fields_in"] + eh.get("error_fields", []) if f not in ins)
            complete = complete and up["fields_complete"]
        mode = rule.get("mode")
        names = rule.get("names", [])
        if mode == "source":
            out = list(names)
            complete = rule.get("complete", True)
        elif mode == "select" and names:
            out = list(names)
        elif mode == "select":
            renamed = rule.get("renamed", {})
            out = [renamed.get(f, f) for f in ins if f not in rule.get("removed", [])]
        else:
            renamed = rule.get("renamed", {})
            out = [renamed.get(f, f) for f in ins]
            if mode == "add":
                out += [n for n in names if n not in out]
            complete = complete and rule.get("complete", True)
        if mode != "source" and not rule.get("complete", True):
            complete = False
        s["fields_in"] = ins
        s["fields_lookup"] = lookup_names if lookup_step else None
        s["fields_out"] = out
        s["fields_complete"] = bool(complete)
        done.add(name)


# --- jobs -------------------------------------------------------------------------------------------

def _parse_job(root: ET.Element, rel: str, ctx: _Ctx) -> dict:
    model = {
        "kind": "job", "path": rel, "name": text(root, "name") or os.path.splitext(os.path.basename(rel))[0],
        "description": text(root, "description"), "parameters": _parameters(root),
        "connections": [_connection(c, ctx, rel) for c in root.findall("connection")],
        "entries": [], "hops": [], "calls": [], "called_by": [],
    }
    seen = {}
    for e in root.findall("entries/entry"):
        name, type_id = text(e, "name"), text(e, "type")
        if name in seen:
            seen[name]["copies"] += 1
            continue
        handler = ENTRY_HANDLERS.get(type_id)
        part, handler_error = {}, None
        if handler:
            try:
                part = handler(e) or {}
            except Exception as exc:
                handler_error = f"{type(exc).__name__}: {exc}"
        known = handler is not None and handler_error is None
        entry = {
            "name": name, "type": type_id, "label": ENTRY_LABELS.get(type_id, type_id), "known": known,
            "description": text(e, "description"), "copies": 1, "start": type_id == "SPECIAL" and flag(e, "start"),
            "parallel": flag(e, "parallel"), "connection": part.get("connection"), "sql": part.get("sql") or None,
            "reads": part.get("reads", []), "writes": part.get("writes", []), "details": part.get("details", {}),
            "call": None, "variables_read": _scan_vars(e), "variables_set": part.get("variables_set", []),
            "secrets": [], "gui": _gui(e),
        }
        if handler_error:
            entry["handler_error"] = handler_error
        entry["secrets"] = [x for x in ctx.secret_fields(e) if x["kind"] != "none"]
        for x in entry["secrets"]:
            if x["kind"] in ("plain_text", "obfuscated"):
                how = "typed in plain text" if x["kind"] == "plain_text" else "stored Kettle-obfuscated"
                ctx.issue("error", "HARDCODED_PASSWORD", rel, f"entry {name}: {x['field']} is {how}", name, "entry")
        free = (entry["sql"] or "") + "\n" + entry["details"].get("script", "")
        keys = ctx.inline_secrets(free)
        if keys:
            ctx.issue("error", "HARDCODED_PASSWORD", rel, f"entry {name}: a secret is typed into its script or SQL",
                      name, "entry")
        if not known:
            ctx.issue("info", "UNKNOWN_ENTRY", rel, f"entry {name} has type {type_id}: no handler for this entry type "
                      "yet; it is listed with its hops only", name, "entry")
        if part.get("call"):
            model["calls"].append({"entry": name, **part["call"]})
        seen[name] = entry
        model["entries"].append(entry)
    names = set(seen)
    for h in root.findall("hops/hop"):
        frm, to = text(h, "from"), text(h, "to")
        if flag(h, "unconditional"):
            cond = "unconditional"
        else:
            cond = "success" if text(h, "evaluation", "Y") == "Y" else "failure"
        hop = {"from": frm, "to": to, "enabled": text(h, "enabled", "Y") == "Y", "condition": cond,
               "broken": frm not in names or to not in names}
        model["hops"].append(hop)
        if hop["broken"]:
            missing = [n for n in (frm, to) if n not in names]
            ctx.issue("error", "BROKEN_HOP", rel, f"hop {frm} -> {to} points at {' and '.join(missing)}, which is not "
                      "an entry in this job", frm, "hop")
        elif not hop["enabled"]:
            ctx.issue("info", "DISABLED_HOP", rel, f"hop {frm} -> {to} is disabled", frm, "hop")
    starts = [e for e in model["entries"] if e["start"]]
    if not starts:
        ctx.issue("error", "NO_START", rel, "the job has no START entry, so nothing in it runs")
    else:
        reach, todo = set(), [e["name"] for e in starts]
        while todo:
            n = todo.pop()
            if n in reach:
                continue
            reach.add(n)
            todo += [h["to"] for h in model["hops"] if h["from"] == n and h["enabled"] and not h["broken"]]
        for e in model["entries"]:
            if e["name"] not in reach:
                ctx.issue("warning", "UNREACHABLE_ENTRY", rel, f"entry {e['name']} cannot be reached from START, so "
                          "it never runs", e["name"], "entry")
    for e in model["entries"]:
        if e["type"] in ("TRANS", "JOB"):
            if not any(h["from"] == e["name"] and h["condition"] == "failure" and h["enabled"] for h in model["hops"]):
                e["on_failure"] = None
            else:
                e["on_failure"] = sorted(h["to"] for h in model["hops"] if h["from"] == e["name"]
                                         and h["condition"] == "failure" and h["enabled"])
    return model


# --- loading ----------------------------------------------------------------------------------------

def load_properties(path: str, ctx: _Ctx) -> dict[str, str]:
    """Read a kettle.properties file. Values of secret-looking names are never kept."""
    props = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith(("#", "!")):
                continue
            m = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)", line)
            if not m:
                continue
            key, value = m.group(1), m.group(2)
            if SECRET_NAME.search(key):
                if value:
                    ctx.secrets.add(value)
                    if value.startswith("Encrypted "):
                        ctx.secrets.add(value.split(None, 1)[1])
                value = "***" if value else ""
            props[key] = value
    return props


def _resolve(filename: str, kind: str, caller_abs: str, props: dict, defaults: dict) -> tuple[str | None, str]:
    """Resolve a job entry's filename. Returns (absolute path or None, status)."""
    s = (filename or "").strip()
    if not s:
        return None, "empty"
    if s.startswith("file:///"):
        s = s[7:]
    elif s.startswith("file://"):
        s = s[7:]
    caller_dir = os.path.dirname(caller_abs)
    for name in INTERNAL_DIRS:
        s = s.replace("${" + name + "}", caller_dir).replace("%%" + name + "%%", caller_dir)

    def sub(m):
        name = m.group(1) or m.group(2)
        value = props.get(name, defaults.get(name))
        return value if value not in (None, "", "***") else m.group(0)
    s = VAR_REF.sub(sub, s)
    if VAR_REF.search(s):
        return None, "unresolved"
    path = s if os.path.isabs(s) else os.path.join(caller_dir, s)
    path = os.path.normpath(path)
    if not os.path.splitext(path)[1]:
        path += ".kjb" if kind == "job" else ".ktr"
    return path, "found" if os.path.isfile(path) else "missing"


def _find_properties(start: str, levels: int = 3) -> str | None:
    """The nearest kettle.properties at or above a file's folder (also in a .kettle folder), up to a few levels."""
    d = start
    for _ in range(levels + 1):
        for cand in (os.path.join(d, "kettle.properties"), os.path.join(d, ".kettle", "kettle.properties")):
            if os.path.isfile(cand):
                return cand
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def _rel(path: str, base: str) -> str:
    return os.path.relpath(path, base).replace(os.sep, "/")


def _parse_file(abspath: str, rel: str, ctx: _Ctx) -> dict:
    kind = "job" if abspath.lower().endswith(".kjb") else "transformation"
    try:
        root = ET.parse(abspath).getroot()
    except (ET.ParseError, OSError, UnicodeDecodeError) as exc:
        ctx.issue("error", "PARSE_ERROR", rel, f"the file could not be read as PDI XML: {exc}")
        return {"kind": kind, "path": rel, "name": os.path.splitext(os.path.basename(rel))[0], "parse_error": str(exc),
                "description": "", "parameters": [], "connections": [], "steps" if kind == "transformation"
                else "entries": [], "hops": [], "calls": [], "called_by": []}
    if root.tag == "job":
        model = _parse_job(root, rel, ctx)
    elif root.tag == "transformation":
        model = _parse_transformation(root, rel, ctx)
    else:
        ctx.issue("error", "PARSE_ERROR", rel, f"the root element is <{root.tag}>, not <job> or <transformation>")
        return {"kind": kind, "path": rel, "name": os.path.basename(rel), "parse_error": f"root element {root.tag}",
                "description": "", "parameters": [], "connections": [], "steps" if kind == "transformation"
                else "entries": [], "hops": [], "calls": [], "called_by": []}
    # Secrets anywhere else in the file (slave servers, log tables, cluster schemas) are scrubbed too.
    for child in root:
        if child.tag not in ("step", "entries", "connection"):
            for x in ctx.secret_fields(child):
                if x["kind"] in ("plain_text", "obfuscated"):
                    ctx.issue("error", "HARDCODED_PASSWORD", rel, f"{child.tag}: {x['field']} holds a password "
                              "typed into the file", child.tag, "file")
    model["parse_error"] = None
    return model


def build_model(inputs: list[str], properties: list[str] | tuple = ()) -> dict:
    """Load jobs and transformations from files or folders and return the redacted model."""
    ctx = _Ctx()
    start_files, dir_inputs, prop_files = [], [], list(properties)
    for item in inputs:
        item = os.path.abspath(item)
        if os.path.isdir(item):
            dir_inputs.append(item)
            for dirpath, dirnames, filenames in os.walk(item):
                dirnames.sort()
                for fn in sorted(filenames):
                    if fn.lower().endswith((".kjb", ".ktr")):
                        start_files.append(os.path.join(dirpath, fn))
            auto = os.path.join(item, "kettle.properties")
            if os.path.isfile(auto) and auto not in prop_files:
                prop_files.append(auto)
        elif os.path.isfile(item):
            start_files.append(item)
            auto = _find_properties(os.path.dirname(item))
            if auto and auto not in prop_files:
                prop_files.append(auto)
        else:
            raise FileNotFoundError(item)
    props: dict[str, str] = {}
    for p in prop_files:
        props.update(load_properties(p, ctx))

    raw: dict[str, ET.Element | None] = {}
    queue = list(start_files)
    order: list[str] = []
    while queue:
        p = os.path.normpath(queue.pop(0))
        if p in raw:
            continue
        raw[p] = None
        order.append(p)
        try:
            root = ET.parse(p).getroot()
        except (ET.ParseError, OSError, UnicodeDecodeError):
            continue
        raw[p] = root
        if root.tag != "job":
            continue
        defaults = {text(x, "name"): text(x, "default_value") for x in root.findall("parameters/parameter")}
        for e in root.findall("entries/entry"):
            if text(e, "type") not in ("TRANS", "JOB"):
                continue
            if text(e, "specification_method", "filename") in ("rep_name", "rep_ref"):
                continue
            path, status = _resolve(text(e, "filename"), "job" if text(e, "type") == "JOB" else "transformation",
                                    p, props, defaults)
            if status == "found":
                queue.append(path)

    anchors = dir_inputs + [os.path.dirname(p) for p in order]
    base = os.path.commonpath(anchors) if anchors else os.getcwd()
    files: dict[str, dict] = {}
    abs_by_rel = {}
    for p in order:
        rel = _rel(p, base)
        abs_by_rel[rel] = p
        files[rel] = _parse_file(p, rel, ctx)

    # Calls: resolve each sub-job and sub-transformation and link both ends.
    for rel, f in files.items():
        defaults = {x["name"]: x["default"] for x in f["parameters"]}
        for call in f["calls"]:
            if call["method"] in ("rep_name", "rep_ref"):
                call.update(path=None, status="repository")
                ctx.issue("info", "REPOSITORY_REFERENCE", rel, f"entry {call['entry']} runs a {call['kind']} from a "
                          "Pentaho repository, which is not followed", call["entry"], "entry")
            else:
                path, status = _resolve(call["filename"], call["kind"], abs_by_rel[rel], props, defaults)
                call["path"] = _rel(path, base) if path else None
                call["status"] = status
                if status == "missing":
                    ctx.issue("error", "MISSING_FILE", rel, f"entry {call['entry']} runs {call['path']}, which does "
                              "not exist", call["entry"], "entry")
                elif status in ("unresolved", "empty"):
                    ctx.issue("warning", "UNRESOLVED_FILE", rel, f"entry {call['entry']} runs {call['filename'] or 'a file with no name'}, and the path "
                              "depends on a variable that is not set here",
                              call["entry"], "entry")
            for e in f["entries"]:
                if e["name"] == call["entry"]:
                    e["call"] = call.get("path")
            target = files.get(call.get("path") or "")
            if call["status"] == "found" and target:
                target["called_by"].append({"file": rel, "entry": call["entry"]})
                declared = {p["name"] for p in target["parameters"]}
                for prm in call["parameters"]:
                    if prm["name"] not in declared:
                        ctx.issue("warning", "PARAMETER_NOT_DECLARED", rel, f"entry {call['entry']} passes "
                                  f"parameter {prm['name']}, which {call['path']} does not declare, so the value is "
                                  "dropped", call["entry"], "entry")

    _check_cycles(files, ctx)
    if dir_inputs:
        called = {c["path"] for f in files.values() for c in f["calls"] if c.get("status") == "found"}
        roots = [r for r in files if r not in called]
    else:
        roots = [_rel(os.path.normpath(p), base) for p in start_files]
    roots = sorted(set(roots), key=lambda r: (files[r]["kind"] != "job", r))

    objects = _objects(files)
    variables = _variables(files, props, ctx)
    _step_checks(files, ctx)
    unknown = _unknown_types(files)
    issues = sorted(ctx.issues, key=lambda i: (SEVERITY_ORDER[i["severity"]], i["file"] or "", i["where"] or "",
                                                i["code"], i["message"]))
    deduped, seen = [], set()
    for i in issues:
        key = (i["code"], i["file"], i["where"], i["message"])
        if key not in seen:
            seen.add(key)
            deduped.append(i)
    for rel, f in files.items():
        f["issue_count"] = {s: sum(1 for i in deduped if i["file"] == rel and i["severity"] == s)
                            for s in ("error", "warning", "info")}
    model = {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
        "base": os.path.basename(base) or base,
        "roots": roots,
        "summary": _summary(files, objects, variables, deduped, unknown),
        "files": dict(sorted(files.items())),
        "objects": objects,
        "variables": variables,
        "properties": dict(sorted(props.items())),
        "unknown_types": unknown,
        "issues": deduped,
    }
    return scrub(model, ctx.secrets)


def _check_cycles(files: dict, ctx: _Ctx):
    graph = {rel: [c["path"] for c in f["calls"] if c.get("status") == "found"] for rel, f in files.items()}
    state: dict[str, int] = {}
    reported = set()

    def visit(n, stack):
        state[n] = 1
        stack.append(n)
        for m in graph.get(n, []):
            if state.get(m) == 1:
                loop = stack[stack.index(m):] + [m]
                key = frozenset(loop)
                if key not in reported:
                    reported.add(key)
                    ctx.issue("error", "CALL_CYCLE", n, "these files run each other in a loop: " + " -> ".join(loop))
            elif m in graph and state.get(m) is None:
                visit(m, stack)
        stack.pop()
        state[n] = 2
    for n in sorted(graph):
        if state.get(n) is None:
            visit(n, [])


def _object_key(ref: dict) -> str:
    if ref["kind"] == "file":
        return "file:" + ref["name"].replace("\\", "/")
    return f"{ref.get('connection') or '?'}:{ref['name']}"


def _objects(files: dict) -> dict:
    objects: dict[str, dict] = {}
    for rel, f in files.items():
        conns = {c["name"]: c for c in f["connections"]}
        for item in f.get("steps", []) + f.get("entries", []):
            for direction in ("reads", "writes"):
                for ref in item[direction]:
                    key = _object_key(ref)
                    ref["key"] = key
                    obj = objects.setdefault(key, {
                        "key": key, "kind": ref["kind"], "name": ref["name"], "connection": ref.get("connection"),
                        "database": None, "read_by": [], "written_by": []})
                    c = conns.get(ref.get("connection"))
                    if c and not obj["database"]:
                        obj["database"] = {"type": c["type"], "host": c["host"], "database": c["database"]}
                    who = {"file": rel, "step" if f["kind"] == "transformation" else "entry": item["name"],
                           "type": item["type"]}
                    target = obj["read_by"] if direction == "reads" else obj["written_by"]
                    if who not in target:
                        target.append(who)
    return dict(sorted(objects.items()))


def _variables(files: dict, props: dict, ctx: _Ctx) -> dict:
    v: dict[str, dict] = {}

    def get(name):
        return v.setdefault(name, {"name": name, "source": None, "declared_in": [], "set_by": [], "passed_by": [],
                                   "read_by": [], "property": name in props})
    for rel, f in files.items():
        for p in f["parameters"]:
            get(p["name"])["declared_in"].append({"file": rel, "default": p["default"]})
        for c in f["connections"]:
            for name in c["variables_read"]:
                get(name)["read_by"].append({"file": rel, "where": f"connection {c['name']}"})
        kind = "step" if f["kind"] == "transformation" else "entry"
        for item in f.get("steps", []) + f.get("entries", []):
            for name in item["variables_read"]:
                get(name)["read_by"].append({"file": rel, "where": f"{kind} {item['name']}"})
            for s in item["variables_set"]:
                get(s["name"])["set_by"].append({"file": rel, "where": f"{kind} {item['name']}", "scope": s["scope"]})
        for call in f["calls"]:
            for prm in call["parameters"]:
                get(prm["name"])["passed_by"].append({"file": rel, "where": f"entry {call['entry']}",
                                                      "to": call.get("path")})
    reachable = _reachable(files)
    for name, info in v.items():
        if info["property"]:
            info["source"] = "kettle.properties"
        elif info["declared_in"]:
            info["source"] = "parameter"
        elif info["set_by"] or info["passed_by"]:
            info["source"] = "set"
        elif is_builtin(name):
            info["source"] = "built in"
        else:
            info["source"] = "missing"
        if info["source"] == "missing" and info["read_by"]:
            places = sorted({f"{r['file']} ({r['where']})" for r in info["read_by"]})
            ctx.issue("warning", "VARIABLE_NEVER_SET", info["read_by"][0]["file"], f"variable {name} is read but never "
                      f"set, declared or found in kettle.properties in the files mapped: {'; '.join(places)}", name, "variable")
        if info["set_by"] and not info["read_by"] and not is_builtin(name):
            where = "; ".join(sorted({f"{s['file']} ({s['where']})" for s in info["set_by"]}))
            ctx.issue("warning", "UNUSED_VARIABLE", info["set_by"][0]["file"], f"variable {name} is set but nothing "
                      f"reads it: {where}", name, "variable")
        for d in info["declared_in"]:
            readers = {r["file"] for r in info["read_by"]}
            if not readers & reachable.get(d["file"], {d["file"]}):
                ctx.issue("info", "UNUSED_PARAMETER", d["file"], f"parameter {name} is declared but nothing in this "
                          "file or what it runs reads it", name, "parameter")
    return dict(sorted(v.items()))


def _reachable(files: dict) -> dict[str, set]:
    graph = {rel: [c["path"] for c in f["calls"] if c.get("status") == "found"] for rel, f in files.items()}
    out = {}
    for rel in files:
        seen, todo = set(), [rel]
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            todo += graph.get(n, [])
        out[rel] = seen
    return out


def _step_checks(files: dict, ctx: _Ctx):
    for rel, f in files.items():
        for s in f.get("steps", []):
            if s["details"].get("select_star"):
                ctx.issue("warning", "SELECT_STAR", rel, f"step {s['name']} runs SELECT *, so a new or dropped column "
                          "in the source changes what flows downstream", s["name"], "step")
            if s["type"] == "TableOutput":
                eh = s["error_handling"]
                if not eh or not eh["enabled"]:
                    table = s["details"].get("table") or "its table"
                    ctx.issue("warning", "TABLE_OUTPUT_NO_ERROR_HANDLING", rel, f"step {s['name']} writes {table} with "
                              "no error handling, so one bad row stops the transformation", s["name"], "step")


def _unknown_types(files: dict) -> list[dict]:
    found: dict[tuple, dict] = {}
    for rel, f in files.items():
        kind = "step" if f["kind"] == "transformation" else "entry"
        for item in f.get("steps", []) + f.get("entries", []):
            if not item["known"]:
                u = found.setdefault((kind, item["type"]), {"kind": kind, "type": item["type"], "count": 0, "files": []})
                u["count"] += 1
                if rel not in u["files"]:
                    u["files"].append(rel)
    return [found[k] for k in sorted(found)]


def _summary(files, objects, variables, issues, unknown) -> dict:
    jobs = [f for f in files.values() if f["kind"] == "job"]
    trans = [f for f in files.values() if f["kind"] == "transformation"]
    return {
        "jobs": len(jobs), "transformations": len(trans),
        "entries": sum(len(f["entries"]) for f in jobs), "steps": sum(len(f["steps"]) for f in trans),
        "hops": sum(len(f["hops"]) for f in files.values()),
        "connections": len({c["name"] for f in files.values() for c in f["connections"]}),
        "tables": sum(1 for o in objects.values() if o["kind"] == "table"),
        "files_read_or_written": sum(1 for o in objects.values() if o["kind"] == "file"),
        "variables": len(variables),
        "missing_files": sum(1 for f in files.values() for c in f["calls"] if c.get("status") == "missing"),
        "unknown_step_types": sum(1 for u in unknown if u["kind"] == "step"),
        "issues": {s: sum(1 for i in issues if i["severity"] == s) for s in ("error", "warning", "info")},
    }
