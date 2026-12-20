-- OPTIONAL. Not part of the metadata export. Run it only if you agree to share totals.
--
-- Reconciliation totals: one number per object, period and measure (sums and counts),
-- so you can check whether copies of the same finance data agree.
-- These are aggregates of business data, not records. Edit the list to your objects.
-- Output columns: system, object, period, measure, value  (save as control_totals_oracle.csv)

SET MARKUP CSV ON QUOTE ON
SET FEEDBACK OFF
SPOOL control_totals_oracle.csv

SELECT 'oracle_db' AS system, 'findw.gl_balances' AS object, period_name AS period,
       'period_net' AS measure, SUM(NVL(period_net_dr, 0) - NVL(period_net_cr, 0)) AS value
  FROM findw.gl_balances
 WHERE actual_flag = 'A'
 GROUP BY period_name
UNION ALL
SELECT 'oracle_db', 'findw.ap_invoices', TO_CHAR(invoice_date, 'MON-YY'),
       'invoice_count', COUNT(*)
  FROM findw.ap_invoices
 GROUP BY TO_CHAR(invoice_date, 'MON-YY');

SPOOL OFF
EXIT
