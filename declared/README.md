# declared/

These three files hold what your organisation *says* about its data: documented flows,
owners and business definitions (architecture.txt), which team each account belongs to
(teams.csv), and where Fusion extracts land (landing_map.csv).

All three are optional. Without them an assessment can still find duplication, dead jobs,
extracts nobody reads and schema problems. With them it can also show where the
documentation and the running systems disagree.

If another scheduler runs your loads (Control-M, ODI, Autosys), you can add its run
history as `runtime_extra.log`, one line per run:

    2026-12-13 02:00 job=load_ap_invoices status=success team=finance-bi
