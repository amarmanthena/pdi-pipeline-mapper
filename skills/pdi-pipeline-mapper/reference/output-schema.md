# Output schema (schema_version 1.0)

`pdi_map.py --format json` prints this model. The Markdown and HTML outputs are built from it and nothing else.
Paths are relative to the common folder of everything mapped, with forward slashes. Lists keep file order;
dictionaries are sorted by key, so the same input always gives the same output.

## Top level

| Field | What it holds |
|---|---|
| `schema_version` | version of this layout; changes when a field is renamed or removed |
| `tool` | `{name, version}` of the mapper |
| `base` | name of the folder paths are relative to |
| `roots` | files to start from: the files given, or for a folder, the files nothing else runs (jobs first) |
| `summary` | counts: `jobs`, `transformations`, `entries`, `steps`, `hops`, `connections`, `tables`, `files_read_or_written`, `variables`, `missing_files`, `unknown_step_types`, and `issues` by severity |
| `files` | one entry per job or transformation, keyed by path (below) |
| `objects` | tables and files, keyed `connection:schema.table` or `file:path` (below) |
| `variables` | every variable and parameter by name (below) |
| `properties` | variables read from `kettle.properties`; secret-looking names show `***` |
| `unknown_types` | `[{kind: step or entry, type, count, files}]` for types with no handler |
| `issues` | `[{severity, code, file, where, where_kind, message}]`, errors first |

## A file

Both kinds: `kind` (`job` or `transformation`), `path`, `name`, `description`, `parameters`
(`[{name, default, description}]`), `connections`, `hops`, `calls`, `called_by` (`[{file, entry}]`),
`parse_error` (null, or why the file could not be read) and `issue_count` (`{error, warning, info}`).

A connection: `name`, `type`, `access`, `host`, `database`, `port`, `username`, `variables_read`, and `password`:
`{present, kind}`, where `kind` is `none`, `variable` (with `variables`), `plain_text` or `obfuscated`. The value
itself is never in the model.

A call (jobs only): `entry`, `kind` (`job` or `transformation`), `filename` (as written), `method`, `path`
(resolved, or null), `status` (`found`, `missing`, `unresolved`, `empty` or `repository`), `parameters`
(`[{name, value, from_field}]`), `pass_all` and, for repository references, `repository`.

### Job entries (`entries`)

`name`, `type` (the PDI type id, such as `TRANS`), `label`, `known` (a handler read it), `description`, `copies`,
`start`, `parallel`, `connection`, `sql`, `reads`, `writes`, `details` (what the handler read), `call` (path of the
file it runs), `on_failure` (entries a failure hop leads to, for Job and Transformation entries), `variables_read`,
`variables_set` (`[{name, scope}]`), `secrets` (`[{field, present, kind}]`) and `gui` (`{x, y}` from Spoon).

Job hops: `from`, `to`, `enabled`, `condition` (`success`, `failure` or `unconditional`) and `broken`.

### Transformation steps (`steps`)

`name`, `type` (such as `TableInput`), `label`, `known`, `description`, `copies`, `distribute`, `connection`,
`sql`, `reads`, `writes`, `fields_in`, `fields_out`, `fields_lookup` (Stream lookup's lookup stream),
`fields_complete`, `details`, `targets` (`{true, false}` for Filter rows, `{lookup}`, `{left, right}`),
`variables_read`, `variables_set`, `secrets`, `error_handling` (`{target, enabled, error_fields, max_errors}` or
null), `gui`, and `handler_error` when a handler failed on the step.

Transformation hops: `from`, `to`, `enabled`, `error` (an error hop), `label` (`true` or `false` for a filter
target) and `broken`.

`reads` and `writes` entries: `{kind: table, connection, name, key}` or `{kind: file, name, key}`. Table names are
lowercased; `${VARIABLES}` are kept as written.

## Objects

`key`, `kind` (`table` or `file`), `name`, `connection`, `database` (`{type, host, database}` of the first
connection with that name), `read_by` and `written_by` (`[{file, step or entry, type}]`).

## Variables

`name`, `source` (`kettle.properties`, `parameter`, `set`, `built in` or `missing`), `property`, `declared_in`
(`[{file, default}]`), `set_by` (`[{file, where, scope}]`), `passed_by` (`[{file, where, to}]`) and `read_by`
(`[{file, where}]`).

## Issue codes

| Code | Severity |
|---|---|
| `BROKEN_HOP`, `MISSING_FILE`, `HARDCODED_PASSWORD`, `CALL_CYCLE`, `NO_START`, `PARSE_ERROR` | error |
| `VARIABLE_NEVER_SET`, `UNUSED_VARIABLE`, `SELECT_STAR`, `TABLE_OUTPUT_NO_ERROR_HANDLING`, `UNREACHABLE_ENTRY`, `PARAMETER_NOT_DECLARED`, `UNRESOLVED_FILE`, `ORPHAN_STEP` | warning |
| `UNUSED_PARAMETER`, `DISABLED_HOP`, `UNKNOWN_STEP`, `UNKNOWN_ENTRY`, `REPOSITORY_REFERENCE` | info |
