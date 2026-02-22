from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd
import pyodbc
import streamlit as st
import yaml


PROJECT_DIR = Path(__file__).resolve().parent
DBT_EXE = PROJECT_DIR / ".venv" / "Scripts" / "dbt.exe"
PROFILE_NAME = "dbt_fusion_project"
PROFILE_PATH = PROJECT_DIR / ".dbt" / "profiles.yml"
TARGET_DIR = PROJECT_DIR / "target"

ENV_VAR_PATTERN = re.compile(
    r"""\{\{\s*env_var\(\s*'([^']+)'\s*(?:,\s*'([^']*)'\s*)?\)\s*\}\}"""
)


def resolve_profile_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    match = ENV_VAR_PATTERN.fullmatch(value)
    if not match:
        return value
    var_name = match.group(1)
    default_value = match.group(2) or ""
    return os.getenv(var_name, default_value)


def load_profile_output(profile_name: str = PROFILE_NAME) -> dict[str, Any]:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"profiles.yml not found: {PROFILE_PATH}")

    with PROFILE_PATH.open("r", encoding="utf-8") as handle:
        all_profiles = yaml.safe_load(handle) or {}

    if profile_name not in all_profiles:
        raise KeyError(f"Profile '{profile_name}' not found in {PROFILE_PATH}")

    profile = all_profiles[profile_name] or {}
    target_name = profile.get("target")
    outputs = profile.get("outputs", {})
    if not target_name or target_name not in outputs:
        raise ValueError(
            f"Target '{target_name}' is missing in profile '{profile_name}' outputs"
        )

    raw_output = outputs[target_name] or {}
    resolved_output = {
        key: resolve_profile_value(value) for key, value in raw_output.items()
    }
    resolved_output["target_name"] = target_name
    return resolved_output


def bool_to_odbc(value: Any, default: bool) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if value is None:
        return "yes" if default else "no"
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "y"}:
        return "yes"
    if normalized in {"0", "false", "no", "n"}:
        return "no"
    return "yes" if default else "no"


def build_connection_string(output: dict[str, Any]) -> str:
    driver = output.get("driver", "ODBC Driver 17 for SQL Server")
    server = str(output.get("server", "")).strip()
    port = output.get("port")
    database = output.get("database")
    user = output.get("user")
    password = output.get("password")

    if not server:
        raise ValueError("Missing 'server' in profile output")

    if port and "," not in server and ":" not in server:
        server = f"{server},{port}"

    encrypt = bool_to_odbc(output.get("encrypt"), default=False)
    trust_cert = bool_to_odbc(
        output.get("trust_cert", output.get("trust_server_certificate")), default=True
    )

    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server}",
        f"DATABASE={database}",
        f"Encrypt={encrypt}",
        f"TrustServerCertificate={trust_cert}",
        "Connection Timeout=15",
    ]

    if user and password:
        parts.append(f"UID={user}")
        parts.append(f"PWD={password}")
    else:
        parts.append("Trusted_Connection=yes")

    return ";".join(parts) + ";"


def get_connection(output: dict[str, Any]) -> pyodbc.Connection:
    conn_str = build_connection_string(output)
    return pyodbc.connect(conn_str)


def run_dbt_command(args_text: str) -> dict[str, Any]:
    args_text = args_text.strip()
    if not DBT_EXE.exists():
        return {
            "ok": False,
            "return_code": -1,
            "command": f"{DBT_EXE} {args_text}",
            "stdout": "",
            "stderr": f"dbt executable not found at: {DBT_EXE}",
            "duration": 0.0,
        }

    try:
        args = shlex.split(args_text, posix=False) if args_text else []
    except ValueError as exc:
        return {
            "ok": False,
            "return_code": -1,
            "command": args_text,
            "stdout": "",
            "stderr": f"Invalid command arguments: {exc}",
            "duration": 0.0,
        }

    cmd = [str(DBT_EXE), *args]
    env = os.environ.copy()
    env["DBT_PROJECT_DIR"] = str(PROJECT_DIR)
    env["DBT_PROFILES_DIR"] = str(PROJECT_DIR / ".dbt")
    env["DBT_DISABLE_VERSION_CHECK"] = "1"
    for proxy_key in [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "GIT_HTTP_PROXY",
        "GIT_HTTPS_PROXY",
    ]:
        if env.get(proxy_key, "").strip().lower() == "http://127.0.0.1:9":
            env[proxy_key] = ""

    start = time.perf_counter()
    process = subprocess.run(
        cmd,
        cwd=PROJECT_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    duration = time.perf_counter() - start

    return {
        "ok": process.returncode == 0,
        "return_code": process.returncode,
        "command": " ".join(cmd),
        "stdout": process.stdout,
        "stderr": process.stderr,
        "duration": duration,
        "args_text": args_text,
    }


def read_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def selector_catalog_from_manifest(manifest: dict[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, str]] = []

    for unique_id, node in (manifest.get("nodes") or {}).items():
        resource_type = str(node.get("resource_type", ""))
        if resource_type not in {"model", "seed", "snapshot", "test"}:
            continue
        name = str(node.get("name", ""))
        file_path = str(node.get("original_file_path", ""))
        rows.append(
            {
                "resource_type": resource_type,
                "name": name,
                "file_path": file_path,
                "selector_name": name,
                "selector_path": f"path:{file_path}" if file_path else "",
                "selector_unique_id": str(unique_id),
                "label": f"{resource_type} | {name} | {file_path}",
            }
        )

    for unique_id, source in (manifest.get("sources") or {}).items():
        source_name = str(source.get("source_name", ""))
        table_name = str(source.get("name", ""))
        selector_name = f"source:{source_name}.{table_name}"
        file_path = str(source.get("original_file_path", ""))
        rows.append(
            {
                "resource_type": "source",
                "name": table_name,
                "file_path": file_path,
                "selector_name": selector_name,
                "selector_path": f"path:{file_path}" if file_path else "",
                "selector_unique_id": str(unique_id),
                "label": f"source | {selector_name} | {file_path}",
            }
        )

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows).sort_values(["resource_type", "name"]).reset_index(
        drop=True
    )


def quote_identifier(identifier: str) -> str:
    return "[" + identifier.replace("]", "]]") + "]"


def fetch_dataframe(
    connection: pyodbc.Connection, sql: str, max_rows: int = 1000
) -> tuple[pd.DataFrame, int, bool]:
    cursor = connection.cursor()
    cursor.execute(sql)
    if cursor.description is None:
        affected = cursor.rowcount
        connection.commit()
        return pd.DataFrame(), affected, False

    columns = [col[0] for col in cursor.description]
    rows = cursor.fetchmany(max_rows)
    df = pd.DataFrame.from_records(rows, columns=columns)
    return df, len(df), True


def list_objects(output: dict[str, Any]) -> pd.DataFrame:
    sql = """
    SELECT
        s.name AS schema_name,
        t.name AS object_name,
        'TABLE' AS object_type
    FROM sys.tables AS t
    INNER JOIN sys.schemas AS s ON t.schema_id = s.schema_id

    UNION ALL

    SELECT
        s.name AS schema_name,
        v.name AS object_name,
        'VIEW' AS object_type
    FROM sys.views AS v
    INNER JOIN sys.schemas AS s ON v.schema_id = s.schema_id

    ORDER BY schema_name, object_type, object_name;
    """
    with get_connection(output) as connection:
        df, _, _ = fetch_dataframe(connection, sql, max_rows=5000)
    return df


def init_state() -> None:
    if "dbt_history" not in st.session_state:
        st.session_state["dbt_history"] = []
    if "last_dbt_result" not in st.session_state:
        st.session_state["last_dbt_result"] = None
    if "pending_dbt_command" not in st.session_state:
        st.session_state["pending_dbt_command"] = None
    if "db_objects" not in st.session_state:
        st.session_state["db_objects"] = pd.DataFrame()


def queue_dbt_command(args_text: str) -> None:
    st.session_state["pending_dbt_command"] = args_text.strip()


def execute_pending_command_if_any() -> None:
    pending = st.session_state.get("pending_dbt_command")
    if not pending:
        return

    with st.spinner(f"Running dbt command: {pending}"):
        result = run_dbt_command(pending)

    st.session_state["last_dbt_result"] = result
    st.session_state["dbt_history"] = [
        {
            "command": pending,
            "ok": result["ok"],
            "return_code": result["return_code"],
            "duration_s": round(result["duration"], 2),
        },
        *st.session_state["dbt_history"],
    ][:25]
    st.session_state["pending_dbt_command"] = None


def main() -> None:
    st.set_page_config(page_title="dbt SQL Control", layout="wide", page_icon=":toolbox:")
    init_state()
    execute_pending_command_if_any()

    st.title("dbt SQL Server Control Center")
    st.caption(
        f"Project: `{PROJECT_DIR}`  |  Profile: `{PROFILE_PATH}`  |  dbt executable: `{DBT_EXE}`"
    )

    with st.sidebar:
        st.subheader("Quick dbt Actions")
        quick_actions = [
            ("Debug", "debug"),
            ("Deps", "deps"),
            ("Seed", "seed"),
            ("Run", "run"),
            ("Test", "test"),
            ("Build", "build"),
            ("Parse", "parse"),
            ("Compile", "compile"),
            ("Snapshot", "snapshot"),
            ("Source Freshness", "source freshness"),
            ("Docs Generate", "docs generate"),
        ]
        for label, command in quick_actions:
            if st.button(label, use_container_width=True):
                queue_dbt_command(command)
                st.rerun()

        st.markdown("---")
        st.write("Any dbt command is supported through custom command input.")

    tab_dbt, tab_artifacts, tab_sql = st.tabs(
        ["dbt Commands", "Artifacts", "SQL Tables"]
    )

    with tab_dbt:
        st.subheader("Run Any dbt Command")
        default_command = st.session_state.get("last_custom_command", "run")
        custom_command = st.text_input(
            "dbt command arguments (without the leading 'dbt')",
            value=default_command,
            help="Examples: run --select customers, test --select tag:daily, run-operation my_macro --args '{x: 1}'",
        )
        col_run, col_clear = st.columns([1, 1])
        with col_run:
            if st.button("Run Custom Command", type="primary", use_container_width=True):
                st.session_state["last_custom_command"] = custom_command
                queue_dbt_command(custom_command)
                st.rerun()
        with col_clear:
            if st.button("Clear Last Output", use_container_width=True):
                st.session_state["last_dbt_result"] = None
                st.rerun()

        st.markdown("### Targeted Run Builder")
        manifest_for_builder = read_json_if_exists(TARGET_DIR / "manifest.json")
        selector_catalog = (
            selector_catalog_from_manifest(manifest_for_builder)
            if manifest_for_builder
            else pd.DataFrame()
        )

        st.caption(
            "Choose an operation and target by model/source name or by file path. "
            "This builds the exact dbt command for you."
        )

        op_col, mode_col = st.columns([1, 1])
        with op_col:
            operation = st.selectbox(
                "Operation",
                options=[
                    "run",
                    "test",
                    "build",
                    "compile",
                    "show",
                    "seed",
                    "snapshot",
                    "ls",
                    "source freshness",
                ],
                key="builder_operation",
            )
        with mode_col:
            selector_mode = st.selectbox(
                "Target mode",
                options=["By name", "By file path", "By unique id"],
                key="builder_mode",
            )

        if selector_catalog.empty:
            st.info("No manifest detected for target picker. Run `parse` first.")
        else:
            column_name = {
                "By name": "selector_name",
                "By file path": "selector_path",
                "By unique id": "selector_unique_id",
            }[selector_mode]

            filtered_catalog = selector_catalog.copy()
            if selector_mode == "By file path":
                filtered_catalog = filtered_catalog[
                    filtered_catalog["selector_path"].str.len() > 0
                ]

            label_to_selector = {
                row["label"]: row[column_name]
                for _, row in filtered_catalog.iterrows()
                if str(row[column_name]).strip()
            }

            selected_labels = st.multiselect(
                "Targets",
                options=list(label_to_selector.keys()),
                key="builder_targets",
            )
            selected_selectors = [label_to_selector[label] for label in selected_labels]

            extra_args = st.text_input(
                "Extra args (optional)",
                value="",
                help="Example: --full-refresh, --vars \"{my_var: 1}\"",
                key="builder_extra_args",
            )

            command_parts = [operation]
            if selected_selectors:
                command_parts.append("--select")
                command_parts.extend(selected_selectors)
            if extra_args.strip():
                command_parts.append(extra_args.strip())

            built_command = " ".join(command_parts)
            st.code(f"dbt {built_command}", language="bash")
            if st.button("Run Built Command", use_container_width=True):
                queue_dbt_command(built_command)
                st.rerun()

        last_result = st.session_state.get("last_dbt_result")
        if last_result:
            st.markdown("### Last Command Result")
            status = "SUCCESS" if last_result["ok"] else "FAILED"
            st.write(
                f"Status: **{status}** | Return code: `{last_result['return_code']}` | Duration: `{last_result['duration']:.2f}s`"
            )
            st.code(last_result["command"], language="bash")

            if last_result["stdout"]:
                st.markdown("**stdout**")
                st.code(last_result["stdout"], language="text")
            if last_result["stderr"]:
                st.markdown("**stderr**")
                st.code(last_result["stderr"], language="text")

            combined_output = (last_result.get("stdout", "") + "\n" + last_result.get("stderr", "")).lower()
            if (
                "encryption not supported on the client" in combined_output
                or "ssl provider" in combined_output
                or "(-2146893042)" in combined_output
            ):
                st.error(
                    "Connection failed in this execution context (ODBC/TLS security package). "
                    "Run the UI and dbt commands from your local terminal session using "
                    "`start-ui.cmd` or `dbt-core.cmd`, not from a restricted/sandboxed shell."
                )
                st.code(
                    "dbt-core.cmd debug\n"
                    "dbt-core.cmd run --select customers\n"
                    "dbt-core.cmd run --select path:models/marts/customers.sql",
                    language="bash",
                )

        history = st.session_state.get("dbt_history", [])
        if history:
            st.markdown("### History (latest 25)")
            st.dataframe(pd.DataFrame(history), use_container_width=True)

    with tab_artifacts:
        st.subheader("Project Artifacts")

        manifest = read_json_if_exists(TARGET_DIR / "manifest.json")
        run_results = read_json_if_exists(TARGET_DIR / "run_results.json")

        if not manifest:
            st.warning(
                "manifest.json not found. Run `dbt parse` or `dbt run` from the Commands tab."
            )
        else:
            nodes = manifest.get("nodes", {})
            resource_counts: dict[str, int] = {}
            for node in nodes.values():
                resource_type = node.get("resource_type", "unknown")
                resource_counts[resource_type] = resource_counts.get(resource_type, 0) + 1

            st.markdown("### Resource Counts")
            counts_df = pd.DataFrame(
                [{"resource_type": k, "count": v} for k, v in sorted(resource_counts.items())]
            )
            st.dataframe(counts_df, use_container_width=True)

            model_nodes = {
                unique_id: node
                for unique_id, node in nodes.items()
                if node.get("resource_type") == "model"
            }
            if model_nodes:
                selected_model = st.selectbox(
                    "Inspect model",
                    options=sorted(model_nodes.keys()),
                )
                node = model_nodes[selected_model]
                st.json(
                    {
                        "name": node.get("name"),
                        "database": node.get("database"),
                        "schema": node.get("schema"),
                        "alias": node.get("alias"),
                        "original_file_path": node.get("original_file_path"),
                        "depends_on": node.get("depends_on", {}).get("nodes", []),
                    }
                )
                raw_sql = node.get("raw_code")
                if raw_sql:
                    st.markdown("**Model SQL (raw)**")
                    st.code(raw_sql, language="sql")

        if not run_results:
            st.info("run_results.json not found yet. Run `dbt run` or `dbt test` first.")
        else:
            st.markdown("### Last Run Results")
            rows = []
            for result in run_results.get("results", []):
                rows.append(
                    {
                        "unique_id": result.get("unique_id"),
                        "status": result.get("status"),
                        "execution_time_s": result.get("execution_time"),
                        "message": result.get("message"),
                    }
                )
            if rows:
                st.dataframe(pd.DataFrame(rows), use_container_width=True)

    with tab_sql:
        st.subheader("SQL Server Explorer")
        st.caption("List schemas/tables/views, preview data, and run ad-hoc SQL queries.")

        try:
            output = load_profile_output()
            st.write(
                f"Connected profile target: `{output.get('target_name')}` | "
                f"server: `{output.get('server')}` | database: `{output.get('database')}`"
            )
        except Exception as exc:
            st.error(f"Cannot read SQL profile config: {exc}")
            return

        col_refresh, col_test = st.columns([1, 1])
        with col_refresh:
            if st.button("Refresh Objects", use_container_width=True):
                with st.spinner("Loading tables/views..."):
                    try:
                        st.session_state["db_objects"] = list_objects(output)
                    except Exception as exc:
                        st.error(f"Failed to load objects: {exc}")
        with col_test:
            if st.button("Test SQL Connection", use_container_width=True):
                with st.spinner("Testing connection..."):
                    try:
                        with get_connection(output) as connection:
                            _, _, _ = fetch_dataframe(connection, "SELECT 1 AS ok;", 10)
                        st.success("SQL connection is valid.")
                    except Exception as exc:
                        st.error(f"Connection test failed: {exc}")

        db_objects: pd.DataFrame = st.session_state.get("db_objects", pd.DataFrame())
        if db_objects.empty:
            st.info("Click `Refresh Objects` to list tables and views.")
        else:
            st.dataframe(db_objects, use_container_width=True, height=260)

            schemas = sorted(db_objects["schema_name"].unique())
            selected_schema = st.selectbox("Schema", schemas)
            filtered = db_objects[db_objects["schema_name"] == selected_schema]
            object_options = [
                f"{row.object_name} ({row.object_type})" for row in filtered.itertuples()
            ]
            selected_object_display = st.selectbox("Object", object_options)
            selected_object_name = selected_object_display.rsplit(" (", 1)[0]

            preview_limit = st.slider("Preview row limit", min_value=10, max_value=1000, value=200, step=10)
            preview_sql = (
                f"SELECT TOP ({preview_limit}) * "
                f"FROM {quote_identifier(selected_schema)}.{quote_identifier(selected_object_name)};"
            )
            st.code(preview_sql, language="sql")
            if st.button("Preview Object Data", type="primary"):
                with st.spinner("Running preview query..."):
                    try:
                        with get_connection(output) as connection:
                            df, row_count, has_result = fetch_dataframe(
                                connection, preview_sql, max_rows=preview_limit
                            )
                        if has_result:
                            st.success(f"Fetched {row_count} row(s).")
                            st.dataframe(df, use_container_width=True, height=320)
                        else:
                            st.info("Query executed without a result set.")
                    except Exception as exc:
                        st.error(f"Preview query failed: {exc}")

        st.markdown("### SQL Query Runner")
        sql_text = st.text_area(
            "Run custom SQL against the configured database",
            value="SELECT TOP (100) * FROM dbo.customers;",
            height=180,
        )
        max_rows = st.number_input("Max rows to return", min_value=1, max_value=50000, value=1000, step=100)
        if st.button("Execute SQL"):
            with st.spinner("Executing SQL..."):
                try:
                    with get_connection(output) as connection:
                        df, row_count, has_result = fetch_dataframe(
                            connection, sql_text, max_rows=int(max_rows)
                        )
                    if has_result:
                        st.success(f"Returned {row_count} row(s) (max {max_rows}).")
                        st.dataframe(df, use_container_width=True, height=360)
                        if not df.empty:
                            csv_data = df.to_csv(index=False).encode("utf-8")
                            st.download_button(
                                label="Download CSV",
                                data=csv_data,
                                file_name="query_result.csv",
                                mime="text/csv",
                            )
                    else:
                        st.success(f"Statement executed. Rows affected: {row_count}")
                except Exception as exc:
                    st.error(f"SQL execution failed: {exc}")


if __name__ == "__main__":
    main()
