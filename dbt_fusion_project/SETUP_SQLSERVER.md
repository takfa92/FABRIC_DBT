# dbt-core SQL Server Setup

This project is configured for `dbt-core` + `dbt-sqlserver` using:

- Server: `Takfa92i`
- Database: `FABRIC`
- Profile name: `dbt_fusion_project`
- Profile file: `.dbt/profiles.yml`

## Use dbt-core (not dbt-fusion)

From `dbt_fusion_project`:

```bat
dbt-core.cmd run

:: Equivalent explicit form
dbt-core.cmd --version
dbt-core.cmd debug --project-dir . --profiles-dir .dbt
dbt-core.cmd deps --project-dir . --profiles-dir .dbt
dbt-core.cmd parse --project-dir . --profiles-dir .dbt
dbt-core.cmd seed --project-dir . --profiles-dir .dbt
dbt-core.cmd run --project-dir . --profiles-dir .dbt
```

## Important

- `dbt` in PATH points to `dbt-fusion`, which does not support `sqlserver`.
- Use `dbt-core.cmd` (or `.venv\Scripts\dbt.exe`) for SQL Server work.
- First execution requires `dbt-core.cmd seed ...` to create `dbo_raw.raw_*` tables.

## Web UI (dbt + SQL tables)

From `dbt_fusion_project`:

```bat
start-ui.cmd
```

Then open `http://127.0.0.1:8501`.

If 8501 is busy, `start-ui.cmd` automatically uses 8502 then 8503.

The UI provides:

- dbt command runner (quick actions + custom command for all dbt features)
- targeted run builder (choose operation + target by model/source name, file path, or unique id)
- artifact browser (`manifest.json`, `run_results.json`)
- SQL Server explorer (schemas/tables/views, preview, custom SQL query runner)

If `start-ui.cmd` says port 8501 is already used, stop current UI and restart:

```bat
stop-ui.cmd
start-ui.cmd
```

## Desktop App (Python)

From `dbt_fusion_project`:

```bat
start-desktop.cmd
```

Desktop app (simple selector) features:

- exact file list (`models/*.sql`, `seeds/*.csv`, `macros/*.sql`)
- exact SQL table/view list from your database
- choose operation (`run`, `test`, `build`, `compile`, `show`, `ls`, `seed`, `snapshot`)
- run directly on selected file (`--select path:...`)
- run directly on selected table name (`--select <table_name>`)
- SQL preview (`TOP 100`) on selected table/view
