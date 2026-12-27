"""Transformation step handlers, one small function per PDI step type.

Each handler reads one <step> element and returns a dict with the parts it knows about:

    connection   name of the database connection the step uses
    sql          SQL text the step runs
    reads        [{"kind": "table", "connection": c, "name": t} or {"kind": "file", "name": path}]
    writes       same shape as reads
    fields       {"mode": ..., "names": [...], "removed": [...], "renamed": {...}, "complete": bool}
                 mode is "source" (these fields replace the input), "add" (appended to the input),
                 "passthrough" (output equals input), "select" (only these, renamed) or "join" (union of inputs)
    details      handler specific facts for the reader
    variables_set   [{"name": ..., "scope": ...}]
    variables_read  [names] beyond the ${VAR} references the core finds in every step's text
    targets      {"true": step, "false": step} or {"lookup": step} or {"left": step, "right": step}

A step type with no handler is kept, marked unknown, and its fields pass through as incomplete.
Handlers never see or return passwords; the core handles credentials for every step the same way.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Callable

import pdi_sql

STEP_HANDLERS: dict[str, Callable[[ET.Element], dict]] = {}
STEP_LABELS: dict[str, str] = {}


def step(type_id: str, label: str):
    """Register a handler for a step type id (the <type> value in the .ktr)."""
    def wrap(fn):
        STEP_HANDLERS[type_id] = fn
        STEP_LABELS[type_id] = label
        return fn
    return wrap


def text(el: ET.Element | None, path: str, default: str = "") -> str:
    if el is None:
        return default
    found = el.find(path)
    if found is None or found.text is None:
        return default
    return found.text.strip()


def flag(el: ET.Element | None, path: str) -> bool:
    return text(el, path).upper() == "Y"


def _table(connection: str, schema: str, table: str) -> dict:
    name = f"{schema}.{table}" if schema else table
    return {"kind": "table", "connection": connection, "name": pdi_sql.normalize(name)}


def _sql_tables(connection: str, sql: str) -> tuple[list[dict], list[dict]]:
    found = pdi_sql.tables(sql)
    reads = [{"kind": "table", "connection": connection, "name": n} for n in found["reads"]]
    writes = [{"kind": "table", "connection": connection, "name": n} for n in found["writes"]]
    return reads, writes


def _field_list(el: ET.Element, container: str, item: str, name_tag: str = "name") -> list[str]:
    out = []
    for f in el.findall(f"{container}/{item}"):
        n = text(f, name_tag)
        if n:
            out.append(n)
    return out


# --- database ---------------------------------------------------------------------------------------

@step("TableInput", "Table input")
def table_input(el):
    conn, sql = text(el, "connection"), text(el, "sql")
    reads, _ = _sql_tables(conn, sql)
    sel = pdi_sql.select_fields(sql)
    return {
        "connection": conn, "sql": sql, "reads": reads,
        "fields": {"mode": "source", "names": sel["fields"], "complete": sel["complete"]},
        "details": {"select_star": sel["star"], "variables_replaced": flag(el, "variables_active"),
                    "execute_each_row": flag(el, "execute_each_row"), "limit": text(el, "limit", "0"),
                    "info_step": text(el, "lookup") or None},
    }


@step("TableOutput", "Table output")
def table_output(el):
    conn = text(el, "connection")
    schema, table = text(el, "schema"), text(el, "table")
    specify = flag(el, "specify_fields")
    columns = [{"column": text(f, "column_name"), "stream": text(f, "stream_name")}
               for f in el.findall("fields/field")]
    return {
        "connection": conn,
        "writes": [_table(conn, schema, table)] if table else [],
        "fields": {"mode": "passthrough", "complete": True},
        "details": {"schema": schema, "table": table, "truncate": flag(el, "truncate"),
                    "commit_size": text(el, "commit", ""), "specify_fields": specify,
                    "columns": columns if specify else [], "use_batch": flag(el, "use_batch")},
    }


@step("ExecSQL", "Execute SQL script")
def exec_sql(el):
    conn, sql = text(el, "connection"), text(el, "sql")
    reads, writes = _sql_tables(conn, sql)
    return {
        "connection": conn, "sql": sql, "reads": reads, "writes": writes,
        "fields": {"mode": "passthrough", "complete": True},
        "details": {"execute_each_row": flag(el, "execute_each_row"), "single_statement": flag(el, "single_statement"),
                    "variables_replaced": flag(el, "replace_variables"),
                    "arguments": _field_list(el, "arguments", "argument")},
    }


@step("DBLookup", "Database lookup")
def db_lookup(el):
    conn = text(el, "connection")
    lk = el.find("lookup")
    schema, table = text(lk, "schema"), text(lk, "table")
    keys = [{"stream": text(k, "name"), "column": text(k, "field"), "condition": text(k, "condition", "=")}
            for k in (lk.findall("key") if lk is not None else [])]
    values = [{"column": text(v, "name"), "as": text(v, "rename") or text(v, "name"), "default": text(v, "default")}
              for v in (lk.findall("value") if lk is not None else [])]
    return {
        "connection": conn,
        "reads": [_table(conn, schema, table)] if table else [],
        "fields": {"mode": "add", "names": [v["as"] for v in values], "complete": True},
        "details": {"schema": schema, "table": table, "keys": keys, "values": values,
                    "cached": flag(el, "cache"), "fail_on_multiple": flag(lk, "fail_on_multiple"),
                    "eat_row_on_failure": flag(lk, "eat_row_on_failure")},
    }


# --- joins and lookups ------------------------------------------------------------------------------

@step("MergeJoin", "Merge join")
def merge_join(el):
    left, right = text(el, "step1"), text(el, "step2")
    return {
        "fields": {"mode": "join", "complete": True},
        "targets": {"left": left, "right": right},
        "details": {"join_type": text(el, "join_type", "INNER"), "left_step": left, "right_step": right,
                    "left_keys": _field_list(el, "keys_1", "key", "."),
                    "right_keys": _field_list(el, "keys_2", "key", ".")},
    }


@step("JoinRows", "Join rows (cartesian product)")
def join_rows(el):
    return {
        "fields": {"mode": "join", "complete": True},
        "details": {"main_step": text(el, "main") or None, "cache_size": text(el, "cache_size", "")},
    }


@step("StreamLookup", "Stream lookup")
def stream_lookup(el):
    source = text(el, "from")
    lk = el.find("lookup")
    keys = [{"stream": text(k, "name"), "lookup_field": text(k, "field")}
            for k in (lk.findall("key") if lk is not None else [])]
    values = [{"field": text(v, "name"), "as": text(v, "rename") or text(v, "name"), "default": text(v, "default")}
              for v in (lk.findall("value") if lk is not None else [])]
    return {
        "fields": {"mode": "add", "names": [v["as"] for v in values], "complete": True},
        "targets": {"lookup": source},
        "details": {"lookup_step": source, "keys": keys, "values": values,
                    "preserve_memory": flag(el, "preserve_memory"), "sorted_list": flag(el, "sorted_list")},
    }


# --- row transforms ---------------------------------------------------------------------------------

@step("Calculator", "Calculator")
def calculator(el):
    calcs, added, removed = [], [], []
    for c in el.findall("calculation"):
        name = text(c, "field_name")
        calcs.append({"field": name, "calculation": text(c, "calc_type"), "a": text(c, "field_a"),
                      "b": text(c, "field_b"), "c": text(c, "field_c"), "type": text(c, "value_type")})
        if name:
            (removed if flag(c, "remove") else added).append(name)
    return {
        "fields": {"mode": "add", "names": added, "complete": True},
        "details": {"calculations": calcs, "temporary_fields": removed},
    }


def _condition(c: ET.Element | None) -> str:
    """Render a Filter rows condition tree as one line of text."""
    if c is None:
        return ""
    parts = []
    left, func = text(c, "leftvalue"), text(c, "function")
    if left or func:
        right = text(c, "rightvalue") or text(c, "value/text")
        expr = f"{left} {func} {right}".strip()
        parts.append(f"NOT ({expr})" if flag(c, "negate") else expr)
    subs = c.find("conditions")
    if subs is not None:
        for sub in subs.findall("condition"):
            op = text(sub, "operator")
            rendered = _condition(sub)
            if rendered:
                parts.append(f"{op} {rendered}".strip() if parts and op else rendered)
        if flag(c, "negate") and not (left or func):
            return "NOT (" + " ".join(parts) + ")"
    return " ".join(parts) if len(parts) < 2 else "(" + " ".join(parts) + ")"


@step("FilterRows", "Filter rows")
def filter_rows(el):
    true_to, false_to = text(el, "send_true_to"), text(el, "send_false_to")
    targets = {}
    if true_to:
        targets["true"] = true_to
    if false_to:
        targets["false"] = false_to
    return {
        "fields": {"mode": "passthrough", "complete": True},
        "targets": targets,
        "details": {"condition": _condition(el.find("compare/condition")), "send_true_to": true_to or None,
                    "send_false_to": false_to or None},
    }


@step("SortRows", "Sort rows")
def sort_rows(el):
    keys = [{"field": text(f, "name"), "ascending": flag(f, "ascending")} for f in el.findall("fields/field")]
    return {
        "fields": {"mode": "passthrough", "complete": True},
        "details": {"keys": keys, "unique_rows": flag(el, "unique_rows"), "sort_size": text(el, "sort_size", "")},
    }


def _group_by(el):
    group = _field_list(el, "group", "field")
    aggs = [{"as": text(f, "aggregate"), "field": text(f, "subject"), "function": text(f, "type")}
            for f in el.findall("fields/field")]
    return {
        "fields": {"mode": "source", "names": group + [a["as"] for a in aggs if a["as"]], "complete": True},
        "details": {"group_by": group, "aggregates": aggs, "all_rows": flag(el, "all_rows")},
    }


@step("GroupBy", "Group by")
def group_by(el):
    return _group_by(el)


@step("MemoryGroupBy", "Memory group by")
def memory_group_by(el):
    return _group_by(el)


@step("SelectValues", "Select values")
def select_values(el):
    selected, renamed = [], {}
    for f in el.findall("fields/field"):
        name, rename = text(f, "name"), text(f, "rename")
        if name:
            selected.append(rename or name)
            if rename and rename != name:
                renamed[name] = rename
    removed = _field_list(el, "fields", "remove")
    meta = [text(m, "name") for m in el.findall("fields/meta") if text(m, "name")]
    return {
        "fields": {"mode": "select", "names": selected, "removed": removed, "renamed": renamed, "complete": True},
        "details": {"selected": selected, "renamed": renamed, "removed": removed, "metadata_changed": meta},
    }


@step("Constant", "Add constants")
def constants(el):
    return {"fields": {"mode": "add", "names": _field_list(el, "fields", "field"), "complete": True}, "details": {}}


@step("Dummy", "Dummy (do nothing)")
def dummy(el):
    return {"fields": {"mode": "passthrough", "complete": True}, "details": {}}


@step("RowGenerator", "Generate rows")
def row_generator(el):
    return {"fields": {"mode": "source", "names": _field_list(el, "fields", "field"), "complete": True},
            "details": {"limit": text(el, "limit", "")}}


# --- scripting --------------------------------------------------------------------------------------

_JS_GET = re.compile(r"getVariable\s*\(\s*['\"]([^'\"]+)['\"]")
_JS_SET = re.compile(r"setVariable\s*\(\s*['\"]([^'\"]+)['\"]\s*,[^,]*,\s*['\"]([a-z])['\"]")
_JS_SCOPE = {"s": "system", "r": "root job", "p": "parent job", "g": "grandparent job"}


@step("ScriptValueMod", "Modified JavaScript value")
def javascript(el):
    scripts = [{"name": text(s, "jsScript_name"), "type": text(s, "jsScript_type", "0"),
                "script": (s.findtext("jsScript_script") or "")} for s in el.findall("jsScripts/jsScript")]
    body = "\n".join(s["script"] for s in scripts)
    added, renamed = [], {}
    for f in el.findall("fields/field"):
        name, rename = text(f, "name"), text(f, "rename")
        if flag(f, "replace"):
            if rename and rename != name:
                renamed[name] = rename
        elif rename or name:
            added.append(rename or name)
    sets = [{"name": m.group(1), "scope": _JS_SCOPE.get(m.group(2), m.group(2))} for m in _JS_SET.finditer(body)]
    return {
        "fields": {"mode": "add", "names": added, "renamed": renamed, "complete": True},
        "variables_read": sorted({m.group(1) for m in _JS_GET.finditer(body)}),
        "variables_set": sets,
        "details": {"scripts": scripts, "new_fields": added, "replaced_fields": renamed,
                    "compatibility_mode": flag(el, "compatible"), "lines": body.count("\n") + 1 if body else 0},
    }


# --- files ------------------------------------------------------------------------------------------

def _file_names(el: ET.Element) -> list[str]:
    names = []
    for f in el.findall("file"):
        for n in f.findall("name"):
            if n.text and n.text.strip():
                mask = ""
                masks = f.findall("filemask")
                if masks and masks[0].text:
                    mask = masks[0].text.strip()
                names.append(n.text.strip().rstrip("/") + ("/" + mask if mask else ""))
    return names


@step("TextFileInput", "Text file input")
def text_file_input(el):
    files = _file_names(el)
    fields = _field_list(el, "fields", "field")
    return {
        "reads": [{"kind": "file", "name": n} for n in files],
        "fields": {"mode": "source", "names": fields, "complete": bool(fields)},
        "details": {"files": files, "separator": text(el, "separator", ";"), "header": flag(el, "header"),
                    "format": text(el, "format", ""), "error_ignored": flag(el, "error_ignored"),
                    "accept_filenames_from": text(el, "accept_stepname") or None},
    }


@step("CsvInput", "CSV file input")
def csv_input(el):
    name = text(el, "filename")
    fields = _field_list(el, "fields", "field")
    return {
        "reads": [{"kind": "file", "name": name}] if name else [],
        "fields": {"mode": "source", "names": fields, "complete": bool(fields)},
        "details": {"file": name, "separator": text(el, "separator", ","), "header": flag(el, "header")},
    }


@step("TextFileOutput", "Text file output")
def text_file_output(el):
    f = el.find("file")
    base, ext = text(f, "name"), text(f, "extention") or text(f, "extension")
    name = f"{base}.{ext}" if base and ext else base
    fields = _field_list(el, "fields", "field")
    return {
        "writes": [{"kind": "file", "name": name}] if name else [],
        "fields": {"mode": "passthrough", "complete": True},
        "details": {"file": name, "separator": text(el, "separator", ";"), "header": flag(el, "header"),
                    "append": flag(el, "append"), "add_date": flag(f, "add_date"), "add_time": flag(f, "add_time"),
                    "split_every": text(f, "splitevery", "0"), "columns": fields},
    }


# --- variables --------------------------------------------------------------------------------------

_VAR = re.compile(r"\$\{([^}]+)\}|%%([^%]+)%%")


@step("GetVariable", "Get variables")
def get_variables(el):
    fields, reads = [], []
    for f in el.findall("fields/field"):
        name, var = text(f, "name"), text(f, "variable")
        if name:
            fields.append(name)
        for m in _VAR.finditer(var):
            reads.append(m.group(1) or m.group(2))
    return {
        "fields": {"mode": "add", "names": fields, "complete": True},
        "variables_read": sorted(set(reads)),
        "details": {"fields": [{"field": text(f, "name"), "variable": text(f, "variable")}
                               for f in el.findall("fields/field")]},
    }


_SCOPE = {"JVM": "system", "ROOT_JOB": "root job", "PARENT_JOB": "parent job", "GP_JOB": "grandparent job",
          "GRAND_PARENT_JOB": "grandparent job"}


@step("SetVariable", "Set variables")
def set_variables(el):
    sets = []
    for f in el.findall("fields/field"):
        var = text(f, "variable_name")
        if var:
            sets.append({"name": var, "scope": _SCOPE.get(text(f, "variable_type"), text(f, "variable_type").lower()),
                         "from_field": text(f, "field_name")})
    return {
        "fields": {"mode": "passthrough", "complete": True},
        "variables_set": [{"name": s["name"], "scope": s["scope"]} for s in sets],
        "details": {"variables": sets, "use_formatting": flag(el, "use_formatting")},
    }
