# Data platform metadata export

Read-only scripts that export the **metadata** of an Oracle Database, a Databricks (Unity Catalog) workspace and Oracle Fusion BI Cloud Connector (BICC) extracts, so you can see how the data estate is actually built and run, without reading a single business record.

They export table and column definitions, keys, view and PL/SQL source, job definitions, run history and lineage, as plain CSV and JSON files that a security team can open and review before anything leaves the building.

## Why metadata exports matter for modernization

Most migration and modernization plans start from architecture diagrams and data dictionaries. Those documents drift: jobs keep running after nobody reads their output, the same finance table lands in three places, a "single source of truth" quietly has two definitions, and a flow on the diagram stopped running months ago.

The systems themselves record what really happens. The Oracle data dictionary, Unity Catalog `information_schema` and system tables, and BICC's job definitions and manifests show what exists, what runs, how often, who owns it and where data flows. Exporting that metadata gives an architecture review evidence to work from:

- an inventory of what would have to move, with sizes and owners
- lineage and run history that show which flows are alive and which are dead
- duplicated or overlapping copies of the same data across platforms
- a baseline to compare against the documented target architecture

Because it is metadata only, the export is small, quick to run, and much easier to get approved than access to production data.

## What's in this repository

| Folder | Source | What it exports |
|---|---|---|
| [`oracle_db/`](oracle_db/) | Oracle Database (SQL*Plus or SQLcl) | `ALL_*` dictionary views for the schemas you list: tables, columns, constraints, views, PL/SQL source, dependencies, external tables, scheduler jobs and programs, job run history, and an object inventory |
| [`databricks/`](databricks/) | Databricks with Unity Catalog (notebook, or plain SQL) | `information_schema` tables, columns, constraints and views; table lineage from `system.access.table_lineage`; jobs and job runs from `system.lakeflow`; an inventory of the wider estate; optional table sizes from `DESCRIBE DETAIL` |
| [`fusion/`](fusion/) | Oracle Fusion BI Cloud Connector (Python) | Extract job definitions and data store column lists through BICC's REST `GET` endpoints, plus the `MANIFEST*.MF` files BICC already writes next to each extract |
| [`declared/`](declared/) | Your documentation | Templates for what the documentation *says*: documented flows, owners and business definitions, team membership, and where extracts land |
| [`optional/`](optional/) | Oracle and Databricks (SQL) | Reconciliation queries that return period totals (sums and counts), never rows. Not part of the metadata export; run them only if you agree to share totals |
| [`package_export.py`](package_export.py) | Any export folder | Lists every file with its size and row count, warns about anything that looks like data, replaces the names of cloud storage and, if you ask, e-mail addresses with codes, and zips the folder |
| [`sample_export/`](sample_export/) | Fictional company | A complete example export, so you can see the exact files before running anything |

## Read-only by design

- **Oracle:** selects from `ALL_*` dictionary views only. It never selects from your own tables.
- **Databricks:** reads `information_schema` and system tables only. The names of cloud storage (Amazon and Google buckets, Azure containers and accounts, mount points) in lineage paths and view text are replaced with codes before writing. The same storage gets the same code within one export, so two buckets still show as two places.
- **Fusion:** sends `GET` requests only. It reads job and column definitions and copies manifest files, never the zipped extract files beside them. The password is prompted for and never stored.
- **Nothing is sent anywhere.** Every script writes files to a local folder or a Unity Catalog volume. You decide what leaves.

## How to run

Create one output folder, with a sub-folder per source you use:

```
metadata_export/
  oracle_db/
  databricks/
  fusion/
  declared/
```

### Oracle Database

Needs SQL*Plus 12.2 or later (for `SET MARKUP CSV`), or SQLcl, and an account that can see the schemas you list. The script header explains the privileges.

```bash
cd metadata_export/oracle_db
sqlplus readonly_user@FINDW @/path/to/oracle_db/export_oracle_metadata.sql
# SCHEMAS:       'FINDW','FINSTG'
# LOOKBACK_DAYS: press Enter for 400 days of job history
```

### Databricks

Needs Unity Catalog with the `system.access` and `system.lakeflow` schemas enabled, and an identity with `SELECT` on those system tables and `USE CATALOG` / `USE SCHEMA` on the catalogs you list.

1. Import [`databricks/export_databricks_metadata.py`](databricks/export_databricks_metadata.py) as a notebook.
2. Set the `catalogs`, `output_volume_path` and `lookback_days` widgets.
3. Run all cells on a small SQL warehouse or cluster, then download the files from the volume into `metadata_export/databricks/`.

Prefer plain SQL? [`export_databricks_metadata.sql`](databricks/export_databricks_metadata.sql) has the same queries for the SQL editor or for your security review.

### Oracle Fusion (BICC)

Python 3.8+ and no other packages.

```bash
python3 fusion/export_fusion_bicc.py \
    --base-url https://<your-pod>.fa.<region>.oraclecloud.com \
    --job-ids 300000123456789 \
    --manifests-from /path/to/downloaded/manifests \
    --out metadata_export/fusion
```

### Documented architecture (optional)

Copy the templates from [`declared/`](declared/) and fill in what your documentation claims, one line per claim:

```
FLOW fusion.invoiceheaderextractpvo -> fin_prod.bronze.fusion_ap_invoice_header VIA fusion_bronze_ingest
OWNER fin_prod.silver.supplier = Finance Data Engineering
DEFINE open_ap_invoices AS payment_status_flag IN ('N','P') AND cancelled_date IS NULL
```

### Review and package

```bash
python3 package_export.py metadata_export --pseudonymize-users
```

This writes `CONTENTS.txt` (every file, its size and row count), warns about anything that doesn't belong in a metadata export, replaces the names of cloud storage with codes such as `<storage-3f9a2c1b7d>` wherever an address appears (file locations, view text, PL/SQL source), replaces e-mail addresses with stable codes such as `user_3f9a2c` (the key goes to `users_map.csv` outside the folder and stays with you), and writes `metadata_export.zip`.

## What the output looks like

Every file is CSV with a header row, or JSON. From [`sample_export/`](sample_export/):

```
oracle_db/   tables.csv  columns.csv  constraints.csv  views.csv  source.csv  dependencies.csv
             external_locations.csv  scheduler_jobs.csv  scheduler_programs.csv  job_runs.csv
             inventory.csv  export_info.csv
databricks/  tables.csv  columns.csv  constraints.csv  views.csv  lineage.csv  jobs.csv
             job_runs.csv  inventory.csv  inventory_lineage.csv  table_sizes.csv  export_info.json
fusion/      jobs/<job id>.json  datastores/<data store>.json  manifests/MANIFEST*.MF  export_info.json
declared/    architecture.txt  teams.csv  landing_map.csv
```

A few rows of `databricks/lineage.csv`:

```
workspace_id,entity_type,entity_id,source_table_full_name,source_type,source_path,target_table_full_name,target_type,...,created_by,first_seen,last_seen,events
2741995,JOB,101,,PATH,abfss://<storage-7c1e90b2d4>/bicc/balanceextractpvo/,fin_prod.bronze.fusion_gl_balance,TABLE,...,svc-fin-ingest,2025-12-20 02:30:00,2026-12-16 02:30:00,340
```

And the summary that `package_export.py` prints:

```
databricks/job_runs.csv   74,410 bytes   1,245 rows
databricks/lineage.csv     2,558 bytes      13 rows
oracle_db/tables.csv         757 bytes       9 rows
...
Packaged 52 files into metadata_export.zip
```

The sample is a fictional finance estate: an Oracle data warehouse (`FINDW`), a Databricks lakehouse (`fin_prod`) with bronze, silver and gold layers, and Fusion GL, AP, AR and supplier extracts. All names and accounts are made up.

## Requirements at a glance

| Source | Client | Access |
|---|---|---|
| Oracle Database 12c or later | SQL*Plus 12.2+ or SQLcl | Schema owner, or a read-only account with `READ` on the tables and views |
| Databricks | Notebook or SQL editor | Unity Catalog, system schemas enabled, `SELECT` on system tables |
| Oracle Fusion | Python 3.8+ | A BICC user |

## About

Written by Marius Sabau. These scripts are the export side of The Divergence Report, an assessment of where an enterprise data architecture differs from what is documented. More at [mariussabau.com](https://mariussabau.com).
