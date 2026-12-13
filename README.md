# University Research Laboratory & Equipment Management System

PostgreSQL 18 term project, Kıraç Polatkan (230303054), Arel University, Computer Engineering.

The database manages university laboratories and shared scientific equipment: people and
projects, inventory, training and authorization, reservations and actual usage, maintenance,
calibration, incidents, funding and usage charges, and an audit trail. PostgreSQL enforces the business rules. The launcher builds a
read-only HTML explorer with sample records, diagrams, triggers and tests.

## Final submission

- [Final report](docs/FINAL_REPORT.pdf) and [LaTeX source](docs/FINAL_REPORT.tex)
- [Current EER](docs/230303054_POLATKAN_EER_v2.pdf) and [measured query plans](docs/query_plans.txt)
- [Run instructions](HELP.txt) and [Git history](https://github.com/Gestusition/lab-equipment-db/commits/main/)

Open `output/diagrams.html` in the extracted submission or generate it with the launcher
in a fresh clone. The table browser starts at `inventory.hazardous_equipment` and
includes views, partitions and the test results. Sort or filter the snapshot offline.
To refresh an existing demo without rebuilding the database, run
`python tools/build_diagrams.py --port 5433 --db labdb` with psql on PATH.
Only export sample data. The snapshot contains all visible rows from project schemas.
The full launcher recreates its target database, so use a dedicated demo cluster.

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

- `docs/v1/`: original proposal and EER diagram (submitted October 2026)
- `docs/230303054_POLATKAN_Proposal_v2.pdf`: revised proposal (source: `docs/proposal_v2/`)
- `docs/230303054_POLATKAN_EER_v2.pdf`: extended EER with an overview + one page per module,
  generated by `python docs/eer/build_eer.py <out.pdf> <chrome.exe>`
- `docs/design.md`: EER → relational mapping, functional dependencies, normal forms, rule mechanisms
