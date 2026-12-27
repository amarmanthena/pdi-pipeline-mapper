# Migration plan schema (`migration-plan.json`, `schema_version` 1.0)

The plan is the one model the Markdown, CSV and HTML outputs read. The ADF JSON itself is written under `adf/`.

| Field | What it holds |
|---|---|
| `schema_version` | `"1.0"`; bumped when a field changes meaning |
| `tool` | `name` (`pdi-to-adf`) and `version` |
| `source` | `base` folder of the estate, `mapper_schema_version`, and the number of `jobs` and `transformations` |
| `options` | `factory`, `lake_url`, `key_vault_url`, `container`, `time_zone`, `start_time` as used |
| `hours_per_size` | hours for each size: `S`, `M`, `L`, `XL` |
| `summary` | `items`, `steps_and_entries`, `by_rating` and `steps_and_entries_by_rating` (counts per rating), `hours`, `hours_by_rating`, `adf_files` (files written per ADF folder), `checks` (failed self checks) |
| `files` | one entry per PDI file: `path`, `kind`, `name`, `adf_kind` (`pipeline` or `dataflow`, null when not converted), `adf_name`, `rating` (the worst of its items), `hours`, `items` (item ids) |
| `setup` | item ids for work the factory needs once: linked services, Key Vault, the lake, the self-hosted runtime, the alert Logic App |
| `items` | the backlog, below |
| `variables` | one entry per PDI variable: `name`, `source` (as the mapper found it), `never_set`, and `adf`: where it lives now (a global parameter, a Key Vault secret, a parameter or variable of named pipelines and data flows, the run id, or not needed) |
| `written` | every file written under `adf/`, relative to it |
| `checks` | `{severity, message}` for each reference the converter's self check found broken; empty when the factory is consistent |

## Items

| Field | What it holds |
|---|---|
| `id` | `001`, `002`, ... in file order |
| `file` | the PDI file, or null for setup and connections |
| `kind` | `step`, `entry`, `connection`, `test` (a parity test per pipeline and data flow), `setup` or `file` (a file PDI could not read) |
| `name`, `pdi_type`, `pdi_label` | the step, entry or connection as PDI names it |
| `adf` | what it became, in words: `sink WriteDimStore (dw.dim_store)`, `Execute Data Flow tr_load_pos_sales`, `placeholder Fail activity`, `nothing (passes through)` |
| `rating` | `as_is` (converts as is: check and test), `review` (converted, with something to check or decide), `rewrite` (no equivalent: a placeholder holds its place) |
| `size`, `hours` | the size (`S` for as is, `M` for review, `L` for rewrite, unless a reason sets another, such as `XL` for a long script) and its hours |
| `reasons` | why it got its rating, one sentence each |
| `todo` | what to do about it |
