# Databricks notebook source
# MAGIC %md
# MAGIC # Databricks metadata export (read-only)
# MAGIC
# MAGIC Reads **Unity Catalog metadata and system tables only**: table and column definitions,
# MAGIC keys, view text, table lineage, job definitions and job run results. It never reads
# MAGIC rows from your own tables.
# MAGIC
# MAGIC **What it needs**
# MAGIC - Unity Catalog, with the `system.access` and `system.lakeflow` system schemas enabled.
# MAGIC - A user or service principal with `USE` and `SELECT` on those system tables, and
# MAGIC   `USE CATALOG` / `USE SCHEMA` on the catalogs you list (information_schema shows only
# MAGIC   what that identity can see).
# MAGIC - A Unity Catalog volume to write the CSV files to.
# MAGIC
# MAGIC **Output:** one CSV per query in `<output_volume_path>/databricks/`, plus `export_info.json`.
# MAGIC
# MAGIC **Notes**
# MAGIC - `view_definition` is only returned for views the running identity owns. Run as an
# MAGIC   identity that owns the in-scope views, or the definition check will have less to read.
# MAGIC - Storage names (Amazon and Google buckets, Azure containers and accounts, mount points) in
# MAGIC   lineage paths and view text are replaced with codes such as `<storage-3f9a2c1b7d>` before
# MAGIC   writing. The same storage always gets the same code within one export, so two buckets
# MAGIC   still show as two places. Folder names below them are kept.
# MAGIC - Every query is also in `export_databricks_metadata.sql` for your security review.

# COMMAND ----------

dbutils.widgets.text("catalogs", "fin_prod", "Catalogs to export (comma separated)")
dbutils.widgets.text("output_volume_path", "/Volumes/main/metadata/export", "Output volume path")
dbutils.widgets.text("lookback_days", "365", "Days of lineage and job runs (system tables keep 395)")

# COMMAND ----------

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone

catalogs = [c.strip() for c in dbutils.widgets.get("catalogs").split(",") if c.strip()]
for c in catalogs:
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", c):
        raise ValueError(f"Unexpected catalog name: {c!r}")
out_dir = dbutils.widgets.get("output_volume_path").rstrip("/") + "/databricks"
lookback = int(dbutils.widgets.get("lookback_days"))
cat_list = ", ".join(f"'{c}'" for c in catalogs)
os.makedirs(out_dir, exist_ok=True)

# Storage names are replaced with codes. The key is random, made for this run and not written to
# the export, so nobody can check a guessed bucket name against a code.
STORAGE_KEY = secrets.token_hex(16)
STORAGE_START = "(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)"
STORAGE = ("(?i)https?://[A-Za-z0-9._@:$*%~-]+(?:/[A-Za-z0-9._@:$*%~-]+)?"   # https: host and first folder
           "|://[A-Za-z0-9._@:$*%~-]+(?![A-Za-z0-9._@:$*%~<-])"             # s3://, gs://, abfss:// and others
           "|(?:dbfs:/*|/dbfs|(?<![A-Za-z0-9._@:$*%~>/-]))/mnt/[A-Za-z0-9._@:$*%~-]+")   # mount points


def hide_storage_sql(text):
    """The SQL that replaces every storage name in a column (longest first) with its code."""
    return f"""aggregate(
                 array_sort(array_distinct(regexp_extract_all({text}, '{STORAGE}', 0)),
                            (a, b) -> length(b) - length(a)),
                 {text},
                 (t, s) -> replace(t, s, concat(regexp_extract(s, '{STORAGE_START}', 1), '<storage-',
                   left(sha2(concat('{STORAGE_KEY}', lower(regexp_replace(s, '{STORAGE_START}', ''))), 256), 10), '>')))"""


def hide_storage(text):
    """The same in Python, for error messages."""
    def code(m):
        start = re.match(STORAGE_START, m[0])[1]
        return f"{start}<storage-{hashlib.sha256((STORAGE_KEY + m[0][len(start):].lower()).encode()).hexdigest()[:10]}>"
    return re.sub(STORAGE, code, text)


QUERIES = {
    "tables": f"""
        SELECT table_catalog, table_schema, table_name, table_type, table_owner,
               data_source_format, created, created_by, last_altered, last_altered_by
        FROM system.information_schema.tables
        WHERE table_catalog IN ({cat_list}) AND table_schema <> 'information_schema'""",
    "columns": f"""
        SELECT table_catalog, table_schema, table_name, column_name, ordinal_position,
               full_data_type, is_nullable
        FROM system.information_schema.columns
        WHERE table_catalog IN ({cat_list}) AND table_schema <> 'information_schema'""",
    "constraints": f"""
        SELECT k.table_catalog, k.table_schema, k.table_name, k.constraint_name,
               tc.constraint_type, k.column_name, k.ordinal_position,
               p.table_catalog AS r_table_catalog, p.table_schema AS r_table_schema,
               p.table_name AS r_table_name, p.column_name AS r_column_name
        FROM system.information_schema.key_column_usage k
        JOIN system.information_schema.table_constraints tc
          ON tc.constraint_catalog = k.constraint_catalog
         AND tc.constraint_schema = k.constraint_schema
         AND tc.constraint_name = k.constraint_name
        LEFT JOIN system.information_schema.referential_constraints rc
          ON rc.constraint_catalog = k.constraint_catalog
         AND rc.constraint_schema = k.constraint_schema
         AND rc.constraint_name = k.constraint_name
        LEFT JOIN system.information_schema.key_column_usage p
          ON p.constraint_catalog = rc.unique_constraint_catalog
         AND p.constraint_schema = rc.unique_constraint_schema
         AND p.constraint_name = rc.unique_constraint_name
         AND p.ordinal_position = k.position_in_unique_constraint
        WHERE k.table_catalog IN ({cat_list})""",
    "views": f"""
        SELECT table_catalog, table_schema, table_name,
               {hide_storage_sql("view_definition")} AS view_definition
        FROM system.information_schema.views
        WHERE table_catalog IN ({cat_list}) AND table_schema <> 'information_schema'""",
    # Aggregated: one row per (entity, source, target, writer), not one per event.
    "lineage": f"""
        SELECT workspace_id, entity_type, entity_id,
               source_table_full_name, source_type,
               {hide_storage_sql("source_path")} AS source_path,
               target_table_full_name, target_type,
               {hide_storage_sql("target_path")} AS target_path,
               created_by, first_seen, last_seen, events
        FROM (
          SELECT workspace_id, entity_type, entity_id,
                 source_table_full_name, source_type, source_path,
                 target_table_full_name, target_type, target_path, created_by,
                 MIN(event_time) AS first_seen, MAX(event_time) AS last_seen, COUNT(*) AS events
          FROM system.access.table_lineage
          WHERE event_date >= date_sub(current_date(), {lookback})
            AND (source_table_catalog IN ({cat_list}) OR target_table_catalog IN ({cat_list}))
          GROUP BY ALL)""",
    # jobs is a slowly changing table: keep the latest row per job, then drop deleted jobs.
    "jobs": f"""
        WITH latest AS (
          SELECT *, ROW_NUMBER() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) AS rn
          FROM system.lakeflow.jobs
        ), scoped AS (
          SELECT DISTINCT workspace_id, entity_id AS job_id
          FROM system.access.table_lineage
          WHERE entity_type = 'JOB' AND event_date >= date_sub(current_date(), {lookback})
            AND (source_table_catalog IN ({cat_list}) OR target_table_catalog IN ({cat_list}))
        )
        SELECT l.workspace_id, l.job_id, l.name, l.creator_user_name, l.run_as_user_name,
               l.paused, l.trigger_type, l.change_time
        FROM latest l JOIN scoped s ON s.workspace_id = l.workspace_id AND s.job_id = l.job_id
        WHERE l.rn = 1 AND l.delete_time IS NULL""",
    # Final row of each run only (result_state is NULL on intermediate hourly slices).
    "job_runs": f"""
        SELECT r.workspace_id, r.job_id, r.run_id, r.period_end_time, r.result_state
        FROM system.lakeflow.job_run_timeline r
        WHERE r.result_state IS NOT NULL
          AND r.period_end_time >= date_sub(current_date(), {lookback})
          AND (r.workspace_id, r.job_id) IN (
            SELECT DISTINCT workspace_id, entity_id FROM system.access.table_lineage
            WHERE entity_type = 'JOB' AND event_date >= date_sub(current_date(), {lookback})
              AND (source_table_catalog IN ({cat_list}) OR target_table_catalog IN ({cat_list})))""",
    # Counts only, across every catalog this identity can see: used for the full-run estimate.
    "inventory": f"""
        SELECT t.table_catalog, t.table_type, COUNT(*) AS objects,
               SUM(c.cols) AS columns
        FROM system.information_schema.tables t
        LEFT JOIN (SELECT table_catalog, table_schema, table_name, COUNT(*) AS cols
                   FROM system.information_schema.columns GROUP BY ALL) c
          USING (table_catalog, table_schema, table_name)
        WHERE t.table_schema <> 'information_schema'
        GROUP BY ALL""",
    "inventory_lineage": f"""
        SELECT COALESCE(target_table_catalog, source_table_catalog) AS catalog, COUNT(*) AS lineage_events
        FROM system.access.table_lineage
        WHERE event_date >= date_sub(current_date(), {lookback})
        GROUP BY ALL""",
}

info = {"source": "databricks", "catalogs": catalogs, "lookback_days": lookback,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "queries": {}}

for name, sql in QUERIES.items():
    started = time.time()
    try:
        pdf = spark.sql(sql).toPandas()
        pdf.to_csv(f"{out_dir}/{name}.csv", index=False)
        info["queries"][name] = {"rows": len(pdf), "seconds": round(time.time() - started, 1)}
        print(f"{name}: {len(pdf)} rows in {time.time() - started:.1f}s")
    except Exception as exc:  # keep going, and record what failed in export_info.json
        info["queries"][name] = {"error": f"{type(exc).__name__}: {hide_storage(str(exc))[:300]}"}
        print(f"{name}: FAILED {exc}")

with open(f"{out_dir}/export_info.json", "w") as fh:
    json.dump(info, fh, indent=2)
print(f"Done. Files are in {out_dir}")

# COMMAND ----------

# MAGIC %md
# MAGIC ### Optional: table sizes for the in-scope catalogs
# MAGIC `DESCRIBE DETAIL` reads the Delta transaction log (size in bytes and number of files),
# MAGIC not the rows. Used only to estimate the cost of the optional reconciliation totals.
# MAGIC Skip this cell if you don't plan to run those.

# COMMAND ----------

import pandas as pd

rows = []
tables = spark.sql(f"""
    SELECT table_catalog, table_schema, table_name FROM system.information_schema.tables
    WHERE table_catalog IN ({cat_list}) AND table_type IN ('MANAGED', 'EXTERNAL')
      AND data_source_format = 'DELTA'""").collect()
for t in tables:
    full = f"`{t.table_catalog}`.`{t.table_schema}`.`{t.table_name}`"
    try:
        d = spark.sql(f"DESCRIBE DETAIL {full}").collect()[0]
        rows.append({"table": f"{t.table_catalog}.{t.table_schema}.{t.table_name}",
                     "size_bytes": d.sizeInBytes, "num_files": d.numFiles})
    except Exception as exc:
        rows.append({"table": f"{t.table_catalog}.{t.table_schema}.{t.table_name}", "error": hide_storage(str(exc))[:200]})
pd.DataFrame(rows).to_csv(f"{out_dir}/table_sizes.csv", index=False)
print(f"table_sizes: {len(rows)} tables")
