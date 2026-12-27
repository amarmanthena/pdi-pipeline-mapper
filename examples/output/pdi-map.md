# PDI estate map: invented Larkspur Retail

Mapped by pdi-pipeline-mapper 0.1.0 (schema 1.0).

| Jobs | Transformations | Job entries | Steps | Hops | Tables | Files | Variables | Errors | Warnings |
|---|---|---|---|---|---|---|---|---|---|
| 3 | 6 | 23 | 33 | 47 | 10 | 7 | 18 | 7 | 10 |

## What runs what

- **jb_nightly_master** (job, `jobs/jb_nightly_master.kjb`)
  - **jb_load_stores** (job, `jobs/jb_load_stores.kjb`)
    - **tr_load_pos_sales** (transformation, `transformations/tr_load_pos_sales.ktr`)
    - **tr_load_store_master** (transformation, `transformations/tr_load_store_master.ktr`)
  - **tr_build_dim_product** (transformation, `transformations/tr_build_dim_product.ktr`)
  - **tr_build_fact_sales** (transformation, `transformations/tr_build_fact_sales.ktr`)
  - **tr_export_finance** (transformation, `transformations/tr_export_finance.ktr`)
- **jb_weekly_promo** (job, `jobs/jb_weekly_promo.kjb`)
  - **tr_legacy_promo_load** (transformation, `transformations/tr_legacy_promo_load.ktr`)
  - Clean up expired promos: missing `transformations/tr_promo_cleanup.ktr`

## Issues

| Severity | Code | File | Where | What |
|---|---|---|---|---|
| error | HARDCODED_PASSWORD | jobs/jb_nightly_master.kjb | Mail data ops | entry Mail data ops: auth_password is typed in plain text |
| error | MISSING_FILE | jobs/jb_weekly_promo.kjb | Clean up expired promos | entry Clean up expired promos runs transformations/tr_promo_cleanup.ktr, which does not exist |
| error | BROKEN_HOP | jobs/jb_weekly_promo.kjb | Load promo calendar | hop Load promo calendar -> Promo done points at Promo done, which is not an entry in this job |
| error | HARDCODED_PASSWORD | transformations/tr_build_dim_product.ktr | Clean SKU and image URL | step Clean SKU and image URL: a secret is typed into its script (apiKey) |
| error | BROKEN_HOP | transformations/tr_build_fact_sales.ktr | Sort by store | hop Sort by store -> Join stores points at Sort by store, which is not a step in this transformation |
| error | HARDCODED_PASSWORD | transformations/tr_legacy_promo_load.ktr | promo_db | connection promo_db: password is typed in plain text; use a variable set from kettle.properties or a secrets store |
| error | HARDCODED_PASSWORD | transformations/tr_load_store_master.ktr | store_ops | connection store_ops: password is stored Kettle-obfuscated, which anyone can reverse; use a variable set from kettle.properties or a secrets store |
| warning | PARAMETER_NOT_DECLARED | jobs/jb_nightly_master.kjb | Export finance file | entry Export finance file passes parameter FILE_PREFIX, which transformations/tr_export_finance.ktr does not declare, so the value is dropped |
| warning | UNUSED_VARIABLE | jobs/jb_nightly_master.kjb | RUN_LABEL | variable RUN_LABEL is set but nothing reads it: jobs/jb_nightly_master.kjb (entry Set load variables) |
| warning | UNREACHABLE_ENTRY | jobs/jb_nightly_master.kjb | Rebuild store cube | entry Rebuild store cube cannot be reached from START, so it never runs |
| warning | VARIABLE_NEVER_SET | jobs/jb_weekly_promo.kjb | PARTNER_SFTP_PASSWORD | variable PARTNER_SFTP_PASSWORD is read but never set, declared or found in kettle.properties in the files mapped: jobs/jb_weekly_promo.kjb (entry Download coupon file) |
| warning | UNUSED_VARIABLE | transformations/tr_build_dim_product.ktr | PRODUCT_COUNT | variable PRODUCT_COUNT is set but nothing reads it: transformations/tr_build_dim_product.ktr (step Clean SKU and image URL) |
| warning | VARIABLE_NEVER_SET | transformations/tr_build_fact_sales.ktr | REGION_CODE | variable REGION_CODE is read but never set, declared or found in kettle.properties in the files mapped: transformations/tr_build_fact_sales.ktr (step Read staged sales) |
| warning | SELECT_STAR | transformations/tr_legacy_promo_load.ktr | Read active promos | step Read active promos runs SELECT *, so a new or dropped column in the source changes what flows downstream |
| warning | TABLE_OUTPUT_NO_ERROR_HANDLING | transformations/tr_legacy_promo_load.ktr | Write promo calendar | step Write promo calendar writes promo_calendar with no error handling, so one bad row stops the transformation |
| warning | SELECT_STAR | transformations/tr_load_store_master.ktr | Read stores | step Read stores runs SELECT *, so a new or dropped column in the source changes what flows downstream |
| warning | TABLE_OUTPUT_NO_ERROR_HANDLING | transformations/tr_load_store_master.ktr | Write dim_store | step Write dim_store writes dim_store with no error handling, so one bad row stops the transformation |
| info | UNKNOWN_ENTRY | jobs/jb_weekly_promo.kjb | Check promo database | entry Check promo database has type CHECK_DB_CONNECTIONS: no handler for this entry type yet; it is listed with its hops only |
| info | UNKNOWN_STEP | transformations/tr_legacy_promo_load.ktr | Read promo workbook | step Read promo workbook has type ExcelInput: no handler for this step type yet; it is listed, and its fields and lineage are not traced |

## Jobs

### jb_load_stores

`jobs/jb_load_stores.kjb`: Checks that the stores uploaded their POS files, then loads sales and the store list.

Parameters: `LOAD_DATE`

Run by: jobs/jb_nightly_master.kjb (Load store data)

```mermaid
flowchart LR
    e0(("START<br/>Start"))
    e1["POS file arrived?<br/>File exists"]
    e2["Load POS sales<br/>Transformation"]
    e3["Load store master<br/>Transformation"]
    e4["Stop: no POS file<br/>Abort job"]
    e0 --> e1
    e1 -->|ok| e2
    e2 -->|ok| e3
    e1 -.->|fail| e4
```

| Entry | Type | What it does | On failure |
|---|---|---|---|
| START | Start | schedule: none |  |
| POS file arrived? | File exists |  | Stop: no POS file |
| Load POS sales | Transformation | runs transformations/tr_load_pos_sales.ktr (found) |  |
| Load store master | Transformation | runs transformations/tr_load_store_master.ktr (found) |  |
| Stop: no POS file | Abort job |  |  |

### jb_nightly_master

`jobs/jb_nightly_master.kjb`: Nightly store sales load: stores, products, daily facts and the finance export.

Parameters: `LOAD_DATE`

```mermaid
flowchart LR
    e0(("START<br/>Start"))
    e1["Set load variables<br/>Set variables"]
    e2["Load store data<br/>Job"]
    e3["Build product dimension<br/>Transformation"]
    e4["Build daily sales facts<br/>Transformation"]
    e5["Export finance file<br/>Transformation"]
    e6["Log the load<br/>SQL"]
    e7["Success<br/>Success"]
    e8["Write failure to log<br/>Write to log"]
    e9["Mail data ops<br/>Mail"]
    e10["Abort<br/>Abort job"]
    e11["Rebuild store cube<br/>Shell"]
    e0 --> e1
    e1 -->|ok| e2
    e2 -->|ok| e3
    e3 -->|ok| e4
    e4 -->|ok| e5
    e5 -->|ok| e6
    e6 -->|ok| e7
    e2 -.->|fail| e8
    e3 -.->|fail| e8
    e4 -.->|fail| e8
    e8 --> e9
    e9 --> e10
```

| Entry | Type | What it does | On failure |
|---|---|---|---|
| START | Start | schedule: daily at 02:30 |  |
| Set load variables | Set variables |  |  |
| Load store data | Job | runs jobs/jb_load_stores.kjb (found) | Write failure to log |
| Build product dimension | Transformation | runs transformations/tr_build_dim_product.ktr (found) | Write failure to log |
| Build daily sales facts | Transformation | runs transformations/tr_build_fact_sales.ktr (found) | Write failure to log |
| Export finance file | Transformation | runs transformations/tr_export_finance.ktr (found) |  |
| Log the load | SQL | SQL: INSERT INTO etl.load_log (job_name, load_date, exported_through, status) VALUES  |  |
| Success | Success |  |  |
| Write failure to log | Write to log |  |  |
| Mail data ops | Mail |  |  |
| Abort | Abort job |  |  |
| Rebuild store cube | Shell |  |  |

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

### tr_build_dim_product

`transformations/tr_build_dim_product.ktr`: Builds the product dimension from ERP items and warehouse categories.

Run by: jobs/jb_nightly_master.kjb (Build product dimension)

```mermaid
flowchart LR
    s0["Read ERP items<br/>Table input"]
    s1["Look up category<br/>Database lookup"]
    s2["Clean SKU and image URL<br/>Modified JavaScript value"]
    s3["Sort by SKU<br/>Sort rows"]
    s4["Write dim_product<br/>Table output"]
    s5["Write product errors<br/>Text file output"]
    s0 --> s1
    s1 --> s2
    s2 --> s3
    s3 --> s4
    s4 -.->|error| s5
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read ERP items | Table input | erp:erp.items |  | item_id, sku, product_name, category_code, list_price |  |
| Look up category | Database lookup | larkspur_dw:dw.dim_category |  | item_id, sku, product_name, category_code, list_price, category_key, category_name |  |
| Clean SKU and image URL | Modified JavaScript value |  |  | item_id, sku, product_name, category_code, list_price, category_key, category_name, sku_clean, image_url |  |
| Sort by SKU | Sort rows |  |  | item_id, sku, product_name, category_code, list_price, category_key, category_name, sku_clean, image_url |  |
| Write dim_product | Table output |  | larkspur_dw:dw.dim_product | item_id, sku, product_name, category_code, list_price, category_key, category_name, sku_clean, image_url | Write product errors |
| Write product errors | Text file output |  | file:${STAGE_DIR}/errors/dim_product_errors.csv | item_id, sku, product_name, category_code, list_price, category_key, category_name, sku_clean, image_url, error_count, error_description, error_fields, error_code |  |

**Read ERP items** SQL:

```sql
SELECT i.item_id, i.sku, i.description AS product_name, i.category_code, i.list_price
FROM erp.items i
WHERE i.status = 'A'
```

### tr_build_fact_sales

`transformations/tr_build_fact_sales.ktr`: Rolls the day's staged POS lines up to one row per store, product and day.

Parameters: `LOAD_DATE`

Run by: jobs/jb_nightly_master.kjb (Build daily sales facts)

```mermaid
flowchart LR
    s0["Read staged sales<br/>Table input"]
    s1["Sort sales by store<br/>Sort rows"]
    s2["Read stores<br/>Table input"]
    s3["Join stores<br/>Merge join"]
    s4["Read products<br/>Table input"]
    s5["Look up product key<br/>Stream lookup"]
    s6["Daily totals<br/>Group by"]
    s7["Clear the day<br/>Execute SQL script"]
    s8["Write fact_sales_daily<br/>Table output"]
    s9["Write fact errors<br/>Text file output"]
    s0 --> s1
    s2 --> s3
    s3 --> s5
    s4 --> s5
    s5 --> s6
    s6 --> s8
    s8 -.->|error| s9
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read staged sales | Table input | larkspur_dw:dw.dim_store, larkspur_dw:stg.pos_sales |  | store_id, sku, qty, line_total, sale_date |  |
| Sort sales by store | Sort rows |  |  | store_id, sku, qty, line_total, sale_date |  |
| Read stores | Table input | larkspur_dw:dw.dim_store |  | store_id, store_key, region_code |  |
| Join stores | Merge join |  |  | store_id, store_key, region_code |  |
| Read products | Table input | larkspur_dw:dw.dim_product |  | product_key, sku |  |
| Look up product key | Stream lookup |  |  | store_id, store_key, region_code, product_key |  |
| Daily totals | Group by |  |  | store_key, product_key, sale_date, units, revenue, line_count |  |
| Clear the day | Execute SQL script |  | larkspur_dw:dw.fact_sales_daily |  |  |
| Write fact_sales_daily | Table output |  | larkspur_dw:dw.fact_sales_daily | store_key, product_key, sale_date, units, revenue, line_count | Write fact errors |
| Write fact errors | Text file output |  | file:${STAGE_DIR}/errors/fact_sales_errors_${LOAD_DATE}.csv | store_key, product_key, sale_date, units, revenue, line_count, error_count, error_description, error_fields, error_code |  |

**Read staged sales** SQL:

```sql
SELECT store_id, sku, qty, line_total, CAST(sold_at AS date) AS sale_date
FROM stg.pos_sales
WHERE CAST(sold_at AS date) = '${LOAD_DATE}'
  AND store_id IN (SELECT store_id FROM dw.dim_store WHERE region_code = '${REGION_CODE}')
ORDER BY store_id
```

**Read stores** SQL:

```sql
SELECT store_id, store_key, region_code FROM dw.dim_store ORDER BY store_id
```

**Read products** SQL:

```sql
SELECT product_key, sku_clean AS sku FROM dw.dim_product
```

**Clear the day** SQL:

```sql
DELETE FROM dw.fact_sales_daily WHERE sale_date = '${LOAD_DATE}'
```

### tr_export_finance

`transformations/tr_export_finance.ktr`: Writes the day's sales by store to the finance team's export folder.

Parameters: `LOAD_DATE`

Run by: jobs/jb_nightly_master.kjb (Export finance file)

```mermaid
flowchart LR
    s0["Read daily sales<br/>Table input"]
    s1["Remember export date<br/>Set variables"]
    s2["Write finance file<br/>Text file output"]
    s0 --> s1
    s1 --> s2
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read daily sales | Table input | larkspur_dw:dw.dim_store, larkspur_dw:dw.fact_sales_daily |  | sale_date, store_name, revenue, units |  |
| Remember export date | Set variables |  |  | sale_date, store_name, revenue, units |  |
| Write finance file | Text file output |  | file:${EXPORT_DIR}/finance/daily_sales_${LOAD_DATE}.csv | sale_date, store_name, revenue, units |  |

**Read daily sales** SQL:

```sql
SELECT f.sale_date, s.store_name, SUM(f.revenue) AS revenue, SUM(f.units) AS units
FROM dw.fact_sales_daily f
JOIN dw.dim_store s ON s.store_key = f.store_key
WHERE f.sale_date = '${LOAD_DATE}'
GROUP BY f.sale_date, s.store_name
```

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

### tr_load_pos_sales

`transformations/tr_load_pos_sales.ktr`: Reads the day's POS sales file from the store upload folder into staging.

Parameters: `LOAD_DATE`

Run by: jobs/jb_load_stores.kjb (Load POS sales)

```mermaid
flowchart LR
    s0["Read POS sales file<br/>Text file input"]
    s1["Get batch id<br/>Get variables"]
    s2["Line total<br/>Calculator"]
    s3["Quantity above zero?<br/>Filter rows"]
    s4["Write pos_sales<br/>Table output"]
    s5["Write rejected lines<br/>Text file output"]
    s6["Write load errors<br/>Text file output"]
    s0 --> s1
    s1 --> s2
    s2 --> s3
    s3 -->|true| s4
    s3 -->|false| s5
    s4 -.->|error| s6
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read POS sales file | Text file input | file:${STAGE_DIR}/pos/sales_${LOAD_DATE}.csv |  | store_id, register_id, sku, qty, unit_price, sold_at |  |
| Get batch id | Get variables |  |  | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date |  |
| Line total | Calculator |  |  | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date, line_total |  |
| Quantity above zero? | Filter rows |  |  | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date, line_total |  |
| Write pos_sales | Table output |  | larkspur_dw:stg.pos_sales | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date, line_total | Write load errors |
| Write rejected lines | Text file output |  | file:${STAGE_DIR}/rejects/pos_rejects_${LOAD_DATE}.csv | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date, line_total |  |
| Write load errors | Text file output |  | file:${STAGE_DIR}/errors/pos_sales_errors_${LOAD_DATE}.csv | store_id, register_id, sku, qty, unit_price, sold_at, batch_id, load_date, line_total, error_count, error_description, error_fields, error_code |  |

### tr_load_store_master

`transformations/tr_load_store_master.ktr`: Copies the store list from the store operations database into the warehouse.

Run by: jobs/jb_load_stores.kjb (Load store master)

```mermaid
flowchart LR
    s0["Read stores<br/>Table input"]
    s1["Pick store columns<br/>Select values"]
    s2["Write dim_store<br/>Table output"]
    s0 --> s1
    s1 --> s2
```

| Step | Type | Reads | Writes | Fields out | Errors to |
|---|---|---|---|---|---|
| Read stores | Table input | store_ops:stores |  |  (incomplete) |  |
| Pick store columns | Select values |  |  | store_id, store_name, region_code, opened_on (incomplete) |  |
| Write dim_store | Table output |  | larkspur_dw:dw.dim_store | store_id, store_name, region_code, opened_on (incomplete) |  |

**Read stores** SQL:

```sql
SELECT * FROM stores WHERE active = 1
```

## Tables and files

| Object | Kind | Read by | Written by |
|---|---|---|---|
| erp:erp.items | table | transformations/tr_build_dim_product.ktr / Read ERP items |  |
| file:${EXPORT_DIR}/finance/daily_sales_${LOAD_DATE}.csv | file |  | transformations/tr_export_finance.ktr / Write finance file |
| file:${EXPORT_DIR}/promo/weekly_promos.csv | file |  | transformations/tr_legacy_promo_load.ktr / Write weekly promos |
| file:${STAGE_DIR}/errors/dim_product_errors.csv | file |  | transformations/tr_build_dim_product.ktr / Write product errors |
| file:${STAGE_DIR}/errors/fact_sales_errors_${LOAD_DATE}.csv | file |  | transformations/tr_build_fact_sales.ktr / Write fact errors |
| file:${STAGE_DIR}/errors/pos_sales_errors_${LOAD_DATE}.csv | file |  | transformations/tr_load_pos_sales.ktr / Write load errors |
| file:${STAGE_DIR}/pos/sales_${LOAD_DATE}.csv | file | jobs/jb_load_stores.kjb / POS file arrived?; transformations/tr_load_pos_sales.ktr / Read POS sales file |  |
| file:${STAGE_DIR}/rejects/pos_rejects_${LOAD_DATE}.csv | file |  | transformations/tr_load_pos_sales.ktr / Write rejected lines |
| larkspur_dw:dw.dim_category | table | transformations/tr_build_dim_product.ktr / Look up category |  |
| larkspur_dw:dw.dim_product | table | transformations/tr_build_fact_sales.ktr / Read products | transformations/tr_build_dim_product.ktr / Write dim_product |
| larkspur_dw:dw.dim_store | table | transformations/tr_build_fact_sales.ktr / Read staged sales; transformations/tr_build_fact_sales.ktr / Read stores; transformations/tr_export_finance.ktr / Read daily sales | transformations/tr_load_store_master.ktr / Write dim_store |
| larkspur_dw:dw.fact_sales_daily | table | transformations/tr_export_finance.ktr / Read daily sales | transformations/tr_build_fact_sales.ktr / Clear the day; transformations/tr_build_fact_sales.ktr / Write fact_sales_daily |
| larkspur_dw:etl.load_log | table |  | jobs/jb_nightly_master.kjb / Log the load |
| larkspur_dw:stg.pos_sales | table | transformations/tr_build_fact_sales.ktr / Read staged sales | transformations/tr_load_pos_sales.ktr / Write pos_sales |
| promo_db:dbo.promo_calendar | table |  | transformations/tr_legacy_promo_load.ktr / Write promo calendar |
| promo_db:dbo.promotions | table | transformations/tr_legacy_promo_load.ktr / Read active promos |  |
| store_ops:stores | table | transformations/tr_load_store_master.ktr / Read stores |  |

## Variables

| Variable | Comes from | Set or passed by | Read by |
|---|---|---|---|
| ALERT_TO | kettle.properties |  | jobs/jb_nightly_master.kjb (entry Mail data ops) |
| BATCH_ID | set | jobs/jb_nightly_master.kjb (entry Set load variables) | transformations/tr_load_pos_sales.ktr (step Get batch id) |
| DW_HOST | kettle.properties |  | jobs/jb_nightly_master.kjb (connection larkspur_dw); transformations/tr_build_dim_product.ktr (connection larkspur_dw); transformations/tr_build_fact_sales.ktr (connection larkspur_dw); transformations/tr_export_finance.ktr (connection larkspur_dw); transformations/tr_load_pos_sales.ktr (connection larkspur_dw); transformations/tr_load_store_master.ktr (connection larkspur_dw) |
| DW_PASSWORD | kettle.properties |  | jobs/jb_nightly_master.kjb (connection larkspur_dw); transformations/tr_build_dim_product.ktr (connection larkspur_dw); transformations/tr_build_fact_sales.ktr (connection larkspur_dw); transformations/tr_export_finance.ktr (connection larkspur_dw); transformations/tr_load_pos_sales.ktr (connection larkspur_dw); transformations/tr_load_store_master.ktr (connection larkspur_dw) |
| ERP_HOST | kettle.properties |  | transformations/tr_build_dim_product.ktr (connection erp) |
| ERP_PASSWORD | kettle.properties |  | transformations/tr_build_dim_product.ktr (connection erp) |
| EXPORT_DIR | kettle.properties |  | transformations/tr_export_finance.ktr (step Write finance file); transformations/tr_legacy_promo_load.ktr (step Write weekly promos) |
| EXPORT_LAST_DATE | set | transformations/tr_export_finance.ktr (step Remember export date) | jobs/jb_nightly_master.kjb (entry Log the load) |
| FILE_PREFIX | set | jobs/jb_nightly_master.kjb (entry Export finance file) |  |
| Internal.Entry.Current.Directory | built in |  | jobs/jb_load_stores.kjb (entry Load POS sales); jobs/jb_load_stores.kjb (entry Load store master); jobs/jb_nightly_master.kjb (entry Build daily sales facts); jobs/jb_nightly_master.kjb (entry Build product dimension); jobs/jb_nightly_master.kjb (entry Export finance file); jobs/jb_nightly_master.kjb (entry Load store data); jobs/jb_weekly_promo.kjb (entry Clean up expired promos); jobs/jb_weekly_promo.kjb (entry Load promo calendar) |
| Internal.Job.Batch.ID | built in |  | jobs/jb_nightly_master.kjb (entry Set load variables) |
| LOAD_DATE | parameter | jobs/jb_load_stores.kjb (entry Load POS sales); jobs/jb_nightly_master.kjb (entry Build daily sales facts); jobs/jb_nightly_master.kjb (entry Export finance file); jobs/jb_nightly_master.kjb (entry Load store data) | jobs/jb_load_stores.kjb (entry Load POS sales); jobs/jb_load_stores.kjb (entry POS file arrived?); jobs/jb_load_stores.kjb (entry Stop: no POS file); jobs/jb_nightly_master.kjb (entry Build daily sales facts); jobs/jb_nightly_master.kjb (entry Export finance file); jobs/jb_nightly_master.kjb (entry Load store data); jobs/jb_nightly_master.kjb (entry Log the load); jobs/jb_nightly_master.kjb (entry Mail data ops); jobs/jb_nightly_master.kjb (entry Set load variables); jobs/jb_nightly_master.kjb (entry Write failure to log); transformations/tr_build_fact_sales.ktr (step Clear the day); transformations/tr_build_fact_sales.ktr (step Read staged sales); transformations/tr_build_fact_sales.ktr (step Write fact errors); transformations/tr_export_finance.ktr (step Read daily sales); transformations/tr_export_finance.ktr (step Write finance file); transformations/tr_load_pos_sales.ktr (step Get batch id); transformations/tr_load_pos_sales.ktr (step Read POS sales file); transformations/tr_load_pos_sales.ktr (step Write load errors); transformations/tr_load_pos_sales.ktr (step Write rejected lines) |
| PARTNER_SFTP_PASSWORD | missing |  | jobs/jb_weekly_promo.kjb (entry Download coupon file) |
| PRODUCT_COUNT | set | transformations/tr_build_dim_product.ktr (step Clean SKU and image URL) |  |
| REGION_CODE | missing |  | transformations/tr_build_fact_sales.ktr (step Read staged sales) |
| RUN_LABEL | set | jobs/jb_nightly_master.kjb (entry Set load variables) |  |
| STAGE_DIR | kettle.properties |  | jobs/jb_load_stores.kjb (entry POS file arrived?); jobs/jb_weekly_promo.kjb (entry Download coupon file); transformations/tr_build_dim_product.ktr (step Write product errors); transformations/tr_build_fact_sales.ktr (step Write fact errors); transformations/tr_legacy_promo_load.ktr (step Read promo workbook); transformations/tr_load_pos_sales.ktr (step Read POS sales file); transformations/tr_load_pos_sales.ktr (step Write load errors); transformations/tr_load_pos_sales.ktr (step Write rejected lines) |
| java.io.tmpdir | built in |  | transformations/tr_build_dim_product.ktr (step Sort by SKU); transformations/tr_build_fact_sales.ktr (step Daily totals); transformations/tr_build_fact_sales.ktr (step Sort sales by store) |

## Connections

Passwords are never shown. The column says where each one lives.

| File | Connection | Type | Host | Database | User | Password |
|---|---|---|---|---|---|---|
| jobs/jb_nightly_master.kjb | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_build_dim_product.ktr | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_build_dim_product.ktr | erp | ORACLE | ${ERP_HOST} | ERPPROD | pdi_erp | variable |
| transformations/tr_build_fact_sales.ktr | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_export_finance.ktr | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_legacy_promo_load.ktr | promo_db | MSSQLNATIVE | promo-sql.larkspur.example | Promotions | promo_app | plain_text |
| transformations/tr_load_pos_sales.ktr | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_load_store_master.ktr | larkspur_dw | MSSQLNATIVE | ${DW_HOST} | LarkspurDW | etl_pdi | variable |
| transformations/tr_load_store_master.ktr | store_ops | MYSQL | storeops-db01.larkspur.example | store_ops | pdi_reader | obfuscated |

## Step and entry types not traced yet

| Kind | Type | Count | Files |
|---|---|---|---|
| entry | CHECK_DB_CONNECTIONS | 1 | jobs/jb_weekly_promo.kjb |
| step | ExcelInput | 1 | transformations/tr_legacy_promo_load.ktr |
