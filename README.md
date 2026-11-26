# Tie-Out: exam practice for Data Analytics in Accounting

Assignment for **AI in Accounting and Business** (SDU Business School), Practice Website Case.
Author: Diogo Lacerda.

A static practice website for students taking the SDU course *Data Analytics in Accounting*. It covers
both parts of the oral exam:

- **Data manipulation:** 262 Excel and SQL questions built from the course cases (NYC film permits,
  ETL cases 3 and 4, IntegrateCo payroll, CS50 songs and movies, Chinook, OSU P-cards). They are
  combined into 160 timed exams (two Excel and three SQL questions, 8 minutes).
- **Data interpretation:** 16 regression exams fitted on the restaurant case data (prediction 7 days
  ahead, temperature, game day, a quadratic term and an interaction). Each exam is timed at 5 minutes
  and has model answers.

## The added functionality: the tie-out check

Every question has an answer key computed by script from the same files students download.

- **Excel:** students enter the result's control figures (record count, control total, key item).
  Each figure gets a tick or a cross. Both `1,234.56` and `1.234,56` are accepted.
- **SQL:** the student's query runs in the browser ([sql.js](https://github.com/sql-js/sql.js),
  SQLite in WebAssembly) on the same database file. Its result is compared with a reference result:
  columns, rows, values (with tolerance and in any column order) and, where required, sort order.
- **Mistake diagnosis:** for 125 questions the build script also computes what common mistakes produce
  on the real data. Examples: day/month swapped dates from a Danish-locale import, `RIGHT(Job,3)` on
  suffixed job codes, a PreparerID lookup without BusinessUnitID, refunds left in P-card totals, a
  missing `DISTINCT`. When a wrong answer matches one of them, the site names the cause.
- **Working papers:** progress, weak skills and the mistakes a student made are kept in
  `localStorage` (nothing leaves the browser).

## Structure

```
index.html, assets/       the site (vanilla JS, no build step)
assets/vendor/            sql.js 1.10.3 (MIT)
data/bank.json            generated question bank, answer keys, exams
data/interpretation.json  generated regression exams
datasets/                 course files offered for download (movies.db and pcards.db are reduced practice copies)
tools/                    Python scripts that generate everything above
```

## Rebuild

```bash
pip install pandas openpyxl numpy scipy
python tools/prepare_datasets.py "<path to the course materials folder>"
python tools/build_bank.py
python tools/build_interpretation.py
python -m http.server   # then open http://localhost:8000
```

The `movies.db` copy keeps movies with at least 2,000 votes. The `pcards.db` copy keeps 2013–2014
transactions for a fixed random 25% of cardholders. These reductions let both files load in the
browser, and all answers are computed on these copies.
