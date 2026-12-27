# Job map: jb_weekly_promo

Mapped by pdi-pipeline-mapper 0.2.0 (schema 1.0).

| Jobs | Transformations | Job entries | Steps | Hops | Tables | Files | Variables | Errors | Warnings |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | 6 | 4 | 8 | 2 | 1 | 4 | 3 | 3 |

## What runs what

- **jb_weekly_promo** (job, `jobs/jb_weekly_promo.kjb`)
  - **tr_legacy_promo_load** (transformation, `transformations/tr_legacy_promo_load.ktr`)
  - Clean up expired promos: missing `transformations/tr_promo_cleanup.ktr`

## Issues

| Severity | Code | File | Where | What |
|---|---|---|---|---|
| error | MISSING_FILE | jobs/jb_weekly_promo.kjb | Clean up expired promos | entry Clean up expired promos runs transformations/tr_promo_cleanup.ktr, which does not exist |
| error | BROKEN_HOP | jobs/jb_weekly_promo.kjb | Load promo calendar | hop Load promo calendar -> Promo done points at Promo done, which is not an entry in this job |
| error | HARDCODED_PASSWORD | transformations/tr_legacy_promo_load.ktr | promo_db | connection promo_db: password is typed in plain text; use a variable set from kettle.properties or a secrets store |
| warning | VARIABLE_NEVER_SET | jobs/jb_weekly_promo.kjb | PARTNER_SFTP_PASSWORD | variable PARTNER_SFTP_PASSWORD is read but never set, declared or found in kettle.properties in the files mapped: jobs/jb_weekly_promo.kjb (entry Download coupon file) |
| warning | SELECT_STAR | transformations/tr_legacy_promo_load.ktr | Read active promos | step Read active promos runs SELECT *, so a new or dropped column in the source changes what flows downstream |
| warning | TABLE_OUTPUT_NO_ERROR_HANDLING | transformations/tr_legacy_promo_load.ktr | Write promo calendar | step Write promo calendar writes promo_calendar with no error handling, so one bad row stops the transformation |
| info | UNKNOWN_ENTRY | jobs/jb_weekly_promo.kjb | Check promo database | entry Check promo database has type CHECK_DB_CONNECTIONS: no handler for this entry type yet; it is listed with its hops only |
| info | UNKNOWN_STEP | transformations/tr_legacy_promo_load.ktr | Read promo workbook | step Read promo workbook has type ExcelInput: no handler for this step type yet; it is listed, and its fields and lineage are not traced |

## Jobs

### jb_weekly_promo

`jobs/jb_weekly_promo.kjb`: Monday promo refresh: partner coupon file, promo calendar and the weekly promo export.

```mermaid
flowchart LR
    e0(("START<br/>Start"))
    e1["Check promo database<br/>CHECK_DB_CONNECTIONS"]
    e2["Download coupon file<br/>Get a file with SFTP"]
    e3["Load promo calendar<br/>Transformation"]
    e4["Clean up expired promos<br/>Transformation"]
    e5["Success<br/>Success"]
    e0 --> e1
    e1 -->|ok| e2
    e2 -->|ok| e3
    e3 -->|ok| e4
    e4 -->|ok| e5
```

| Entry | Type | What it does | On failure |
|---|---|---|---|
| START | Start | schedule: weekly at 05:00 on Monday |  |
| Check promo database | CHECK_DB_CONNECTIONS |  |  |
| Download coupon file | Get a file with SFTP |  |  |
| Load promo calendar | Transformation | runs transformations/tr_legacy_promo_load.ktr (found) | Promo done |
| Clean up expired promos | Transformation | runs transformations/tr_promo_cleanup.ktr (missing) |  |
| Success | Success |  |  |

## Transformations

### tr_legacy_promo_load

`transformations/tr_legacy_promo_load.ktr`: Loads the marketing team's promo calendar workbook and exports this week's active promos.

Run by: jobs/jb_weekly_promo.kjb (Load promo calendar)

```mermaid
flowchart LR
    s0["Read promo workbook<br/>ExcelInput"]
    s1["Write promo calendar<br/>Table output"]
    s2["Read active promos<br/>Table input"]
    s3["Write weekly promos<br/>Text file output"]
    s0 --> s1
    s2 --> s3
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read promo workbook | ExcelInput (not traced) |  |  |  (incomplete) |  |
| Write promo calendar | Table output |  | promo_db:dbo.promo_calendar |  (incomplete) |  |
| Read active promos | Table input | promo_db:dbo.promotions |  |  (incomplete) |  |
| Write weekly promos | Text file output |  | file:${EXPORT_DIR}/promo/weekly_promos.csv |  (incomplete) |  |

**Read active promos** SQL:

```sql
SELECT * FROM dbo.promotions WHERE end_date >= GETDATE()
```

## Tables and files

| Object | Kind | Read by | Written by |
|---|---|---|---|
| file:${EXPORT_DIR}/promo/weekly_promos.csv | file |  | transformations/tr_legacy_promo_load.ktr / Write weekly promos |
| promo_db:dbo.promo_calendar | table |  | transformations/tr_legacy_promo_load.ktr / Write promo calendar |
| promo_db:dbo.promotions | table | transformations/tr_legacy_promo_load.ktr / Read active promos |  |

## Variables

| Variable | Comes from | Set or passed by | Read by |
|---|---|---|---|
| EXPORT_DIR | kettle.properties |  | transformations/tr_legacy_promo_load.ktr (step Write weekly promos) |
| Internal.Entry.Current.Directory | built in |  | jobs/jb_weekly_promo.kjb (entry Clean up expired promos); jobs/jb_weekly_promo.kjb (entry Load promo calendar) |
| PARTNER_SFTP_PASSWORD | missing |  | jobs/jb_weekly_promo.kjb (entry Download coupon file) |
| STAGE_DIR | kettle.properties |  | jobs/jb_weekly_promo.kjb (entry Download coupon file); transformations/tr_legacy_promo_load.ktr (step Read promo workbook) |

## Connections

Passwords are never shown. The column says where each one lives.

| File | Connection | Type | Host | Database | User | Password |
|---|---|---|---|---|---|---|
| transformations/tr_legacy_promo_load.ktr | promo_db | MSSQLNATIVE | promo-sql.larkspur.example | Promotions | promo_app | plain_text |

## Step and entry types not traced yet

| Kind | Type | Count | Files |
|---|---|---|---|
| entry | CHECK_DB_CONNECTIONS | 1 | jobs/jb_weekly_promo.kjb |
| step | ExcelInput | 1 | transformations/tr_legacy_promo_load.ktr |
