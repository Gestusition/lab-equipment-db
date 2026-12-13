# University Research Laboratory & Equipment Management System

PostgreSQL 18 term project, Kıraç Polatkan (230303054), Arel University, Computer Engineering.

Can two researchers book the same instrument at the same time? PostgreSQL checks the
reservation window, project membership, training and calibration before a booking can
go ahead. The database also tracks equipment transfers, service history and usage charges.

**37 tables** · **20 views** · **65 foreign keys** · **50 triggers** · **111 SQL tests passed**

[Final report](docs/FINAL_REPORT.pdf) · [EER diagram](docs/230303054_POLATKAN_EER_v2.pdf) · [Report TeX](docs/FINAL_REPORT.tex) · [EER TeX](docs/230303054_POLATKAN_EER_v2.tex) · [Run guide](HELP.txt) · [Git history](https://github.com/Gestusition/lab-equipment-db/commits/main/)

![Table browser showing all four rows of inventory.hazardous_equipment with column types and keys](docs/screenshots/table-browser.png)

## Explore the database

In the **submission ZIP**, extract the folder and open `output/diagrams.html` directly.
In a **GitHub clone**, [run the launcher](#running) to create the page. It opens in your
browser after the database loads. Each screenshot below links to the full-size image.

1. Select **inventory** and **hazardous_equipment**. Filter by `laser` to find equipment 4.
   Clear the filter, then select a column heading to reverse the sort order.
2. Select **booking** and **reservation**. Page through 22 reservations. Compare them
   with the 11 actual sessions in **usage_log**.
3. Open **EER overview** to see how the six modules connect. Choose a relational
   diagram and click a table to trace its foreign keys.

[![EER overview of the six laboratory modules and their relationships](docs/screenshots/eer.png)](docs/screenshots/eer.png)

### Follow a booking rule

Open **Triggers** and look for `release_slot`. Cancelling or rejecting a booking
calls the waiting-list function. **Test 68** checks that the waiting entry was promoted.
**Tests 110 and 111** use concurrent connections to contest a booking and a training seat.

| Trigger definitions | SQL test results |
| --- | --- |
| [![Trigger events, conditions and functions](docs/screenshots/triggers.png)](docs/screenshots/triggers.png) | [![Expected and observed outcomes including both concurrency tests](docs/screenshots/test-results.png)](docs/screenshots/test-results.png) |

### Refresh the data after editing in pgAdmin

The table browser is a read-only snapshot. With `psql` on PATH and the demo server
running, refresh the HTML without dropping or recreating the database.

```sh
python tools/build_diagrams.py --port 5433 --db labdb
```

Use `python3` on macOS or Linux. Only export sample data. The HTML includes the
records visible to the exporting account. The full launcher recreates its target
database, so use a dedicated demo cluster.

## Modules

Each module is its own PostgreSQL schema and its own script, loaded in dependency order.

| # | Schema      | Script                     | Contents |
|---|-------------|----------------------------|----------|
| 0 | `public`    | `sql/00_setup.sql`         | Extensions, shared enum types and helper functions |
| 1 | `org`       | `sql/01_org.sql`           | Departments, laboratories, persons (overlapping specialization), advising, projects, membership |
| 2 | `inventory` | `sql/02_inventory.sql`     | Category tree, equipment (two specializations), components (weak entity), transfers, consumables |
| 3 | `training`  | `sql/03_training.sql`      | Courses, sessions, attendance, ternary authorization |
| 4 | `booking`   | `sql/04_booking.sql`       | Reservations with approval workflow, waitlist, usage logs |
| 5 | `service`   | `sql/05_service.sql`       | Maintenance (preventive / corrective), incidents, calibration |
| 6 | `finance`   | `sql/06_finance.sql`       | Equipment owner (category / union type), grants, rate cards, charges |
| 7 | `audit`     | `sql/07_audit.sql`         | Partitioned change log, history protection, roles, row-level security |
| 8 | `report`    | `sql/08_reports.sql`       | Reporting views, materialized view, recursive and window queries |
| 9 | -           | `sql/09_indexes.sql`       | Indexes chosen from access patterns |

Data and tests: `sql/90_seed.sql` (sample data), `tests/95_tests.sql` (positive, negative and
concurrency tests with recorded expected vs. observed outcomes).

## Running

One command does everything, from the project folder, on any supported operating system:

| System | Command |
|---|---|
| Windows (PowerShell) | `.\run` |
| Windows (cmd) | `run` |
| macOS / Linux (and Git Bash) | `./run` |

All three launchers call `tools/run.py`, which detects the operating system and finds PostgreSQL
itself (Windows: `Program Files\PostgreSQL\*`; macOS: Homebrew `postgresql@*`, Postgres.app, EDB;
Linux: `/usr/lib/postgresql/*`, `/usr/pgsql-*`, or `PATH`). Requirements: PostgreSQL 18 (server
and contrib) and Python 3.8+. On Linux run it as a normal user, not root.

It starts a private PostgreSQL cluster in `.pgdata/` (port 5433, created on first run), recreates
`labdb`, runs every module, the seed, the tests and the EXPLAIN evidence while showing each step,
prints the object inventory, row counts and every report view, and regenerates all diagrams into
`output/diagrams.html` (EER pages + relational diagrams read from the live catalog + test results);
no PDF is regenerated. Options (either spelling): `--skip-explain` / `-SkipExplain`, `--quiet`,
`--no-open`, `--external` (use an existing server via `PGHOST`/`PGPORT`/`PGUSER`), `--port N`,
`--database NAME`, `--stop` (stop the private cluster), `--help`.

Manually:

```powershell
createdb labdb
psql -d labdb -v ON_ERROR_STOP=1 -f run_all.sql
```

`run_all.sql` rebuilds every schema from scratch, loads the seed data and runs the test suite.
The final query prints the test summary (currently 111 / 111 passing on PostgreSQL 18).
The two concurrency tests open a second connection with `dblink`; if that connection cannot
authenticate (no trust or `.pgpass` entry), they are recorded as `skipped`.

`tests/96_explain.sql` adds 200 000 generated reservations inside a transaction, prints the query
plans with and without each index, and rolls back.

## Documents

- [Final report](docs/FINAL_REPORT.pdf) with [editable LaTeX](docs/FINAL_REPORT.tex) and [recorded query plans](docs/query_plans.txt)
- [Midterm proposal and original EER](https://github.com/Gestusition/lab-equipment-db/tree/main/docs/v1)

- [Revised proposal](https://github.com/Gestusition/lab-equipment-db/blob/main/docs/230303054_POLATKAN_Proposal_v2.pdf)
- `docs/230303054_POLATKAN_EER_v2.pdf`: extended EER with an overview + one page per module,
  compiled from the [editable TikZ source](docs/230303054_POLATKAN_EER_v2.tex).

### Compile the EER separately

Run `pdflatex -halt-on-error 230303054_POLATKAN_EER_v2.tex` inside `docs/`.
The file contains all seven drawings and needs no external images or previous PDF.
Use a TeX distribution with TikZ, geometry and Helvetica (PSNFSS).

To synchronize the drawing with changes to the Python model, run
`python docs/eer/export_tex.py` from the repository root before compiling.
This regenerates the TeX file and replaces direct edits to it.
- `docs/design.md`: EER → relational mapping, functional dependencies, normal forms, rule mechanisms
