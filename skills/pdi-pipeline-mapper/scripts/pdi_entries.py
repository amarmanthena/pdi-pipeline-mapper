"""Job entry handlers, one small function per PDI job entry type.

Each handler reads one <entry> element and returns a dict with:

    details         handler specific facts
    call            {"kind": "job" | "transformation", "filename": ..., "method": ..., "parameters": [...],
                     "pass_all": bool, "repository": {...}} for entries that run another file
    connection, sql, reads, writes   for SQL and file entries, same shape as step handlers
    variables_set   [{"name": ..., "scope": ...}]

Unknown entry types are kept with their raw type and no details. Passwords are handled by the core.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Callable

import pdi_sql
from pdi_steps import flag, text

ENTRY_HANDLERS: dict[str, Callable[[ET.Element], dict]] = {}
ENTRY_LABELS: dict[str, str] = {}


def entry(type_id: str, label: str):
    def wrap(fn):
        ENTRY_HANDLERS[type_id] = fn
        ENTRY_LABELS[type_id] = label
        return fn
    return wrap


_SCHEDULE = {"0": "none", "1": "interval", "2": "daily", "3": "weekly", "4": "monthly"}
_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


@entry("SPECIAL", "Start")
def special(el):
    if flag(el, "dummy"):
        return {"details": {"dummy": True}}
    kind = _SCHEDULE.get(text(el, "schedulerType", "0"), "none")
    sched = {"type": kind, "repeat": flag(el, "repeat")}
    if kind == "interval":
        sched["every_seconds"] = text(el, "intervalSeconds", "0")
        sched["every_minutes"] = text(el, "intervalMinutes", "0")
    if kind in ("daily", "weekly", "monthly"):
        sched["at"] = f"{int(text(el, 'hour', '0') or 0):02d}:{int(text(el, 'minutes', '0') or 0):02d}"
    if kind == "weekly":
        day = text(el, "weekDay", "0")
        sched["day"] = _DAYS[int(day)] if day.isdigit() and int(day) < 7 else day
    if kind == "monthly":
        sched["day_of_month"] = text(el, "dayOfMonth", "1")
    return {"details": {"start": True, "schedule": sched}}


def _call(el, kind):
    params = [{"name": text(p, "name"), "value": text(p, "value"), "from_field": text(p, "stream_name")}
              for p in el.findall("parameters/parameter") if text(p, "name")]
    method = text(el, "specification_method", "filename")
    call = {"kind": kind, "filename": text(el, "filename"), "method": method, "parameters": params,
            "pass_all": flag(el, "parameters/pass_all_parameters") if el.find("parameters/pass_all_parameters")
            is not None else True}
    if method in ("rep_name", "rep_ref"):
        call["repository"] = {"name": text(el, "jobname" if kind == "job" else "transname"),
                              "directory": text(el, "directory"), "reference": text(el, "trans_object_id")
                              or text(el, "job_object_id") or None}
    details = {"run_each_row": flag(el, "exec_per_row"), "params_from_previous": flag(el, "params_from_previous"),
               "wait_for_finish": el.find("wait_until_finished") is None or flag(el, "wait_until_finished"),
               "run_configuration": text(el, "run_configuration") or None,
               "log_file": text(el, "logfile") if flag(el, "set_logfile") else None}
    return {"call": call, "details": details}


@entry("TRANS", "Transformation")
def trans(el):
    return _call(el, "transformation")


@entry("JOB", "Job")
def job(el):
    return _call(el, "job")


@entry("SQL", "SQL")
def sql_entry(el):
    conn = text(el, "connection")
    from_file = flag(el, "sqlfromfile")
    sql = "" if from_file else text(el, "sql")
    found = pdi_sql.tables(sql)
    out = {"connection": conn, "sql": sql,
           "reads": [{"kind": "table", "connection": conn, "name": n} for n in found["reads"]],
           "writes": [{"kind": "table", "connection": conn, "name": n} for n in found["writes"]],
           "details": {"variables_replaced": flag(el, "useVariableSubstitution"), "single_statement": flag(el, "sendOneStatement")}}
    if from_file:
        name = text(el, "sqlfilename")
        out["details"]["sql_file"] = name
        out["reads"].append({"kind": "file", "name": name})
    return out


_SET_SCOPE = {"JVM": "system", "CURRENT_JOB": "current job", "PARENT_JOB": "parent job", "ROOT_JOB": "root job"}


@entry("SET_VARIABLES", "Set variables")
def set_variables(el):
    sets = []
    for f in el.findall("fields/field"):
        name = text(f, "variable_name")
        if name:
            sets.append({"name": name, "value": text(f, "variable_value"),
                         "scope": _SET_SCOPE.get(text(f, "variable_type"), text(f, "variable_type").lower() or "current job")})
    details = {"variables": sets, "replace_variables": flag(el, "replacevars")}
    reads = []
    if text(el, "filename"):
        details["properties_file"] = text(el, "filename")
        reads.append({"kind": "file", "name": text(el, "filename")})
    return {"details": details, "reads": reads,
            "variables_set": [{"name": s["name"], "scope": s["scope"]} for s in sets]}


@entry("MAIL", "Mail")
def mail(el):
    return {"details": {"server": text(el, "server"), "port": text(el, "port"), "to": text(el, "destination"),
                        "cc": text(el, "destinationCc"), "subject": text(el, "subject"),
                        "authentication": flag(el, "use_auth"), "user": text(el, "auth_user"),
                        "secure": text(el, "secureconnectiontype") if flag(el, "use_secure_auth") else "none",
                        "attach_log": flag(el, "include_files")}}


@entry("SUCCESS", "Success")
def success(el):
    return {"details": {}}


@entry("ABORT", "Abort job")
def abort(el):
    return {"details": {"message": text(el, "message")}}


@entry("WRITE_TO_LOG", "Write to log")
def write_to_log(el):
    return {"details": {"level": text(el, "loglevel"), "subject": text(el, "logsubject"), "message": text(el, "logmessage")}}


@entry("EVAL", "JavaScript")
def evaluate(el):
    return {"details": {"script": el.findtext("script") or ""}}


@entry("SIMPLE_EVAL", "Simple evaluation")
def simple_eval(el):
    return {"details": {"source": text(el, "valuetype"), "field": text(el, "fieldname"),
                        "variable": text(el, "variablename"), "type": text(el, "fieldtype"),
                        "condition": text(el, "successcondition") or text(el, "successnumbercondition"),
                        "compare_to": text(el, "comparevalue")}}


@entry("FILE_EXISTS", "File exists")
def file_exists(el):
    name = text(el, "filename")
    return {"details": {"file": name}, "reads": [{"kind": "file", "name": name}] if name else []}


@entry("DELETE_FILE", "Delete file")
def delete_file(el):
    name = text(el, "filename")
    return {"details": {"file": name, "fail_if_missing": flag(el, "fail_if_file_not_exists")},
            "writes": [{"kind": "file", "name": name}] if name else []}


@entry("DELETE_FILES", "Delete files")
def delete_files(el):
    names = [n.text.strip() for n in el.findall("fields/field/name") if n.text]
    return {"details": {"files": names}, "writes": [{"kind": "file", "name": n} for n in names]}


def _transfer(el):
    return {"details": {"server": text(el, "servername"), "port": text(el, "serverport"), "user": text(el, "username"),
                        "remote_directory": text(el, "sftpdirectory") or text(el, "ftpdirectory"),
                        "local_directory": text(el, "targetdirectory"), "wildcard": text(el, "wildcard")}}


@entry("SFTP", "Get a file with SFTP")
def sftp(el):
    return _transfer(el)


@entry("SFTPPUT", "Put a file with SFTP")
def sftp_put(el):
    return _transfer(el)


@entry("FTP", "Get a file with FTP")
def ftp(el):
    return _transfer(el)


@entry("SHELL", "Shell")
def shell(el):
    script = el.findtext("script") or ""
    return {"details": {"file": text(el, "filename") or None, "inline_script": flag(el, "insertScript"),
                        "script": script if flag(el, "insertScript") else "", "work_directory": text(el, "work_directory")}}


@entry("HTTP", "HTTP")
def http(el):
    return {"details": {"url": text(el, "url"), "target_file": text(el, "targetfilename"),
                        "user": text(el, "username")}}
