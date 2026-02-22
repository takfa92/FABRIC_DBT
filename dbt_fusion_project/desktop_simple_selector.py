from __future__ import annotations

import os
import queue
import shlex
import subprocess
import threading
import time
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, X, Y
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import pyodbc
import yaml


PROJECT_DIR = Path(__file__).resolve().parent
DBT_EXE = PROJECT_DIR / ".venv" / "Scripts" / "dbt.exe"
PROFILE_PATH = PROJECT_DIR / ".dbt" / "profiles.yml"
PROFILE_NAME = "dbt_fusion_project"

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


def sanitize_env(env: dict[str, str]) -> dict[str, str]:
    for key in PROXY_KEYS:
        if env.get(key, "").strip().lower() == "http://127.0.0.1:9":
            env[key] = ""
    return env


def load_profile_output(profile_name: str = PROFILE_NAME) -> dict[str, str]:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"Missing profiles.yml: {PROFILE_PATH}")

    with PROFILE_PATH.open("r", encoding="utf-8") as handle:
        profiles = yaml.safe_load(handle) or {}

    profile = profiles.get(profile_name)
    if not profile:
        raise KeyError(f"Profile '{profile_name}' not found in {PROFILE_PATH}")

    target = profile.get("target")
    outputs = profile.get("outputs", {})
    if not target or target not in outputs:
        raise ValueError(f"Target '{target}' not found for profile '{profile_name}'")

    return dict(outputs[target] or {})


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
        raise ValueError("Missing server in profile output")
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


class SimpleSelectorUI(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("dbt Simple Selector")
        self.geometry("1320x840")
        self.minsize(1150, 760)

        self.event_queue: queue.Queue[tuple[str, dict]] = queue.Queue()
        self.running = False
        self.all_files: list[str] = []
        self.all_tables: list[str] = []

        self._build_ui()
        self.refresh_files()
        self.refresh_tables()
        self.after(120, self.poll_queue)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=10)
        root.pack(fill=BOTH, expand=True)

        header = ttk.Label(
            root,
            text="Interface simple: choix exact des fichiers et des tables",
            font=("Segoe UI Semibold", 12),
        )
        header.pack(anchor="w")
        ttk.Label(
            root,
            text=f"Project: {PROJECT_DIR}",
        ).pack(anchor="w", pady=(0, 8))

        control = ttk.Frame(root)
        control.pack(fill=X, pady=(0, 8))

        ttk.Label(control, text="Operation dbt").pack(side=LEFT)
        self.operation_var = tk.StringVar(value="run")
        self.operation_combo = ttk.Combobox(
            control,
            textvariable=self.operation_var,
            state="readonly",
            width=18,
            values=["run", "test", "build", "compile", "show", "ls", "seed", "snapshot"],
        )
        self.operation_combo.pack(side=LEFT, padx=(8, 12))
        ttk.Button(control, text="Deps", command=lambda: self.run_dbt("deps")).pack(side=LEFT)
        ttk.Button(control, text="Debug", command=lambda: self.run_dbt("debug")).pack(side=LEFT, padx=6)

        panels = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        panels.pack(fill=BOTH, expand=True)

        files_frame = ttk.LabelFrame(panels, text="Fichiers (exact)")
        tables_frame = ttk.LabelFrame(panels, text="Tables SQL (exact)")
        output_frame = ttk.LabelFrame(panels, text="Sortie")
        panels.add(files_frame, weight=3)
        panels.add(tables_frame, weight=3)
        panels.add(output_frame, weight=5)

        self._build_files_panel(files_frame)
        self._build_tables_panel(tables_frame)
        self._build_output_panel(output_frame)

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(root, textvariable=self.status_var).pack(anchor="w", pady=(8, 0))

    def _build_files_panel(self, parent: ttk.LabelFrame) -> None:
        wrapper = ttk.Frame(parent, padding=8)
        wrapper.pack(fill=BOTH, expand=True)

        search_row = ttk.Frame(wrapper)
        search_row.pack(fill=X)
        ttk.Label(search_row, text="Filtre").pack(side=LEFT)
        self.file_filter_var = tk.StringVar()
        self.file_filter_var.trace_add("write", lambda *_: self.refresh_file_listbox())
        ttk.Entry(search_row, textvariable=self.file_filter_var).pack(side=LEFT, fill=X, expand=True, padx=(6, 6))
        ttk.Button(search_row, text="Refresh", command=self.refresh_files).pack(side=LEFT)

        self.files_list = tk.Listbox(wrapper, font=("Consolas", 10))
        self.files_list.pack(fill=BOTH, expand=True, pady=(8, 8))

        ttk.Button(
            wrapper,
            text="Exécuter opération sur ce fichier",
            command=self.run_selected_file,
        ).pack(fill=X)

    def _build_tables_panel(self, parent: ttk.LabelFrame) -> None:
        wrapper = ttk.Frame(parent, padding=8)
        wrapper.pack(fill=BOTH, expand=True)

        search_row = ttk.Frame(wrapper)
        search_row.pack(fill=X)
        ttk.Label(search_row, text="Filtre").pack(side=LEFT)
        self.table_filter_var = tk.StringVar()
        self.table_filter_var.trace_add("write", lambda *_: self.refresh_table_listbox())
        ttk.Entry(search_row, textvariable=self.table_filter_var).pack(side=LEFT, fill=X, expand=True, padx=(6, 6))
        ttk.Button(search_row, text="Refresh", command=self.refresh_tables).pack(side=LEFT)

        self.tables_list = tk.Listbox(wrapper, font=("Consolas", 10))
        self.tables_list.pack(fill=BOTH, expand=True, pady=(8, 8))

        actions = ttk.Frame(wrapper)
        actions.pack(fill=X)
        ttk.Button(
            actions,
            text="Exécuter opération dbt sur ce nom",
            command=self.run_selected_table,
        ).pack(fill=X)
        ttk.Button(
            actions,
            text="Preview SQL (TOP 100)",
            command=self.preview_selected_table,
        ).pack(fill=X, pady=(6, 0))

    def _build_output_panel(self, parent: ttk.LabelFrame) -> None:
        wrapper = ttk.Frame(parent, padding=8)
        wrapper.pack(fill=BOTH, expand=True)
        self.output = ScrolledText(
            wrapper,
            wrap="word",
            font=("Consolas", 10),
            background="#0f172a",
            foreground="#e2e8f0",
            insertbackground="#e2e8f0",
        )
        self.output.pack(fill=BOTH, expand=True)

    def set_status(self, text: str) -> None:
        self.status_var.set(text)

    def append_output(self, text: str) -> None:
        self.output.insert(END, text)
        self.output.see(END)

    def refresh_files(self) -> None:
        files: list[str] = []
        for folder, pattern in [("models", "*.sql"), ("seeds", "*.csv"), ("macros", "*.sql")]:
            base = PROJECT_DIR / folder
            if base.exists():
                for path in sorted(base.rglob(pattern)):
                    rel = path.relative_to(PROJECT_DIR).as_posix()
                    files.append(rel)
        self.all_files = files
        self.refresh_file_listbox()
        self.set_status(f"{len(files)} fichier(s) chargé(s)")

    def refresh_file_listbox(self) -> None:
        filter_text = self.file_filter_var.get().strip().lower()
        self.files_list.delete(0, END)
        for path in self.all_files:
            if not filter_text or filter_text in path.lower():
                self.files_list.insert(END, path)

    def refresh_tables(self) -> None:
        try:
            output = load_profile_output()
            conn_str = build_connection_string(output)
            with pyodbc.connect(conn_str) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT s.name AS schema_name, t.name AS object_name, 'TABLE' AS object_type
                    FROM sys.tables t
                    JOIN sys.schemas s ON t.schema_id = s.schema_id
                    UNION ALL
                    SELECT s.name AS schema_name, v.name AS object_name, 'VIEW' AS object_type
                    FROM sys.views v
                    JOIN sys.schemas s ON v.schema_id = s.schema_id
                    ORDER BY schema_name, object_type, object_name
                    """
                )
                rows = cursor.fetchall()
            self.all_tables = [f"{row[0]}.{row[1]} [{row[2]}]" for row in rows]
            self.refresh_table_listbox()
            self.set_status(f"{len(rows)} table/view chargé(s)")
        except Exception as exc:
            messagebox.showerror("SQL", str(exc))
            self.set_status("Erreur refresh tables")

    def refresh_table_listbox(self) -> None:
        filter_text = self.table_filter_var.get().strip().lower()
        self.tables_list.delete(0, END)
        for table in self.all_tables:
            if not filter_text or filter_text in table.lower():
                self.tables_list.insert(END, table)

    def selected_file(self) -> str | None:
        selection = self.files_list.curselection()
        if not selection:
            return None
        return self.files_list.get(selection[0])

    def selected_table(self) -> str | None:
        selection = self.tables_list.curselection()
        if not selection:
            return None
        return self.tables_list.get(selection[0])

    def run_selected_file(self) -> None:
        path = self.selected_file()
        if not path:
            messagebox.showinfo("Fichier", "Choisis un fichier.")
            return
        op = self.operation_var.get().strip()
        command = f"{op} --select path:{path}"
        self.run_dbt(command)

    def run_selected_table(self) -> None:
        table = self.selected_table()
        if not table:
            messagebox.showinfo("Table", "Choisis une table/view.")
            return
        name_only = table.split(" [", 1)[0].split(".", 1)[1]
        op = self.operation_var.get().strip()
        command = f"{op} --select {name_only}"
        self.run_dbt(command)

    def preview_selected_table(self) -> None:
        table = self.selected_table()
        if not table:
            messagebox.showinfo("Table", "Choisis une table/view.")
            return

        full = table.split(" [", 1)[0]
        schema, name = full.split(".", 1)
        sql = f"SELECT TOP (100) * FROM {quote_identifier(schema)}.{quote_identifier(name)};"
        self.append_output(f"\n\n$ SQL preview: {sql}\n")
        try:
            output = load_profile_output()
            conn_str = build_connection_string(output)
            with pyodbc.connect(conn_str) as conn:
                cursor = conn.cursor()
                cursor.execute(sql)
                columns = [col[0] for col in cursor.description]
                rows = cursor.fetchmany(100)
            self.append_output(" | ".join(columns) + "\n")
            self.append_output("-" * 120 + "\n")
            for row in rows:
                self.append_output(" | ".join("" if v is None else str(v) for v in row) + "\n")
            self.set_status(f"Preview OK: {full}")
        except Exception as exc:
            self.append_output(f"[ERROR] {exc}\n")
            self.set_status("Preview SQL en erreur")

    def run_dbt(self, args_text: str) -> None:
        args_text = args_text.strip()
        if not args_text:
            return
        if self.running:
            messagebox.showwarning("dbt", "Une commande est déjà en cours.")
            return

        self.running = True
        self.set_status(f"Running: dbt {args_text}")
        self.append_output(f"\n\n$ dbt {args_text}\n")

        thread = threading.Thread(target=self._run_dbt_worker, args=(args_text,), daemon=True)
        thread.start()

    def _run_dbt_worker(self, args_text: str) -> None:
        if not DBT_EXE.exists():
            self.event_queue.put(
                (
                    "done",
                    {
                        "ok": False,
                        "return_code": -1,
                        "stdout": "",
                        "stderr": f"dbt executable not found: {DBT_EXE}",
                        "duration": 0.0,
                        "args_text": args_text,
                    },
                )
            )
            return

        try:
            args = shlex.split(args_text, posix=False)
        except ValueError as exc:
            self.event_queue.put(
                (
                    "done",
                    {
                        "ok": False,
                        "return_code": -1,
                        "stdout": "",
                        "stderr": f"Invalid args: {exc}",
                        "duration": 0.0,
                        "args_text": args_text,
                    },
                )
            )
            return

        env = sanitize_env(os.environ.copy())
        env["DBT_PROJECT_DIR"] = str(PROJECT_DIR)
        env["DBT_PROFILES_DIR"] = str(PROJECT_DIR / ".dbt")
        env["DBT_DISABLE_VERSION_CHECK"] = "1"

        start = time.perf_counter()
        process = subprocess.run(
            [str(DBT_EXE), *args],
            cwd=PROJECT_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        duration = time.perf_counter() - start

        self.event_queue.put(
            (
                "done",
                {
                    "ok": process.returncode == 0,
                    "return_code": process.returncode,
                    "stdout": process.stdout,
                    "stderr": process.stderr,
                    "duration": duration,
                    "args_text": args_text,
                },
            )
        )

    def poll_queue(self) -> None:
        try:
            while True:
                event, payload = self.event_queue.get_nowait()
                if event == "done":
                    self.handle_done(payload)
        except queue.Empty:
            pass
        self.after(120, self.poll_queue)

    def handle_done(self, payload: dict) -> None:
        self.running = False
        ok = payload.get("ok", False)
        code = payload.get("return_code")
        duration = float(payload.get("duration", 0.0))
        args_text = payload.get("args_text", "")
        status = "SUCCESS" if ok else "FAILED"

        self.append_output(f"[{status}] code={code} duration={duration:.2f}s\n")
        stdout = payload.get("stdout", "")
        stderr = payload.get("stderr", "")
        if stdout:
            self.append_output(stdout + ("" if stdout.endswith("\n") else "\n"))
        if stderr:
            self.append_output(stderr + ("" if stderr.endswith("\n") else "\n"))

        self.set_status(f"{status}: {args_text}")

        combined = (stdout + "\n" + stderr).lower()
        if "only 0 package(s) installed in dbt_packages" in combined:
            self.append_output("Auto-fix: lancement de `dbt deps`...\n")
            self.run_dbt("deps")


def main() -> None:
    app = SimpleSelectorUI()
    app.mainloop()


if __name__ == "__main__":
    main()
