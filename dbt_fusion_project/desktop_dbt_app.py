from __future__ import annotations

import csv
import json
import os
import queue
import shlex
import subprocess
import threading
import time
from pathlib import Path
from tkinter import END, BOTH, LEFT, RIGHT, VERTICAL, X, Y, filedialog, messagebox
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

import pyodbc
import yaml


PROJECT_DIR = Path(__file__).resolve().parent
DBT_EXE = PROJECT_DIR / ".venv" / "Scripts" / "dbt.exe"
PROFILE_PATH = PROJECT_DIR / ".dbt" / "profiles.yml"
PROFILE_NAME = "dbt_fusion_project"
TARGET_DIR = PROJECT_DIR / "target"

PROXY_KEYS = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "GIT_HTTP_PROXY",
    "GIT_HTTPS_PROXY",
]


def sanitize_proxy_env(env: dict[str, str]) -> dict[str, str]:
    for key in PROXY_KEYS:
        if env.get(key, "").strip().lower() == "http://127.0.0.1:9":
            env[key] = ""
    return env


def load_profile_output(profile_name: str = PROFILE_NAME) -> dict[str, str]:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"Missing profile file: {PROFILE_PATH}")

    with PROFILE_PATH.open("r", encoding="utf-8") as handle:
        all_profiles = yaml.safe_load(handle) or {}

    profile = all_profiles.get(profile_name)
    if not profile:
        raise KeyError(f"Profile '{profile_name}' not found in {PROFILE_PATH}")

    target_name = profile.get("target")
    outputs = profile.get("outputs", {})
    if not target_name or target_name not in outputs:
        raise ValueError(f"Target '{target_name}' not found in profile outputs")

    output = dict(outputs[target_name] or {})
    output["target_name"] = target_name
    return output


def bool_to_odbc(value: object, default: bool) -> str:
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


def build_connection_string(output: dict[str, str]) -> str:
    driver = output.get("driver", "ODBC Driver 17 for SQL Server")
    server = str(output.get("server", "")).strip()
    port = output.get("port")
    database = output.get("database")
    user = output.get("user")
    password = output.get("password")

    if not server:
        raise ValueError("Missing server in dbt profile")

    if port and "," not in server and ":" not in server:
        server = f"{server},{port}"

    encrypt = bool_to_odbc(output.get("encrypt"), default=False)
    trust_cert = bool_to_odbc(output.get("trust_cert"), default=True)

    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server}",
        f"DATABASE={database}",
        f"Encrypt={encrypt}",
        f"TrustServerCertificate={trust_cert}",
        "Connection Timeout=15",
    ]

    if user and password:
        parts.extend([f"UID={user}", f"PWD={password}"])
    else:
        parts.append("Trusted_Connection=yes")

    return ";".join(parts) + ";"


def quote_identifier(identifier: str) -> str:
    return "[" + identifier.replace("]", "]]") + "]"


class DesktopDbtApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("dbt Desktop Control - SQL Server")
        self.geometry("1380x860")
        self.minsize(1200, 760)

        self.event_queue: queue.Queue[tuple[str, dict]] = queue.Queue()
        self.command_running = False
        self.history: list[str] = []
        self.selector_catalog: list[dict[str, str]] = []

        self._init_style()
        self._build_ui()
        self._poll_queue()

    def _init_style(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#F2F4F7")
        style.configure("TLabel", background="#F2F4F7", foreground="#101828")
        style.configure("Header.TLabel", font=("Segoe UI Semibold", 11))
        style.configure("TButton", font=("Segoe UI", 10))
        style.configure("TNotebook", background="#F2F4F7")
        style.configure("TNotebook.Tab", padding=(12, 6), font=("Segoe UI", 10))

        self.configure(background="#F2F4F7")

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=10)
        root.pack(fill=BOTH, expand=True)

        title = ttk.Label(
            root,
            text="dbt Desktop Control Center",
            style="Header.TLabel",
        )
        title.pack(anchor="w")

        subtitle = ttk.Label(
            root,
            text=f"Project: {PROJECT_DIR} | Profile: {PROFILE_PATH}",
        )
        subtitle.pack(anchor="w", pady=(0, 8))

        notebook = ttk.Notebook(root)
        notebook.pack(fill=BOTH, expand=True)

        self.tab_dbt = ttk.Frame(notebook, padding=8)
        self.tab_artifacts = ttk.Frame(notebook, padding=8)
        self.tab_sql = ttk.Frame(notebook, padding=8)

        notebook.add(self.tab_dbt, text="dbt Commands")
        notebook.add(self.tab_artifacts, text="Artifacts")
        notebook.add(self.tab_sql, text="SQL Explorer")

        self._build_dbt_tab()
        self._build_artifacts_tab()
        self._build_sql_tab()

    def _build_dbt_tab(self) -> None:
        top = ttk.Frame(self.tab_dbt)
        top.pack(fill=X)

        quick = ttk.LabelFrame(top, text="Quick Actions", padding=8)
        quick.pack(side=LEFT, fill=X, expand=True, padx=(0, 8))

        quick_actions = [
            ("Debug", "debug"),
            ("Deps", "deps"),
            ("Seed", "seed"),
            ("Run", "run"),
            ("Test", "test"),
            ("Build", "build"),
            ("Parse", "parse"),
            ("Compile", "compile"),
            ("Docs Generate", "docs generate"),
        ]
        for idx, (label, args) in enumerate(quick_actions):
            ttk.Button(
                quick,
                text=label,
                command=lambda cmd=args: self._run_dbt_command(cmd),
                width=14,
            ).grid(row=idx // 5, column=idx % 5, padx=4, pady=4, sticky="ew")

        custom = ttk.LabelFrame(top, text="Custom Command", padding=8)
        custom.pack(side=LEFT, fill=X, expand=True)

        self.custom_command_var = tk.StringVar(value="run")
        ttk.Entry(custom, textvariable=self.custom_command_var).pack(fill=X, pady=(0, 6))
        row = ttk.Frame(custom)
        row.pack(fill=X)
        ttk.Button(
            row,
            text="Run Custom",
            command=lambda: self._run_dbt_command(self.custom_command_var.get()),
        ).pack(side=LEFT)
        ttk.Button(
            row,
            text="Clear Output",
            command=lambda: self.output_text.delete("1.0", END),
        ).pack(side=LEFT, padx=6)

        builder = ttk.LabelFrame(self.tab_dbt, text="Targeted Run Builder", padding=8)
        builder.pack(fill=X, pady=(8, 8))

        self.builder_operation_var = tk.StringVar(value="run")
        self.builder_mode_var = tk.StringVar(value="By name")
        self.builder_target_var = tk.StringVar(value="")
        self.builder_extra_var = tk.StringVar(value="")

        ttk.Label(builder, text="Operation").grid(row=0, column=0, sticky="w", padx=4, pady=4)
        self.operation_combo = ttk.Combobox(
            builder,
            textvariable=self.builder_operation_var,
            state="readonly",
            values=[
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
            width=20,
        )
        self.operation_combo.grid(row=1, column=0, sticky="ew", padx=4)

        ttk.Label(builder, text="Target mode").grid(row=0, column=1, sticky="w", padx=4, pady=4)
        self.mode_combo = ttk.Combobox(
            builder,
            textvariable=self.builder_mode_var,
            state="readonly",
            values=["By name", "By file path", "By unique id"],
            width=20,
        )
        self.mode_combo.grid(row=1, column=1, sticky="ew", padx=4)
        self.mode_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_target_values())

        ttk.Label(builder, text="Target").grid(row=0, column=2, sticky="w", padx=4, pady=4)
        self.target_combo = ttk.Combobox(
            builder,
            textvariable=self.builder_target_var,
            values=[],
            width=70,
        )
        self.target_combo.grid(row=1, column=2, sticky="ew", padx=4)

        ttk.Label(builder, text="Extra args").grid(row=0, column=3, sticky="w", padx=4, pady=4)
        ttk.Entry(builder, textvariable=self.builder_extra_var, width=40).grid(
            row=1, column=3, sticky="ew", padx=4
        )

        button_row = ttk.Frame(builder)
        button_row.grid(row=1, column=4, padx=4, sticky="e")
        ttk.Button(button_row, text="Load Manifest", command=self._load_manifest_catalog).pack(side=LEFT)
        ttk.Button(button_row, text="Run Built", command=self._run_built_command).pack(side=LEFT, padx=6)

        for col in range(5):
            builder.columnconfigure(col, weight=1 if col in {2, 3} else 0)

        output_panel = ttk.PanedWindow(self.tab_dbt, orient=tk.HORIZONTAL)
        output_panel.pack(fill=BOTH, expand=True)

        output_frame = ttk.LabelFrame(output_panel, text="Command Output", padding=6)
        history_frame = ttk.LabelFrame(output_panel, text="History", padding=6)
        output_panel.add(output_frame, weight=5)
        output_panel.add(history_frame, weight=2)

        self.output_text = ScrolledText(
            output_frame,
            wrap="word",
            font=("Consolas", 10),
            background="#0f172a",
            foreground="#e2e8f0",
            insertbackground="#e2e8f0",
        )
        self.output_text.pack(fill=BOTH, expand=True)

        self.history_list = tk.Listbox(history_frame, font=("Consolas", 9))
        self.history_list.pack(fill=BOTH, expand=True)
        self.history_list.bind("<<ListboxSelect>>", self._on_history_selected)

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self.tab_dbt, textvariable=self.status_var).pack(anchor="w", pady=(6, 0))

    def _build_artifacts_tab(self) -> None:
        bar = ttk.Frame(self.tab_artifacts)
        bar.pack(fill=X, pady=(0, 8))
        ttk.Button(bar, text="Reload Artifacts", command=self._reload_artifacts).pack(side=LEFT)

        body = ttk.PanedWindow(self.tab_artifacts, orient=tk.HORIZONTAL)
        body.pack(fill=BOTH, expand=True)

        left = ttk.LabelFrame(body, text="Resource Counts", padding=6)
        right = ttk.LabelFrame(body, text="Run Results", padding=6)
        body.add(left, weight=2)
        body.add(right, weight=4)

        self.resource_tree = ttk.Treeview(left, columns=("resource", "count"), show="headings", height=18)
        self.resource_tree.heading("resource", text="Resource")
        self.resource_tree.heading("count", text="Count")
        self.resource_tree.column("resource", width=150, anchor="w")
        self.resource_tree.column("count", width=80, anchor="e")
        self.resource_tree.pack(fill=BOTH, expand=True)

        self.run_tree = ttk.Treeview(
            right,
            columns=("unique_id", "status", "time", "message"),
            show="headings",
            height=18,
        )
        self.run_tree.heading("unique_id", text="Unique ID")
        self.run_tree.heading("status", text="Status")
        self.run_tree.heading("time", text="Exec Time (s)")
        self.run_tree.heading("message", text="Message")
        self.run_tree.column("unique_id", width=330, anchor="w")
        self.run_tree.column("status", width=90, anchor="center")
        self.run_tree.column("time", width=120, anchor="e")
        self.run_tree.column("message", width=450, anchor="w")
        self.run_tree.pack(fill=BOTH, expand=True)

    def _build_sql_tab(self) -> None:
        top = ttk.Frame(self.tab_sql)
        top.pack(fill=X, pady=(0, 8))

        ttk.Button(top, text="Test Connection", command=self._test_sql_connection).pack(side=LEFT)
        ttk.Button(top, text="Refresh Objects", command=self._load_sql_objects).pack(side=LEFT, padx=6)
        ttk.Button(top, text="Preview Selected", command=self._preview_selected_object).pack(side=LEFT)

        ttk.Label(top, text="Preview rows").pack(side=LEFT, padx=(18, 4))
        self.preview_rows_var = tk.StringVar(value="200")
        ttk.Entry(top, textvariable=self.preview_rows_var, width=8).pack(side=LEFT)

        panel = ttk.PanedWindow(self.tab_sql, orient=tk.HORIZONTAL)
        panel.pack(fill=BOTH, expand=True)

        left = ttk.LabelFrame(panel, text="Schemas / Tables / Views", padding=6)
        right = ttk.LabelFrame(panel, text="Query / Data", padding=6)
        panel.add(left, weight=2)
        panel.add(right, weight=5)

        self.objects_tree = ttk.Treeview(
            left,
            columns=("schema", "name", "type"),
            show="headings",
            height=22,
        )
        self.objects_tree.heading("schema", text="Schema")
        self.objects_tree.heading("name", text="Object")
        self.objects_tree.heading("type", text="Type")
        self.objects_tree.column("schema", width=130, anchor="w")
        self.objects_tree.column("name", width=220, anchor="w")
        self.objects_tree.column("type", width=90, anchor="center")
        self.objects_tree.pack(fill=BOTH, expand=True)

        query_frame = ttk.Frame(right)
        query_frame.pack(fill=X)
        ttk.Label(query_frame, text="SQL").pack(anchor="w")

        self.sql_query_text = ScrolledText(query_frame, height=7, font=("Consolas", 10))
        self.sql_query_text.pack(fill=X, pady=(2, 6))
        self.sql_query_text.insert("1.0", "SELECT TOP (100) * FROM dbo.customers;")

        query_actions = ttk.Frame(query_frame)
        query_actions.pack(fill=X)
        ttk.Button(query_actions, text="Execute SQL", command=self._execute_sql_query).pack(side=LEFT)
        ttk.Button(query_actions, text="Export Result CSV", command=self._export_sql_result).pack(side=LEFT, padx=6)

        self.sql_status_var = tk.StringVar(value="SQL Explorer ready")
        ttk.Label(query_frame, textvariable=self.sql_status_var).pack(anchor="w", pady=(6, 0))

        data_frame = ttk.Frame(right)
        data_frame.pack(fill=BOTH, expand=True, pady=(8, 0))

        self.sql_result_tree = ttk.Treeview(data_frame, show="headings")
        yscroll = ttk.Scrollbar(data_frame, orient=VERTICAL, command=self.sql_result_tree.yview)
        self.sql_result_tree.configure(yscrollcommand=yscroll.set)
        self.sql_result_tree.pack(side=LEFT, fill=BOTH, expand=True)
        yscroll.pack(side=RIGHT, fill=Y)

        self.current_sql_rows: list[tuple] = []
        self.current_sql_columns: list[str] = []

    def _append_output(self, text: str) -> None:
        self.output_text.insert(END, text)
        self.output_text.see(END)

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _run_dbt_command(self, args_text: str) -> None:
        args_text = args_text.strip()
        if not args_text:
            return
        if self.command_running:
            messagebox.showwarning("Command running", "Another dbt command is already running.")
            return
        self.command_running = True
        self._set_status(f"Running: dbt {args_text}")
        self._append_output(f"\n\n$ dbt {args_text}\n")

        worker = threading.Thread(
            target=self._dbt_worker,
            args=(args_text,),
            daemon=True,
        )
        worker.start()

    def _dbt_worker(self, args_text: str) -> None:
        if not DBT_EXE.exists():
            self.event_queue.put(
                (
                    "dbt_done",
                    {
                        "ok": False,
                        "return_code": -1,
                        "command": f"{DBT_EXE} {args_text}",
                        "stdout": "",
                        "stderr": f"dbt executable not found at: {DBT_EXE}",
                        "duration": 0.0,
                    },
                )
            )
            return

        try:
            args = shlex.split(args_text, posix=False)
        except ValueError as exc:
            self.event_queue.put(
                (
                    "dbt_done",
                    {
                        "ok": False,
                        "return_code": -1,
                        "command": args_text,
                        "stdout": "",
                        "stderr": f"Invalid command args: {exc}",
                        "duration": 0.0,
                    },
                )
            )
            return

        env = sanitize_proxy_env(os.environ.copy())
        env["DBT_PROJECT_DIR"] = str(PROJECT_DIR)
        env["DBT_PROFILES_DIR"] = str(PROJECT_DIR / ".dbt")
        env["DBT_DISABLE_VERSION_CHECK"] = "1"

        cmd = [str(DBT_EXE), *args]
        start = time.perf_counter()
        process = subprocess.run(
            cmd,
            cwd=PROJECT_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        duration = time.perf_counter() - start
        self.event_queue.put(
            (
                "dbt_done",
                {
                    "ok": process.returncode == 0,
                    "return_code": process.returncode,
                    "command": " ".join(cmd),
                    "stdout": process.stdout,
                    "stderr": process.stderr,
                    "duration": duration,
                    "args_text": args_text,
                },
            )
        )

    def _load_manifest_catalog(self) -> None:
        manifest_path = TARGET_DIR / "manifest.json"
        if not manifest_path.exists():
            messagebox.showinfo("Manifest missing", "Run `dbt parse` first to generate manifest.json.")
            return

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            messagebox.showerror("Manifest error", f"Cannot read manifest: {exc}")
            return

        catalog: list[dict[str, str]] = []
        nodes = manifest.get("nodes", {}) or {}
        for unique_id, node in nodes.items():
            resource_type = str(node.get("resource_type", ""))
            if resource_type not in {"model", "seed", "snapshot", "test"}:
                continue
            name = str(node.get("name", ""))
            file_path = str(node.get("original_file_path", ""))
            catalog.append(
                {
                    "label": f"{resource_type} | {name} | {file_path}",
                    "name": name,
                    "path": f"path:{file_path}" if file_path else "",
                    "unique_id": str(unique_id),
                }
            )

        sources = manifest.get("sources", {}) or {}
        for unique_id, source in sources.items():
            source_name = str(source.get("source_name", ""))
            table_name = str(source.get("name", ""))
            selector = f"source:{source_name}.{table_name}"
            file_path = str(source.get("original_file_path", ""))
            catalog.append(
                {
                    "label": f"source | {selector} | {file_path}",
                    "name": selector,
                    "path": f"path:{file_path}" if file_path else "",
                    "unique_id": str(unique_id),
                }
            )

        self.selector_catalog = catalog
        self._refresh_target_values()
        self._set_status(f"Loaded {len(catalog)} selectors from manifest")

    def _refresh_target_values(self) -> None:
        mode = self.builder_mode_var.get()
        values: list[str] = []
        for item in self.selector_catalog:
            if mode == "By name":
                val = item["name"]
            elif mode == "By file path":
                val = item["path"]
            else:
                val = item["unique_id"]
            if val:
                values.append(val)

        self.target_combo["values"] = sorted(set(values))
        if values and not self.builder_target_var.get():
            self.builder_target_var.set(values[0])

    def _run_built_command(self) -> None:
        operation = self.builder_operation_var.get().strip()
        target = self.builder_target_var.get().strip()
        extra = self.builder_extra_var.get().strip()

        parts = [operation]
        if target:
            parts.extend(["--select", target])
        if extra:
            parts.append(extra)
        command = " ".join(parts)
        self.custom_command_var.set(command)
        self._run_dbt_command(command)

    def _on_history_selected(self, _event: tk.Event) -> None:
        if not self.history_list.curselection():
            return
        index = self.history_list.curselection()[0]
        command = self.history[index]
        self.custom_command_var.set(command)

    def _reload_artifacts(self) -> None:
        for item in self.resource_tree.get_children():
            self.resource_tree.delete(item)
        for item in self.run_tree.get_children():
            self.run_tree.delete(item)

        manifest_path = TARGET_DIR / "manifest.json"
        run_results_path = TARGET_DIR / "run_results.json"

        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                counts: dict[str, int] = {}
                for node in (manifest.get("nodes", {}) or {}).values():
                    rtype = str(node.get("resource_type", "unknown"))
                    counts[rtype] = counts.get(rtype, 0) + 1
                for rtype, count in sorted(counts.items()):
                    self.resource_tree.insert("", END, values=(rtype, count))
            except Exception as exc:
                messagebox.showerror("Artifact error", f"Cannot load manifest: {exc}")

        if run_results_path.exists():
            try:
                run_results = json.loads(run_results_path.read_text(encoding="utf-8"))
                for result in run_results.get("results", []):
                    self.run_tree.insert(
                        "",
                        END,
                        values=(
                            result.get("unique_id", ""),
                            result.get("status", ""),
                            result.get("execution_time", ""),
                            result.get("message", ""),
                        ),
                    )
            except Exception as exc:
                messagebox.showerror("Artifact error", f"Cannot load run_results: {exc}")

    def _connect_sql(self) -> pyodbc.Connection:
        output = load_profile_output()
        conn_str = build_connection_string(output)
        return pyodbc.connect(conn_str)

    def _test_sql_connection(self) -> None:
        try:
            with self._connect_sql() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT 1 AS ok;")
                cursor.fetchone()
            self.sql_status_var.set("Connection OK")
        except Exception as exc:
            self.sql_status_var.set(f"Connection failed: {exc}")
            messagebox.showerror("SQL connection", str(exc))

    def _load_sql_objects(self) -> None:
        for item in self.objects_tree.get_children():
            self.objects_tree.delete(item)

        sql = """
        SELECT s.name AS schema_name, t.name AS object_name, 'TABLE' AS object_type
        FROM sys.tables t
        JOIN sys.schemas s ON t.schema_id = s.schema_id
        UNION ALL
        SELECT s.name AS schema_name, v.name AS object_name, 'VIEW' AS object_type
        FROM sys.views v
        JOIN sys.schemas s ON v.schema_id = s.schema_id
        ORDER BY schema_name, object_type, object_name;
        """
        try:
            with self._connect_sql() as conn:
                cursor = conn.cursor()
                cursor.execute(sql)
                rows = cursor.fetchall()
            for row in rows:
                self.objects_tree.insert("", END, values=(row[0], row[1], row[2]))
            self.sql_status_var.set(f"Loaded {len(rows)} objects")
        except Exception as exc:
            self.sql_status_var.set(f"Load objects failed: {exc}")
            messagebox.showerror("SQL explorer", str(exc))

    def _preview_selected_object(self) -> None:
        selected = self.objects_tree.selection()
        if not selected:
            messagebox.showinfo("Selection", "Select a table/view first.")
            return
        schema, name, _obj_type = self.objects_tree.item(selected[0], "values")
        try:
            limit = max(int(self.preview_rows_var.get()), 1)
        except ValueError:
            limit = 200
            self.preview_rows_var.set("200")

        sql = f"SELECT TOP ({limit}) * FROM {quote_identifier(schema)}.{quote_identifier(name)};"
        self.sql_query_text.delete("1.0", END)
        self.sql_query_text.insert("1.0", sql)
        self._execute_sql_query()

    def _set_result_table(self, columns: list[str], rows: list[tuple]) -> None:
        self.sql_result_tree.delete(*self.sql_result_tree.get_children())
        self.sql_result_tree["columns"] = columns
        self.sql_result_tree["show"] = "headings"

        for col in columns:
            self.sql_result_tree.heading(col, text=col)
            self.sql_result_tree.column(col, width=170, anchor="w")

        for row in rows:
            self.sql_result_tree.insert("", END, values=row)

        self.current_sql_columns = columns
        self.current_sql_rows = rows

    def _execute_sql_query(self) -> None:
        sql = self.sql_query_text.get("1.0", END).strip()
        if not sql:
            return

        try:
            with self._connect_sql() as conn:
                cursor = conn.cursor()
                cursor.execute(sql)
                if cursor.description is None:
                    affected = cursor.rowcount
                    conn.commit()
                    self._set_result_table(["result"], [(f"Rows affected: {affected}",)])
                    self.sql_status_var.set(f"Statement executed. Rows affected: {affected}")
                    return

                columns = [col[0] for col in cursor.description]
                rows = cursor.fetchmany(2000)
                self._set_result_table(columns, rows)
                self.sql_status_var.set(f"Query returned {len(rows)} row(s)")
        except Exception as exc:
            self.sql_status_var.set(f"Query failed: {exc}")
            messagebox.showerror("SQL query error", str(exc))

    def _export_sql_result(self) -> None:
        if not self.current_sql_columns:
            messagebox.showinfo("Export", "No SQL result to export.")
            return

        path = filedialog.asksaveasfilename(
            title="Export CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(self.current_sql_columns)
                writer.writerows(self.current_sql_rows)
            self.sql_status_var.set(f"Exported: {path}")
        except Exception as exc:
            messagebox.showerror("Export error", str(exc))

    def _poll_queue(self) -> None:
        try:
            while True:
                event_name, payload = self.event_queue.get_nowait()
                if event_name == "dbt_done":
                    self._handle_dbt_done(payload)
        except queue.Empty:
            pass
        self.after(150, self._poll_queue)

    def _handle_dbt_done(self, result: dict) -> None:
        self.command_running = False
        status = "SUCCESS" if result.get("ok") else "FAILED"
        duration = float(result.get("duration", 0.0))
        return_code = result.get("return_code")
        args_text = result.get("args_text", "")

        self._append_output(
            f"\n[{status}] return_code={return_code} duration={duration:.2f}s\n"
        )
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        if stdout:
            self._append_output(stdout + ("\n" if not stdout.endswith("\n") else ""))
        if stderr:
            self._append_output(stderr + ("\n" if not stderr.endswith("\n") else ""))

        self._set_status(f"{status} | {args_text}")
        self.history.insert(0, args_text)
        self.history = self.history[:50]
        self.history_list.delete(0, END)
        for command in self.history:
            self.history_list.insert(END, command)

        combined = (stdout + "\n" + stderr).lower()
        if "dbt found 1 package(s) specified in packages.yml, but only 0 package(s) installed" in combined:
            messagebox.showwarning(
                "Missing dbt packages",
                "Run `deps` first. This app will now run `deps` automatically once.",
            )
            self._run_dbt_command("deps")


def main() -> None:
    app = DesktopDbtApp()
    app.mainloop()


if __name__ == "__main__":
    main()
