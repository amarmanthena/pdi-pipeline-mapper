"""Small SQL helpers: tables read and written, and the select list of a query.

This is a pattern match, not a SQL parser. It covers the statements PDI steps usually hold: SELECT with
joins and CTEs, INSERT, UPDATE, MERGE, DELETE, TRUNCATE and CREATE TABLE. Variables such as ${SCHEMA}
stay in table names, so a name that depends on a run-time value is still recognisable.
"""

from __future__ import annotations

import re

_PART = r'(?:\[[^\]]+\]|"[^"]+"|`[^`]+`|\$\{[^}]+\}|%%[^%]+%%|[A-Za-z_#@][\w$#@]*(?:\$\{[^}]+\}[\w$#@]*)*)'
IDENT = rf"{_PART}(?:\s*\.\s*{_PART})*"

_KEYWORDS = {
    "select", "where", "group", "order", "having", "union", "on", "using", "left", "right", "inner", "outer",
    "full", "cross", "join", "as", "with", "values", "set", "lateral", "unnest", "dual", "limit", "offset",
}


def strip_sql(sql: str) -> str:
    """Remove comments and the contents of string literals, keeping positions roughly the same."""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    return sql


def normalize(name: str) -> str:
    """Lowercase a table name and drop brackets, quotes and spaces around dots."""
    parts = re.split(r"\s*\.\s*", name.strip())
    out = []
    for part in parts:
        if part[:1] in '["`' and part[-1:] in ']"`':
            part = part[1:-1]
        out.append(part if part.startswith(("${", "%%")) else part.lower())
    return ".".join(out)


def _cte_names(sql: str) -> set[str]:
    names = set()
    for m in re.finditer(rf"(?:\bwith\b|,)\s*({_PART})\s*(?:\([^)]*\))?\s+as\s*\(", sql, re.I):
        names.add(normalize(m.group(1)))
    return names


def tables(sql: str | None) -> dict[str, list[str]]:
    """Return {"reads": [...], "writes": [...]} for a SQL text, each sorted and without duplicates."""
    if not sql:
        return {"reads": [], "writes": []}
    text = strip_sql(sql)
    writes: list[str] = []
    patterns = [
        rf"\binsert\s+(?:into\s+)?({IDENT})",
        rf"\bupdate\s+({IDENT})\s+set\b",
        rf"\bmerge\s+(?:into\s+)?({IDENT})",
        rf"\bdelete\s+(?:from\s+)?({IDENT})",
        rf"\btruncate\s+table\s+({IDENT})",
        rf"\bcreate\s+(?:or\s+replace\s+)?(?:temporary\s+|temp\s+)?table\s+(?:if\s+not\s+exists\s+)?({IDENT})",
        rf"\bdrop\s+table\s+(?:if\s+exists\s+)?({IDENT})",
    ]
    masked = text
    for pat in patterns:
        for m in re.finditer(pat, masked, re.I):
            writes.append(normalize(m.group(1)))
        masked = re.sub(pat, " ", masked, flags=re.I)
    reads: list[str] = []
    for m in re.finditer(r"\b(?:from|join|using)\s+", masked, re.I):
        rest = masked[m.end():]
        # FROM a, b, c: take a comma separated list of plain table references.
        while True:
            t = re.match(rf"({IDENT})(\s+(?:as\s+)?[A-Za-z_]\w*)?\s*", rest, re.I)
            if not t:
                break
            name = normalize(t.group(1))
            if name.split(".")[-1] not in _KEYWORDS:
                reads.append(name)
            rest = rest[t.end():]
            if not rest.startswith(","):
                break
            rest = rest[1:].lstrip()
    ctes = _cte_names(text)
    reads = [r for r in reads if r not in ctes and r not in writes]
    return {"reads": sorted(set(reads)), "writes": sorted(set(writes))}


def _split_top(text: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def select_fields(sql: str | None) -> dict:
    """Return {"fields": [...], "star": bool, "complete": bool} for the outer select list."""
    if not sql:
        return {"fields": [], "star": False, "complete": False}
    text = strip_sql(sql)
    # Skip a WITH clause: find the SELECT at depth 0 that is not inside a CTE body.
    depth, start = 0, None
    lowered = text.lower()
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and lowered.startswith("select", i) and (i == 0 or not lowered[i - 1].isalnum()):
            start = i + 6
            break
        i += 1
    if start is None:
        return {"fields": [], "star": False, "complete": False}
    depth, end = 0, len(text)
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and lowered.startswith("from", i) and not lowered[i - 1].isalnum() \
                and (i + 4 >= len(text) or not lowered[i + 4].isalnum()):
            end = i
            break
        i += 1
    body = re.sub(r"^\s*(?:distinct|all)\b|^\s*top\s+\d+", "", text[start:end], flags=re.I)
    fields, star, complete = [], False, True
    for item in _split_top(body):
        if item == "*" or item.endswith(".*"):
            star = True
            complete = False
            continue
        alias = re.search(r"\bas\s+(" + _PART + r")\s*$", item, re.I)
        if alias:
            fields.append(normalize(alias.group(1)).split(".")[-1])
            continue
        tail = re.search(r"[\s)](" + _PART + r")\s*$", item)
        if tail and not re.fullmatch(IDENT, item):
            fields.append(normalize(tail.group(1)).split(".")[-1])
            continue
        if re.fullmatch(IDENT, item):
            fields.append(normalize(item).split(".")[-1])
            continue
        fields.append(item)
        complete = False
    return {"fields": fields, "star": star, "complete": complete}
