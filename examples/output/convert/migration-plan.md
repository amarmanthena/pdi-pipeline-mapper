# PDI to ADF migration plan: invented Larkspur Retail

3 jobs and 6 transformations from `estate`, converted to 3 pipelines and 6 mapping data flows for factory `adf-larkspur-pdi` by pdi-to-adf 0.2.0. Every step and entry is rated by how much work it needs before it can run in ADF.

| Rating | Steps and entries | All backlog items | Hours |
|---|---:|---:|---:|
| converts as is | 27 | 27 | 27 |
| needs review | 25 | 42 | 150 |
| rewrite by hand | 4 | 4 | 32 |
| **total** | **56** | **73** | **209** |

Hours are planning estimates: S 1 h, M 4 h, L 8 h, XL 16 h. The backlog also has a parity test per pipeline and data flow, and the setup the factory needs.

## By file

| PDI file | Becomes | Rating | Hours |
|---|---|---|---:|
| `jobs/jb_load_stores.kjb` | pipeline `jb_load_stores` | needs review | 12 |
| `jobs/jb_nightly_master.kjb` | pipeline `jb_nightly_master` | needs review | 28 |
| `jobs/jb_weekly_promo.kjb` | pipeline `jb_weekly_promo` | rewrite by hand | 30 |
| `transformations/tr_build_dim_product.ktr` | dataflow `tr_build_dim_product` | rewrite by hand | 26 |
| `transformations/tr_build_fact_sales.ktr` | dataflow `tr_build_fact_sales` | needs review | 29 |
| `transformations/tr_export_finance.ktr` | dataflow `tr_export_finance` | needs review | 10 |
| `transformations/tr_legacy_promo_load.ktr` | dataflow `tr_legacy_promo_load` | rewrite by hand | 18 |
| `transformations/tr_load_pos_sales.ktr` | dataflow `tr_load_pos_sales` | needs review | 20 |
| `transformations/tr_load_store_master.ktr` | dataflow `tr_load_store_master` | needs review | 10 |

### jobs/jb_load_stores.kjb

Becomes pipeline `jb_load_stores`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 001 | START | SPECIAL | nothing (passes through) | converts as is | 1 | check the converted settings |
| 002 | POS file arrived? | FILE_EXISTS | Validation (file exists) | needs review | 4 | set the timeout you want; point the path at the lake folder |
| 003 | Load POS sales | TRANS | Execute Data Flow tr_load_pos_sales | converts as is | 1 | check the converted settings |
| 004 | Load store master | TRANS | Execute Data Flow tr_load_store_master | needs review | 4 | check the failure path also covers the staging Copy activities |
| 005 | Stop: no POS file | ABORT | Fail | converts as is | 1 | check the converted settings |
| 006 | Test pipeline jb_load_stores against PDI | test | pipeline jb_load_stores | needs review | 1 | test against PDI |

Why:

- **POS file arrived?:** a Validation activity: it fails when the file is not there, so the failure hop still runs; it waits up to a minute where PDI checked once; the file now lives in the lake instead of a server folder.
- **Load store master:** the entry became several activities; a failure hop only covers the data flow itself; Execute Data Flow tr_load_store_master.
- **Test pipeline jb_load_stores against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### jobs/jb_nightly_master.kjb

Becomes pipeline `jb_nightly_master`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 007 | START | SPECIAL | trigger TR_jb_nightly_master | needs review | 4 | set the time zone and start the trigger after testing; check whether the load expects today or yesterday |
| 008 | Set load variables | SET_VARIABLES | Set Variable | converts as is | 1 | check the converted settings |
| 009 | Load store data | JOB | Execute Pipeline jb_load_stores | converts as is | 1 | check the converted settings |
| 010 | Build product dimension | TRANS | Execute Data Flow tr_build_dim_product | needs review | 4 | check the failure path also covers the staging Copy activities |
| 011 | Build daily sales facts | TRANS | Execute Data Flow tr_build_fact_sales | converts as is | 1 | check the converted settings |
| 012 | Export finance file | TRANS | Execute Data Flow tr_export_finance | needs review | 4 | check whether the data flow needs it; check the expression after a test run |
| 013 | Log the load | SQL | Script on LS_larkspur_dw | converts as is | 1 | check the converted settings |
| 014 | Success | SUCCESS | nothing (passes through) | converts as is | 1 | check the converted settings |
| 015 | Write failure to log | WRITE_TO_LOG | Set Variable pdi_log | needs review | 4 | send it to Log Analytics or a table if you need it kept; check it also fires for failures earlier in the chain |
| 016 | Mail data ops | MAIL | Web activity to a Logic App | needs review | 4 | build the Logic App and keep its URL in Key Vault, since the URL carries a signature; link to the ADF run in the mail instead |
| 017 | Abort | ABORT | Fail | converts as is | 1 | check the converted settings |
| 018 | Rebuild store cube | SHELL | nothing (never runs) | needs review | 1 | drop it, or wire it in and convert it |
| 019 | Test pipeline jb_nightly_master against PDI | test | pipeline jb_nightly_master | needs review | 1 | test against PDI |

Why:

- **START:** the pipeline's start; the daily schedule becomes trigger TR_jb_nightly_master, created stopped, in UTC; PDI ran on the server's clock; the trigger passes the run date as LOAD_DATE, which PDI left blank.
- **Build product dimension:** the entry became several activities; a failure hop only covers the data flow itself; Execute Data Flow tr_build_dim_product.
- **Export finance file:** PDI passes FILE_PREFIX, which the transformation does not declare, so the value never arrived; the converter leaves it out; the transformation sets EXPORT_LAST_DATE for the job; the pipeline reads it from the data flow's cache sink output; Execute Data Flow tr_export_finance.
- **Write failure to log:** ADF has no log entry; the message goes into a pipeline variable, which shows in the run's output; PDI runs this when any of Load store data, Build product dimension, Build daily sales facts fails; ADF needs every dependency met, so it waits on Build daily sales facts failing or being skipped (the ADF generic error handling pattern).
- **Mail data ops:** ADF has no mail activity; a Web activity posts the message to a Logic App that sends the mail; PDI attached the job log.
- **Rebuild store cube:** nothing reaches it from START, so it never runs in PDI; the converter left it out.
- **Test pipeline jb_nightly_master against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### jobs/jb_weekly_promo.kjb

Becomes pipeline `jb_weekly_promo`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 020 | START | SPECIAL | trigger TR_jb_weekly_promo | needs review | 4 | set the time zone and start the trigger after testing |
| 021 | Check promo database | CHECK_DB_CONNECTIONS | nothing (passes through) | rewrite by hand | 8 | convert it by hand |
| 022 | Download coupon file | SFTP | Copy (file transfer) | needs review | 4 | add the secret to Key Vault and check the host key; put the real password in Key Vault |
| 023 | Load promo calendar | TRANS | Execute Data Flow tr_legacy_promo_load | needs review | 4 | decide what should run there |
| 024 | Clean up expired promos | TRANS | placeholder Fail activity | rewrite by hand | 8 | find the transformation, map and convert it, and swap this for Execute Data Flow |
| 025 | Success | SUCCESS | nothing (passes through) | converts as is | 1 | check the converted settings |
| 026 | Test pipeline jb_weekly_promo against PDI | test | pipeline jb_weekly_promo | needs review | 1 | test against PDI |

Why:

- **START:** the pipeline's start; the weekly schedule becomes trigger TR_jb_weekly_promo, created stopped, in UTC; PDI ran on the server's clock.
- **Check promo database:** CHECK_DB_CONNECTIONS has no converter yet and its settings were not read; the converter left it out and wired what follows to what came before it.
- **Download coupon file:** a Copy activity between LS_Sftp_sftp_coupon_partner_example and the lake; the password comes from Key Vault; PDI never sets PARTNER_SFTP_PASSWORD, so the password was always empty there.
- **Load promo calendar:** Execute Data Flow tr_legacy_promo_load; a hop points at Promo done, which no longer exists; it is left out.
- **Clean up expired promos:** the transformation it runs (tr_promo_cleanup.ktr) was not found.
- **Test pipeline jb_weekly_promo against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_build_dim_product.ktr

Becomes dataflow `tr_build_dim_product`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 027 | Read ERP items | TableInput | Copy to lake, then source ReadERPItems | needs review | 4 | check the staging Copy and its run time |
| 028 | Look up category | DBLookup | lookup LookUpCategory on dw.dim_category | converts as is | 1 | check the converted settings |
| 029 | Clean SKU and image URL | ScriptValueMod | placeholder derived column CleanSKUAndImageURL | rewrite by hand | 8 | rewrite the logic as data flow expressions, or move it to a notebook or Azure Function; decide whether the pipeline needs the value; keep the key in Key Vault |
| 030 | Sort by SKU | SortRows | sort SortBySKU (often not needed: ADF joins and lookups don't need sorted input) | converts as is | 1 | check the converted settings |
| 031 | Write dim_product | TableOutput | sink WriteDimProduct (dw.dim_product) | needs review | 4 | turn on Output rejected data in the sink and point it where Write product errors wrote |
| 032 | Write product errors | TextFileOutput | rejected rows of Write dim_product's sink | needs review | 4 | turn on Output rejected data in Write dim_product's sink |
| 033 | Test data flow tr_build_dim_product against PDI | test | data flow tr_build_dim_product | needs review | 4 | test against PDI |

Why:

- **Read ERP items:** data flows can't read Oracle through a self-hosted integration runtime, so a Copy activity stages the query to the lake (staging/tr_build_dim_product/ReadERPItems) before the data flow runs.
- **Clean SKU and image URL:** JavaScript (5 lines) has no data flow equivalent; the converter left a Derived Column with empty sku_clean, image_url; the script also sets PRODUCT_COUNT; the script holds a typed-in key, which the converter did not copy.
- **Write dim_product:** PDI sent failed rows to Write product errors; the sink continues on error instead; a sink to dw.dim_product on LS_larkspur_dw.
- **Write product errors:** took the error rows of Write dim_product; in ADF that is the sink's rejected-data output, not a separate sink.
- **Test data flow tr_build_dim_product against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_build_fact_sales.ktr

Becomes dataflow `tr_build_fact_sales`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 034 | Clear the day | ExecSQL | pre-SQL script on Write fact_sales_daily | needs review | 4 | check nothing else needs it to run earlier |
| 035 | Read staged sales | TableInput | source ReadStagedSales (query on LS_larkspur_dw) | needs review | 4 | give REGION_CODE a real value |
| 036 | Sort sales by store | SortRows | sort SortSalesByStore (often not needed: ADF joins and lookups don't need sorted input) | converts as is | 1 | check the converted settings |
| 037 | Read stores | TableInput | source ReadStores (query on LS_larkspur_dw) | converts as is | 1 | check the converted settings |
| 038 | Join stores | MergeJoin | join JoinStores | needs review | 4 | confirm the left input |
| 039 | Read products | TableInput | source ReadProducts (query on LS_larkspur_dw) | converts as is | 1 | check the converted settings |
| 040 | Look up product key | StreamLookup | lookup LookUpProductKey | converts as is | 1 | check the converted settings |
| 041 | Daily totals | GroupBy | aggregate DailyTotals | converts as is | 1 | check the converted settings |
| 042 | Write fact_sales_daily | TableOutput | sink WriteFactSalesDaily (dw.fact_sales_daily) | needs review | 4 | turn on Output rejected data in the sink and point it where Write fact errors wrote |
| 043 | Write fact errors | TextFileOutput | rejected rows of Write fact_sales_daily's sink | needs review | 4 | turn on Output rejected data in Write fact_sales_daily's sink |
| 044 | Test data flow tr_build_fact_sales against PDI | test | data flow tr_build_fact_sales | needs review | 4 | test against PDI |

Why:

- **Clear the day:** runs once before rows flow; the converter put it in the pre-SQL script of Write fact_sales_daily, which runs just before that sink writes.
- **Read staged sales:** a data flow source that runs the same query on LS_larkspur_dw; reads REGION_CODE, which nothing in PDI sets; it becomes a data flow parameter with an empty default.
- **Join stores:** the hop from Sort sales by store is broken in PDI, so rows never reached the join; the converter wired the join's own left step setting instead; a Join; ADF does not need the inputs sorted.
- **Write fact_sales_daily:** PDI sent failed rows to Write fact errors; the sink continues on error instead; a sink to dw.fact_sales_daily on LS_larkspur_dw.
- **Write fact errors:** took the error rows of Write fact_sales_daily; in ADF that is the sink's rejected-data output, not a separate sink.
- **Test data flow tr_build_fact_sales against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_export_finance.ktr

Becomes dataflow `tr_export_finance`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 045 | Read daily sales | TableInput | source ReadDailySales (query on LS_larkspur_dw) | converts as is | 1 | check the converted settings |
| 046 | Remember export date | SetVariable | cache sink, then Set Variable in the pipeline | needs review | 4 | check the value arrives in the pipeline variable |
| 047 | Write finance file | TextFileOutput | sink WriteFinanceFile (daily_sales_${LOAD_DATE}.csv) | converts as is | 1 | check the converted settings |
| 048 | Test data flow tr_export_finance against PDI | test | data flow tr_export_finance | needs review | 4 | test against PDI |

Why:

- **Remember export date:** a cache sink hands the value back to the pipeline, which sets a pipeline variable from the data flow's output; PDI expects exactly one row here and this takes the first.
- **Test data flow tr_export_finance against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_legacy_promo_load.ktr

Becomes dataflow `tr_legacy_promo_load`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 049 | Read promo workbook | ExcelInput | placeholder source ReadPromoWorkbook | rewrite by hand | 8 | build this source by hand (ADF has an Excel dataset, for example) |
| 050 | Write promo calendar | TableOutput | sink WritePromoCalendar (dbo.promo_calendar) | converts as is | 1 | check the converted settings |
| 051 | Read active promos | TableInput | source ReadActivePromos (query on LS_promo_db) | needs review | 4 | list the columns in the query |
| 052 | Write weekly promos | TextFileOutput | sink WriteWeeklyPromos (weekly_promos.csv) | converts as is | 1 | check the converted settings |
| 053 | Test data flow tr_legacy_promo_load against PDI | test | data flow tr_legacy_promo_load | needs review | 4 | test against PDI |

Why:

- **Read promo workbook:** ExcelInput has no converter yet and its settings were not read (reads todo/tr_legacy_promo_load/ReadPromoWorkbook).
- **Read active promos:** SELECT * reads whatever columns the table has today, so the data flow's schema can drift; a data flow source that runs the same query on LS_promo_db.
- **Test data flow tr_legacy_promo_load against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_load_pos_sales.ktr

Becomes dataflow `tr_load_pos_sales`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 054 | Read POS sales file | TextFileInput | source ReadPOSSalesFile (DelimitedText on the lake) | needs review | 4 | copy the files to the lake folder that the path maps to, or point the path variable at it |
| 055 | Get batch id | GetVariable | derived column GetBatchId (variables become data flow parameters) | converts as is | 1 | check the converted settings |
| 056 | Line total | Calculator | derived column LineTotal | converts as is | 1 | check the converted settings |
| 057 | Quantity above zero? | FilterRows | conditional split QuantityAboveZero | converts as is | 1 | check the converted settings |
| 058 | Write pos_sales | TableOutput | sink WritePosSales (stg.pos_sales) | needs review | 4 | turn on Output rejected data in the sink and point it where Write load errors wrote |
| 059 | Write rejected lines | TextFileOutput | sink WriteRejectedLines (pos_rejects_${LOAD_DATE}.csv) | converts as is | 1 | check the converted settings |
| 060 | Write load errors | TextFileOutput | rejected rows of Write pos_sales's sink | needs review | 4 | turn on Output rejected data in Write pos_sales's sink |
| 061 | Test data flow tr_load_pos_sales against PDI | test | data flow tr_load_pos_sales | needs review | 4 | test against PDI |

Why:

- **Read POS sales file:** a delimited text source on the lake; the file now lives in the lake instead of a server folder.
- **Write pos_sales:** PDI sent failed rows to Write load errors; the sink continues on error instead; a sink to stg.pos_sales on LS_larkspur_dw.
- **Write load errors:** took the error rows of Write pos_sales; in ADF that is the sink's rejected-data output, not a separate sink.
- **Test data flow tr_load_pos_sales against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

### transformations/tr_load_store_master.ktr

Becomes dataflow `tr_load_store_master`.

| # | Item | PDI type | In ADF | Rating | Hours | What to do |
|---|---|---|---|---|---:|---|
| 062 | Read stores | TableInput | Copy to lake, then source ReadStores | needs review | 4 | list the columns in the query; check the staging Copy and its run time |
| 063 | Pick store columns | SelectValues | select PickStoreColumns | converts as is | 1 | check the converted settings |
| 064 | Write dim_store | TableOutput | sink WriteDimStore (dw.dim_store) | converts as is | 1 | check the converted settings |
| 065 | Test data flow tr_load_store_master against PDI | test | data flow tr_load_store_master | needs review | 4 | test against PDI |

Why:

- **Read stores:** SELECT * reads whatever columns the table has today, so the data flow's schema can drift; data flows can't read MySql through a self-hosted integration runtime, so a Copy activity stages the query to the lake (staging/tr_load_store_master/ReadStores) before the data flow runs.
- **Test data flow tr_load_store_master against PDI:** run the PDI version and the ADF version on the same day's data and compare row counts and totals.

## Setup

| # | Item | In ADF | Hours | Why | What to do |
|---|---|---|---:|---|---|
| 066 | erp | linked service LS_erp | 4 | the password comes from Key Vault secret ERP-PASSWORD, as PDI read it from ERP_PASSWORD; Oracle stays on premises and is reached through the self-hosted runtime ir_selfhosted_pdi | install the runtime where it can reach the database |
| 067 | larkspur_dw | linked service LS_larkspur_dw | 4 | the password comes from Key Vault secret DW-PASSWORD, as PDI read it from DW_PASSWORD; the converter assumes this SQL Server database moves to Azure SQL Database | if it stays on premises, switch to the SqlServer connector on the self-hosted runtime and stage data flow reads to the lake |
| 068 | promo_db | linked service LS_promo_db | 4 | the password was typed into the PDI file; the linked service reads Key Vault secret PROMO-DB-PASSWORD instead; the converter assumes this SQL Server database moves to Azure SQL Database | store the password in Key Vault as PROMO-DB-PASSWORD, and change it, since the old one was readable; if it stays on premises, switch to the SqlServer connector on the self-hosted runtime and stage data flow reads to the lake |
| 069 | store_ops | linked service LS_store_ops | 4 | the password was Kettle-obfuscated in the PDI file; the linked service reads Key Vault secret STORE-OPS-PASSWORD instead; MySql stays on premises and is reached through the self-hosted runtime ir_selfhosted_pdi | store the password in Key Vault as STORE-OPS-PASSWORD, and change it, since the old one was readable; install the runtime where it can reach the database |
| 070 | Key Vault | linked service LS_KeyVault | 1 | the linked services read 5 secrets from Key Vault: DW-PASSWORD, ERP-PASSWORD, PARTNER-SFTP-PASSWORD, PROMO-DB-PASSWORD, STORE-OPS-PASSWORD | set the vault URL and add each secret |
| 071 | Lake | linked service LS_Lake | 1 | PDI's server folders map into container pdi on one lake; the path variables keep their PDI values as defaults | set the lake URL and the folder global parameters |
| 072 | Self-hosted runtime | integration runtime ir_selfhosted_pdi | 4 | databases that stay on premises need a self-hosted integration runtime | install it on a server that can reach them |
| 073 | Alert Logic App | global parameter ALERT_WEBHOOK_URL | 4 | failure mails go through a Logic App that the factory calls | build the Logic App and set ALERT_WEBHOOK_URL |

## Variables

| PDI variable | PDI source | In ADF |
|---|---|---|
| `ALERT_TO` | kettle.properties | global parameter ALERT_TO |
| `BATCH_ID` | set | parameter of pipeline jb_load_stores; variable in pipeline jb_nightly_master; parameter of data flow tr_load_pos_sales |
| `DW_HOST` | kettle.properties | not used by anything converted |
| `DW_PASSWORD` | kettle.properties | Key Vault secret DW-PASSWORD |
| `ERP_HOST` | kettle.properties | not used by anything converted |
| `ERP_PASSWORD` | kettle.properties | Key Vault secret ERP-PASSWORD |
| `EXPORT_DIR` | kettle.properties | global parameter EXPORT_DIR |
| `EXPORT_LAST_DATE` | set | variable in pipeline jb_nightly_master |
| `FILE_PREFIX` | set | not used by anything converted |
| `Internal.Entry.Current.Directory` | built in | not needed: the converter sets file paths itself |
| `Internal.Job.Batch.ID` | built in | pipeline().RunId |
| `LOAD_DATE` | parameter | parameter of pipeline jb_load_stores; parameter of pipeline jb_nightly_master; parameter of data flow tr_build_fact_sales; parameter of data flow tr_export_finance; parameter of data flow tr_load_pos_sales |
| `PARTNER_SFTP_PASSWORD` | missing (never set in PDI) | not used by anything converted |
| `PRODUCT_COUNT` | set | not used by anything converted |
| `REGION_CODE` | missing (never set in PDI) | parameter of pipeline jb_nightly_master; parameter of data flow tr_build_fact_sales |
| `RUN_LABEL` | set | variable in pipeline jb_nightly_master |
| `STAGE_DIR` | kettle.properties | global parameter STAGE_DIR |
| `java.io.tmpdir` | built in | not needed: the converter sets file paths itself |

## Files written

- **dataflow:** `tr_build_dim_product.json`, `tr_build_fact_sales.json`, `tr_export_finance.json`, `tr_legacy_promo_load.json`, `tr_load_pos_sales.json`, `tr_load_store_master.json`
- **dataset:** `DS_Lake_Binary.json`, `DS_Lake_Csv.json`, `DS_Lake_Parquet.json`, `DS_Sftp_sftp_coupon_partner_example.json`, `DS_erp_Query.json`, `DS_larkspur_dw_Query.json`, `DS_larkspur_dw_Table.json`, `DS_promo_db_Query.json`, `DS_promo_db_Table.json`, `DS_store_ops_Query.json`
- **factory:** `adf-larkspur-pdi.json`
- **integrationRuntime:** `ir_selfhosted_pdi.json`
- **linkedService:** `LS_KeyVault.json`, `LS_Lake.json`, `LS_Sftp_sftp_coupon_partner_example.json`, `LS_erp.json`, `LS_larkspur_dw.json`, `LS_promo_db.json`, `LS_store_ops.json`
- **pipeline:** `jb_load_stores.json`, `jb_nightly_master.json`, `jb_weekly_promo.json`
- **trigger:** `TR_jb_nightly_master.json`, `TR_jb_weekly_promo.json`
