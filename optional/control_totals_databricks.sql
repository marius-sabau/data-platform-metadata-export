-- OPTIONAL. Not part of the metadata export. Run it only if you agree to share totals.
--
-- Reconciliation totals: one number per object, period and measure (sums and counts).
-- These are aggregates of business data, not records. Edit the list to your tables and
-- download the result as control_totals_databricks.csv.
-- Output columns: system, object, period, measure, value

SELECT 'databricks' AS system, 'fin_prod.silver.gl_balance' AS object, period_name AS period,
       'period_net' AS measure, SUM(COALESCE(period_net_dr, 0) - COALESCE(period_net_cr, 0)) AS value
FROM fin_prod.silver.gl_balance
WHERE actual_flag = 'A'
GROUP BY period_name
UNION ALL
SELECT 'databricks', 'fin_prod.silver.ap_invoice', upper(date_format(invoice_date, 'MMM-yy')),
       'invoice_count', COUNT(*)
FROM fin_prod.silver.ap_invoice
GROUP BY upper(date_format(invoice_date, 'MMM-yy'));
