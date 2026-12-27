"""Shared pieces of the PDI to ADF converter: names, ratings and how PDI variables become ADF expressions.

Nothing here knows about a particular step or entry type. The step and entry converters build on it.
"""

from __future__ import annotations

import re

VAR_REF = re.compile(r"\$\{([^}]+)\}|%%([^%]+)%%")

RATINGS = ("as_is", "review", "rewrite")
RATING_LABELS = {"as_is": "converts as is", "review": "needs review", "rewrite": "rewrite by hand"}
SIZES = {"S": 1.0, "M": 4.0, "L": 8.0, "XL": 16.0}
SIZE_ORDER = ("S", "M", "L", "XL")
DEFAULT_SIZE = {"as_is": "S", "review": "M", "rewrite": "L"}

# PDI variables that PDI itself sets. The run id ones map to the ADF run id; the folder ones only build file
# paths, which the converter resolves itself, so they drop out.
RUN_ID_VARS = {"Internal.Job.Batch.ID", "Internal.Transformation.Batch.ID", "Internal.Job.Run.ID"}
NAME_VARS = {"Internal.Job.Name", "Internal.Transformation.Name"}

ACTIVITY_FORBIDDEN = re.compile(r"[.+?/<>*%&:\\#'\"]")


# --- ratings ----------------------------------------------------------------------------------------

class Rating:
    """The verdict on one converted item: the worst rating seen, the largest size, and every reason."""

    def __init__(self):
        self.rating = "as_is"
        self.size = None
        self.reasons: list[str] = []
        self.todo: list[str] = []

    def note(self, rating: str, reason: str, todo: str = "", size: str | None = None) -> "Rating":
        if RATINGS.index(rating) > RATINGS.index(self.rating):
            self.rating = rating
        if size and (self.size is None or SIZE_ORDER.index(size) > SIZE_ORDER.index(self.size)):
            self.size = size
        if reason and reason not in self.reasons:
            self.reasons.append(reason)
        if todo and todo not in self.todo:
            self.todo.append(todo)
        return self

    def ok(self, reason: str) -> "Rating":
        return self.note("as_is", reason)

    def review(self, reason: str, todo: str = "", size: str | None = None) -> "Rating":
        return self.note("review", reason, todo, size)

    def rewrite(self, reason: str, todo: str = "", size: str | None = None) -> "Rating":
        return self.note("rewrite", reason, todo, size)

    def final_size(self) -> str:
        """A size a note gave wins over the rating's usual size."""
        return self.size or DEFAULT_SIZE[self.rating]


# --- names ------------------------------------------------------------------------------------------

def object_name(name: str, prefix: str = "") -> str:
    """A pipeline, data flow, dataset or linked service name: letters, digits and underscores, starting with a letter."""
    out = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_") or "unnamed"
    if not out[0].isalpha():
        out = "x_" + out
    return (prefix + out)[:120]


def stream_name(name: str, used: set[str]) -> str:
    """A data flow stream name in CamelCase: "Read staged sales" becomes ReadStagedSales."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    out = "".join(w[:1].upper() + w[1:] for w in words) or "Step"
    if not out[0].isalpha():
        out = "S" + out
    out = out[:60]
    base, n = out, 2
    while out in used:
        out = f"{base}{n}"
        n += 1
    used.add(out)
    return out


def activity_name(name: str, used: set[str]) -> str:
    """An activity name: up to 55 characters, none of the characters ADF refuses."""
    out = re.sub(r"\s+", " ", ACTIVITY_FORBIDDEN.sub(" ", name)).strip() or "Activity"
    out = out[:55].strip()
    base, n = out, 2
    while out in used:
        suffix = f" {n}"
        out = base[:55 - len(suffix)] + suffix
        n += 1
    used.add(out)
    return out


def param_name(var: str) -> str:
    """A PDI variable name as an ADF parameter or variable name."""
    out = re.sub(r"\W", "_", var)
    return out if out and not out[0].isdigit() else "v_" + out


def secret_name(name: str) -> str:
    """A Key Vault secret name: letters, digits and dashes."""
    return re.sub(r"-+", "-", re.sub(r"[^A-Za-z0-9-]", "-", name)).strip("-").upper() or "PDI-SECRET"


def column(name: str) -> str:
    """A column reference in data flow script."""
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "{" + name.replace("}", "") + "}"


def variables_in(text: str | None) -> list[str]:
    return [m.group(1) or m.group(2) for m in VAR_REF.finditer(text or "")]


def is_dir_var(name: str) -> bool:
    return name.startswith("Internal.") and name not in RUN_ID_VARS and name not in NAME_VARS


# --- pipeline scope ---------------------------------------------------------------------------------

class PipelineScope:
    """Where each PDI variable lives inside one ADF pipeline.

    Variables the pipeline sets itself are pipeline variables; kettle.properties values are factory global
    parameters; anything else becomes a pipeline parameter, which callers pass down.
    """

    def __init__(self, globals_: dict[str, str], declared: dict[str, str] | None = None):
        self.globals = globals_
        self.params: dict[str, dict] = {}
        self.variables: dict[str, str] = {}   # ADF name -> PDI name
        for name, default in (declared or {}).items():
            self.params[param_name(name)] = {"pdi": name, "default": default, "declared": True}
        self.used_globals: set[str] = set()

    def set_variable(self, var: str) -> str:
        n = param_name(var)
        self.variables[n] = var
        return n

    def ref(self, var: str) -> str | None:
        """The ADF expression (without the @) that reads a PDI variable here, or None for a folder variable."""
        if var in RUN_ID_VARS:
            return "pipeline().RunId"
        if var in NAME_VARS:
            return "pipeline().Pipeline"
        if is_dir_var(var):
            return None
        n = param_name(var)
        if n in self.variables:
            return f"variables('{n}')"
        if n in self.params:
            return f"pipeline().parameters.{n}"
        if var in self.globals:
            self.used_globals.add(n)
            return f"pipeline().globalParameters.{n}"
        self.params[n] = {"pdi": var, "default": "", "declared": False}
        return f"pipeline().parameters.{n}"

    def text(self, value: str | None):
        """PDI text with ${VARS} as an ADF value: plain text, or an expression object."""
        value = value or ""
        refs = list(VAR_REF.finditer(value))
        if not refs:
            return value
        whole = refs[0] if len(refs) == 1 and refs[0].span() == (0, len(value)) else None
        if whole:
            r = self.ref(whole.group(1) or whole.group(2))
            return {"value": "@" + r, "type": "Expression"} if r else ""
        out, last = [], 0
        for m in refs:
            out.append(value[last:m.start()])
            r = self.ref(m.group(1) or m.group(2))
            if r:
                out.append("@{" + r + "}")
            last = m.end()
        out.append(value[last:])
        s = "".join(out)
        if s.startswith("@") and not s.startswith("@{"):
            s = "@" + s
        return {"value": s, "type": "Expression"}

    def expr(self, value: str | None) -> str:
        """PDI text as an ADF expression string (always an expression, for places that need one)."""
        v = self.text(value)
        if isinstance(v, dict):
            return v["value"]
        return "@" + "'" + v.replace("'", "''") + "'" if v else "@''"


# --- data flow scope --------------------------------------------------------------------------------

class FlowScope:
    """PDI variables inside one data flow: each one becomes a data flow parameter that the pipeline passes."""

    def __init__(self):
        self.params: dict[str, str] = {}   # data flow parameter name -> PDI variable name

    def ref(self, var: str) -> str | None:
        if is_dir_var(var):
            return None
        n = param_name(var)
        self.params[n] = var
        return "$" + n

    def literal(self, s: str) -> str:
        return "'" + s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n") + "'"

    def text(self, value: str | None) -> str:
        """PDI text with ${VARS} as a data flow expression."""
        value = value or ""
        parts, last = [], 0
        for m in VAR_REF.finditer(value):
            if m.start() > last:
                parts.append(self.literal(value[last:m.start()]))
            r = self.ref(m.group(1) or m.group(2))
            if r:
                parts.append(r)
            last = m.end()
        if last < len(value) or not parts:
            parts.append(self.literal(value[last:]))
        return parts[0] if len(parts) == 1 else "concat(" + ", ".join(parts) + ")"

    def sql(self, sql: str | None) -> str:
        """SQL text as a data flow expression. Whitespace is folded unless a -- comment needs its line ends."""
        sql = (sql or "").strip()
        if "--" not in sql:
            sql = " ".join(sql.split())
        return self.text(sql)


def interpolated(value) -> str:
    """A value from PipelineScope.text as one string with @{...} parts, for building larger strings."""
    if not isinstance(value, dict):
        return value
    s = value["value"]
    if s.startswith("@@"):
        return s[1:]
    if s.startswith("@{") or not s.startswith("@"):
        return s
    return "@{" + s[1:] + "}"


def escape_outside(s: str, fn) -> str:
    """Apply fn to the literal parts of an interpolated string, leaving the @{...} parts alone."""
    return "".join(p if p.startswith("@{") else fn(p) for p in re.split(r"(@\{[^}]*\})", s))


def split_path(path: str) -> tuple[str, str]:
    """A PDI file path as (folder, file name)."""
    path = (path or "").replace("\\", "/")
    if "/" not in path:
        return "", path
    folder, _, name = path.rpartition("/")
    return folder, name


def glob_from_regex(regex: str) -> tuple[str, bool]:
    """A PDI wildcard (a Java regex) as an ADF wildcard. Returns (wildcard, exact)."""
    s = regex or "*"
    out = s.replace("\\.", "\u0000").replace(".*", "*").replace(".", "?").replace("\u0000", ".")
    exact = not re.search(r"[\[\]()|+{}^$\\]", out)
    return out, exact
