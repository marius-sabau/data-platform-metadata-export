-- ===========================================================================
-- Oracle Database metadata export (read-only)
-- ===========================================================================
--
-- What it does
--   Reads the data dictionary (ALL_* views) for the schemas you list and
--   writes one CSV file per view. It reads table and column definitions,
--   keys, view and PL/SQL source text, scheduler job definitions and job run
--   history. It never selects from your own tables, so no business records
--   (invoices, balances, customers) are read or written.
--
-- What it needs
--   Oracle Database 12c or later, and SQL*Plus 12.2 or later (for SET MARKUP CSV), or SQLcl.
--   A database account that can see the schemas you list: the schema owner,
--   or a read-only account granted READ on their tables and views (and
--   EXECUTE or DEBUG on their PL/SQL, so its source shows in ALL_SOURCE).
--   ALL_* views only list objects that account has privileges on. Anything it
--   can't see is simply missing from the export. Your DBA may prefer a
--   dedicated account for this.
--
-- How to run
--   1. Create an empty folder for the output and start SQL*Plus there:
--        cd metadata_export/oracle_db
--        sqlplus readonly_user@FINDW @export_oracle_metadata.sql
--   2. When asked for SCHEMAS, give an upper-case, quoted, comma separated
--      list, for example:  'FINDW','FINSTG'
--   3. When asked for LOOKBACK_DAYS, press Enter for 400 days of job history.
--
-- Output (all CSV, header row first)
--   tables.csv, columns.csv, constraints.csv, views.csv, source.csv,
--   dependencies.csv, external_locations.csv, scheduler_jobs.csv,
--   scheduler_programs.csv, job_runs.csv, inventory.csv, export_info.csv
--
-- Please review before sending
--   scheduler_jobs.csv and scheduler_programs.csv contain the job action text.
--   For PL/SQL jobs that is a procedure call. For EXECUTABLE jobs it can hold
--   command-line arguments: check that column if you use those.
-- ===========================================================================

SET ECHO OFF
SET VERIFY OFF
SET FEEDBACK OFF
SET TERMOUT ON
SET TRIMSPOOL ON
SET PAGESIZE 0
SET LONG 2000000
SET LONGCHUNKSIZE 2000000
SET LINESIZE 32767

ACCEPT SCHEMAS CHAR PROMPT 'Schemas to export (e.g. ''FINDW'',''FINSTG''): '
ACCEPT LOOKBACK_DAYS NUMBER DEFAULT 400 PROMPT 'Days of job run history [400]: '

-- Session-only date formats so every file uses the same ISO dates (changes nothing stored).
ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_TZ_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SSTZH:TZM';

SET MARKUP CSV ON QUOTE ON

PROMPT Exporting tables...
SPOOL tables.csv
SELECT owner, table_name, num_rows, blocks, avg_row_len, last_analyzed,
       partitioned, temporary
  FROM all_tables
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, table_name;
SPOOL OFF

PROMPT Exporting columns...
SPOOL columns.csv
SELECT c.owner, c.table_name, c.column_name, c.column_id, c.data_type,
       c.data_length, c.data_precision, c.data_scale, c.nullable,
       o.object_type
  FROM all_tab_columns c
  JOIN all_objects o
    ON o.owner = c.owner AND o.object_name = c.table_name
   AND o.object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW')
 WHERE c.owner IN (&SCHEMAS)
 ORDER BY c.owner, c.table_name, c.column_id;
SPOOL OFF

PROMPT Exporting keys...
SPOOL constraints.csv
SELECT k.owner, k.table_name, k.constraint_name, k.constraint_type,
       kc.column_name, kc.position,
       r.owner AS r_owner, r.table_name AS r_table_name,
       rc.column_name AS r_column_name, k.status
  FROM all_constraints k
  JOIN all_cons_columns kc
    ON kc.owner = k.owner AND kc.constraint_name = k.constraint_name
  LEFT JOIN all_constraints r
    ON r.owner = k.r_owner AND r.constraint_name = k.r_constraint_name
  LEFT JOIN all_cons_columns rc
    ON rc.owner = r.owner AND rc.constraint_name = r.constraint_name
   AND rc.position = kc.position
 WHERE k.owner IN (&SCHEMAS)
   AND k.constraint_type IN ('P', 'U', 'R')
 ORDER BY k.owner, k.table_name, k.constraint_name, kc.position;
SPOOL OFF

PROMPT Exporting view definitions...
-- TEXT is a LONG, and SQL*Plus writes a LONG to CSV without its closing quote, so the function
-- inside this query (nothing is created in the database) returns the same text as a CLOB.
SPOOL views.csv
WITH FUNCTION view_text(p_owner VARCHAR2, p_view VARCHAR2) RETURN CLOB IS
  cur    INTEGER := DBMS_SQL.OPEN_CURSOR;
  found  INTEGER;
  part   VARCHAR2(32767);
  length_read INTEGER;
  position    INTEGER := 0;
  whole  CLOB;
BEGIN
  DBMS_SQL.PARSE(cur, 'SELECT text FROM all_views WHERE owner = :o AND view_name = :v', DBMS_SQL.NATIVE);
  DBMS_SQL.BIND_VARIABLE(cur, ':o', p_owner);
  DBMS_SQL.BIND_VARIABLE(cur, ':v', p_view);
  DBMS_SQL.DEFINE_COLUMN_LONG(cur, 1);
  found := DBMS_SQL.EXECUTE_AND_FETCH(cur);
  WHILE found > 0 LOOP
    DBMS_SQL.COLUMN_VALUE_LONG(cur, 1, 8000, position, part, length_read);
    EXIT WHEN length_read = 0;
    whole := whole || part;
    position := position + length_read;
  END LOOP;
  DBMS_SQL.CLOSE_CURSOR(cur);
  RETURN whole;
END;
SELECT owner, view_name, view_text(owner, view_name) AS text
  FROM all_views
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, view_name
/
SPOOL OFF

PROMPT Exporting PL/SQL source (procedures, packages, functions, triggers)...
SPOOL source.csv
SELECT owner, name, type, line, text
  FROM all_source
 WHERE owner IN (&SCHEMAS)
   AND type IN ('PROCEDURE', 'FUNCTION', 'PACKAGE BODY', 'TRIGGER')
 ORDER BY owner, name, type, line;
SPOOL OFF

PROMPT Exporting object dependencies...
SPOOL dependencies.csv
SELECT owner, name, type, referenced_owner, referenced_name,
       referenced_type, referenced_link_name
  FROM all_dependencies
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, name;
SPOOL OFF

PROMPT Exporting external table file locations (names only, the files are not opened)...
-- For files in cloud storage this is the full address. package_export.py replaces the bucket name with a code.
SPOOL external_locations.csv
SELECT owner, table_name, location, directory_name
  FROM all_external_locations
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, table_name;
SPOOL OFF

PROMPT Exporting scheduler jobs...
SPOOL scheduler_jobs.csv
SELECT owner, job_name, job_type, job_action, program_owner, program_name,
       enabled, state, last_start_date, next_run_date
  FROM all_scheduler_jobs
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, job_name;
SPOOL OFF

SPOOL scheduler_programs.csv
SELECT owner, program_name, program_type, program_action, enabled
  FROM all_scheduler_programs
 WHERE owner IN (&SCHEMAS)
 ORDER BY owner, program_name;
SPOOL OFF

PROMPT Exporting job run history (status and timing only)...
SPOOL job_runs.csv
SELECT owner, job_name, status, actual_start_date, run_duration
  FROM all_scheduler_job_run_details
 WHERE owner IN (&SCHEMAS)
   AND actual_start_date >= SYSTIMESTAMP - NUMTODSINTERVAL(&LOOKBACK_DAYS, 'DAY')
 ORDER BY owner, job_name, actual_start_date;
SPOOL OFF

PROMPT Counting objects across all schemas this account can see (for the estimate)...
-- Without the schemas that come with every Oracle Database.
SPOOL inventory.csv
SELECT owner, object_type, COUNT(*) AS objects
  FROM all_objects
 WHERE object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW', 'PROCEDURE',
                       'PACKAGE BODY', 'FUNCTION', 'JOB')
   AND owner NOT IN (SELECT username FROM all_users WHERE oracle_maintained = 'Y')
 GROUP BY owner, object_type
 ORDER BY owner, object_type;
SPOOL OFF

SPOOL export_info.csv
SELECT 'oracle_db' AS source,
       SYS_CONTEXT('USERENV', 'DB_NAME') AS database_name,
       TO_CHAR(SYSTIMESTAMP, 'YYYY-MM-DD"T"HH24:MI:SSTZH:TZM') AS exported_at,
       REPLACE(q'[&SCHEMAS]', '''', '') AS schemas,
       &LOOKBACK_DAYS AS lookback_days
  FROM dual;
SPOOL OFF

SET MARKUP CSV OFF
PROMPT Done. Send the CSV files in this folder (see HOW-TO.md).
EXIT
