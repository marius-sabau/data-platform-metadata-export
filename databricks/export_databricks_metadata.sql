-- Databricks metadata export, the same queries as export_databricks_metadata.py
-- For review, or to run in the SQL editor and download each result as CSV with the file name shown.
-- Replace '<catalog_1>', '<catalog_2>' with your catalogs. 365 = days of lineage and job runs (system tables keep about 395 days). A long window lets you see jobs that stopped months ago.
-- Storage names (buckets, Azure containers and accounts, mount points) in lineage paths and view text are replaced with codes. Before you run it, replace <any text only you know> with a long random text, the same one everywhere, and keep it to yourself: anyone who has it can check a guessed storage name against a code.
-- Reads Unity Catalog metadata and system tables only. Never reads rows of your own tables.

-- tables.csv
SELECT table_catalog, table_schema, table_name, table_type, table_owner,
       data_source_format, created, created_by, last_altered, last_altered_by
FROM system.information_schema.tables
WHERE table_catalog IN ('<catalog_1>', '<catalog_2>') AND table_schema <> 'information_schema';

-- columns.csv
SELECT table_catalog, table_schema, table_name, column_name, ordinal_position,
       full_data_type, is_nullable
FROM system.information_schema.columns
WHERE table_catalog IN ('<catalog_1>', '<catalog_2>') AND table_schema <> 'information_schema';

-- constraints.csv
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
WHERE k.table_catalog IN ('<catalog_1>', '<catalog_2>');

-- views.csv
SELECT table_catalog, table_schema, table_name,
       aggregate(
         array_sort(array_distinct(regexp_extract_all(view_definition, '(?i)https?://[A-Za-z0-9._@:$*%~-]+(?:/[A-Za-z0-9._@:$*%~-]+)?|://[A-Za-z0-9._@:$*%~-]+(?![A-Za-z0-9._@:$*%~<-])|(?:dbfs:/*|/dbfs|(?<![A-Za-z0-9._@:$*%~>/-]))/mnt/[A-Za-z0-9._@:$*%~-]+', 0)),
           (a, b) -> length(b) - length(a)),
         view_definition,
         (t, s) -> replace(t, s, concat(regexp_extract(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', 1), '<storage-',
           left(sha2(concat('<any text only you know>', lower(regexp_replace(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', ''))), 256), 10), '>'))) AS view_definition
FROM system.information_schema.views
WHERE table_catalog IN ('<catalog_1>', '<catalog_2>') AND table_schema <> 'information_schema';

-- lineage.csv
SELECT workspace_id, entity_type, entity_id,
       source_table_full_name, source_type,
       aggregate(
         array_sort(array_distinct(regexp_extract_all(source_path, '(?i)https?://[A-Za-z0-9._@:$*%~-]+(?:/[A-Za-z0-9._@:$*%~-]+)?|://[A-Za-z0-9._@:$*%~-]+(?![A-Za-z0-9._@:$*%~<-])|(?:dbfs:/*|/dbfs|(?<![A-Za-z0-9._@:$*%~>/-]))/mnt/[A-Za-z0-9._@:$*%~-]+', 0)),
           (a, b) -> length(b) - length(a)),
         source_path,
         (t, s) -> replace(t, s, concat(regexp_extract(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', 1), '<storage-',
           left(sha2(concat('<any text only you know>', lower(regexp_replace(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', ''))), 256), 10), '>'))) AS source_path,
       target_table_full_name, target_type,
       aggregate(
         array_sort(array_distinct(regexp_extract_all(target_path, '(?i)https?://[A-Za-z0-9._@:$*%~-]+(?:/[A-Za-z0-9._@:$*%~-]+)?|://[A-Za-z0-9._@:$*%~-]+(?![A-Za-z0-9._@:$*%~<-])|(?:dbfs:/*|/dbfs|(?<![A-Za-z0-9._@:$*%~>/-]))/mnt/[A-Za-z0-9._@:$*%~-]+', 0)),
           (a, b) -> length(b) - length(a)),
         target_path,
         (t, s) -> replace(t, s, concat(regexp_extract(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', 1), '<storage-',
           left(sha2(concat('<any text only you know>', lower(regexp_replace(s, '(?i)^(https?://|://|(?:dbfs:/*|/dbfs)?/mnt/)', ''))), 256), 10), '>'))) AS target_path,
       created_by, first_seen, last_seen, events
FROM (
  SELECT workspace_id, entity_type, entity_id,
         source_table_full_name, source_type, source_path,
         target_table_full_name, target_type, target_path, created_by,
         MIN(event_time) AS first_seen, MAX(event_time) AS last_seen, COUNT(*) AS events
  FROM system.access.table_lineage
  WHERE event_date >= date_sub(current_date(), 365)
    AND (source_table_catalog IN ('<catalog_1>', '<catalog_2>') OR target_table_catalog IN ('<catalog_1>', '<catalog_2>'))
  GROUP BY ALL);

-- jobs.csv
WITH latest AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) AS rn
  FROM system.lakeflow.jobs
), scoped AS (
  SELECT DISTINCT workspace_id, entity_id AS job_id
  FROM system.access.table_lineage
  WHERE entity_type = 'JOB' AND event_date >= date_sub(current_date(), 365)
    AND (source_table_catalog IN ('<catalog_1>', '<catalog_2>') OR target_table_catalog IN ('<catalog_1>', '<catalog_2>'))
)
SELECT l.workspace_id, l.job_id, l.name, l.creator_user_name, l.run_as_user_name,
       l.paused, l.trigger_type, l.change_time
FROM latest l JOIN scoped s ON s.workspace_id = l.workspace_id AND s.job_id = l.job_id
WHERE l.rn = 1 AND l.delete_time IS NULL;

-- job_runs.csv
SELECT r.workspace_id, r.job_id, r.run_id, r.period_end_time, r.result_state
FROM system.lakeflow.job_run_timeline r
WHERE r.result_state IS NOT NULL
  AND r.period_end_time >= date_sub(current_date(), 365)
  AND (r.workspace_id, r.job_id) IN (
    SELECT DISTINCT workspace_id, entity_id FROM system.access.table_lineage
    WHERE entity_type = 'JOB' AND event_date >= date_sub(current_date(), 365)
      AND (source_table_catalog IN ('<catalog_1>', '<catalog_2>') OR target_table_catalog IN ('<catalog_1>', '<catalog_2>')));

-- inventory.csv
SELECT t.table_catalog, t.table_type, COUNT(*) AS objects,
       SUM(c.cols) AS columns
FROM system.information_schema.tables t
LEFT JOIN (SELECT table_catalog, table_schema, table_name, COUNT(*) AS cols
           FROM system.information_schema.columns GROUP BY ALL) c
  USING (table_catalog, table_schema, table_name)
WHERE t.table_schema <> 'information_schema'
GROUP BY ALL;

-- inventory_lineage.csv
SELECT COALESCE(target_table_catalog, source_table_catalog) AS catalog, COUNT(*) AS lineage_events
FROM system.access.table_lineage
WHERE event_date >= date_sub(current_date(), 365)
GROUP BY ALL;
