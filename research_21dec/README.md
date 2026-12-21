Research scripts for the R-115 SUE test (owner order 21 Dec 2026 21:39 IST). RESEARCH ONLY: nothing in the live engine imports this directory.

Inputs (exported from the swing database through the Supabase connector; the workspace shell cannot reach the database host):
- `data/sue.csv`: `swing.sue_quarterly` joined with the symbol's quarter position `rn` (row_number over distinct quarter-length periods in `swing.results_filings`; SUE-eligible = rn >= 9).
- `bhav/px_*.csv`: `swing.bhav_px` unnested (`symbol,series,date,open,close,prev_close,volume`; date = month + day - 1).
- `data/events_results.csv`: `swing.events_calendar` rows with event_type = 'results' (symbol, date).
- `data/symbols.csv`: symbol, industry, in_nifty500 (the 556-name universe table).

Run: `python3 -I prep_panel.py <bhav_dir> <workdir>/out/panel.npz` then `python3 -I sue_test.py <workdir> <report.md>` (seconds; `SUE_SEED` changes the control sampling, default 115).
Design, declared before the run, is in the docstring of `sue_test.py`. Result: `sue_report_21dec.md` (project doc `claude/sue_test_r115_21dec.md`).
