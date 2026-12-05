"""Native Tkinter desktop application for TermPrecheck.

The app is intentionally dependency-free at runtime, and the packaged exe is
windowed. Background mode never opens a dialog; one-shot silent scanning is
handled by the separate entry point for Task Scheduler use.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .background import (
    BackgroundEvent,
    BackgroundMonitor,
    default_background_report_path,
)
from .engine import ScanTargetError, scan
from .guide import GuideWriteError, write_guide
from .learning import LearningError, LearningStore
from .models import Finding, OperationState, ScanReport
from .scheduler import (
    SchedulerError,
    packaged_exe,
    query_background_task,
    register_background_task,
    remove_background_task,
    task_name_for_project,
)

BG = "#f2efe5"
SURFACE = "#fbf9f2"
SURFACE_ALT = "#e9e3d5"
INK = "#17231b"
INK_SOFT = "#465349"
MUTED = "#788277"
LINE = "#d9d4c6"
LINE_DARK = "#c8c1b0"
FOREST = "#183c2c"
FOREST_2 = "#245840"
LIME = "#d7f58b"
LIME_BRIGHT = "#e7ffad"
CRITICAL = "#b42318"
CRITICAL_BG = "#fbe8e6"
HIGH = "#b54708"
HIGH_BG = "#fbeee2"
MEDIUM = "#7a5b05"
MEDIUM_BG = "#f8f1d7"
LOW = "#4b5563"
LOW_BG = "#eef0ec"
GREEN = "#2f6b51"
WARNING_BG = "#fdf1dd"
WARNING_LINE = "#e7c291"

FONT_UI = "Microsoft YaHei UI"
FONT_DISPLAY = "Segoe UI"
FONT_MONO = "Consolas"

SEVERITY_COLORS = {
    "critical": CRITICAL,
    "high": HIGH,
    "medium": MEDIUM,
    "low": LOW,
}
SEVERITY_BACKGROUNDS = {
    "critical": CRITICAL_BG,
    "high": HIGH_BG,
    "medium": MEDIUM_BG,
    "low": LOW_BG,
}
OP_STATE_COLORS = {
    OperationState.PRECLEARED: GREEN,
    OperationState.REVIEW: HIGH,
    OperationState.FLAGGED: CRITICAL,
}
INTERVALS = {"1 分钟": 60, "5 分钟": 300, "15 分钟": 900, "30 分钟": 1800}
DEFAULT_INTERVAL = "5 分钟"


def _enable_high_dpi() -> None:
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            return


def _short_path(path: str, limit: int = 86) -> str:
    if len(path) <= limit:
        return path
    return path[: max(1, limit // 2) - 1] + "…" + path[-(limit // 2 - 1) :]


def _clean(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text))


class TermPrecheckApp:
    def __init__(
        self,
        root: tk.Tk,
        *,
        initial_path: str = ".",
        include_user: bool = False,
        start_background: bool = False,
        initial_tab: int = 0,
    ) -> None:
        self.root = root
        self._initial_tab = max(0, min(3, int(initial_tab)))
        self._closing = False
        self._start_in_background = start_background
        self._background_monitor: BackgroundMonitor | None = None
        self._background_target: str | None = None
        self.report: ScanReport | None = None
        self._findings: dict[str, Finding] = {}
        self._operations: dict[str, object] = {}
        self._busy = False
        self.learning_store = LearningStore()
        self._export_guide_button: tk.Button | None = None

        self.path_var = tk.StringVar(value=str(Path(initial_path).expanduser()))
        self.include_user_var = tk.BooleanVar(value=include_user)
        self.background_var = tk.BooleanVar(value=False)
        self.interval_var = tk.StringVar(value=DEFAULT_INTERVAL)
        self.status_var = tk.StringVar(value="就绪 · 尚未扫描")
        self.background_status_var = tk.StringVar(value="后台检测关闭")
        self.verdict_var = tk.StringVar(value="等待扫描")
        self.verdict_detail_var = tk.StringVar(value="选择一个项目目录，然后开始只读扫描。")
        self.metric_vars = {
            key: tk.StringVar(value="0")
            for key in ("critical", "high", "medium", "low", "files")
        }
        self.ops_meta_var = tk.StringVar(value="命令  0 预放行 · 0 已学习 · 0 待确认 · 0 已标记")
        self.learning_meta_var = tk.StringVar(value="学习记录：0 条")
        self.findings_meta_var = tk.StringVar(value="0 项")
        self.operations_meta_var = tk.StringVar(value="0 条")
        self.knowledge_meta_var = tk.StringVar(value="未加载知识库")
        self.issues_meta_var = tk.StringVar(value="0 项")
        self._background_path_var = tk.StringVar(value="")

        self._configure_window()
        self._configure_styles()
        self._build_menu()
        self._build_layout()
        if self._initial_tab:
            self.notebook.select(self._initial_tab)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<F5>", lambda _event: self.start_scan())
        self.root.bind("<Control-o>", lambda _event: self.choose_directory())
        self.root.bind("<Control-e>", lambda _event: self.export_guide())
        self.root.after(200, self._poll_background)
        self.root.after(260, self._startup)

    # ------------------------------------------------------------------ setup

    def _configure_window(self) -> None:
        self.root.title("TermPrecheck · 终端预检")
        self.root.configure(bg=BG)
        self.root.geometry("1240x980")
        self.root.minsize(1040, 760)
        self.root.option_add("*Font", (FONT_UI, 10))
        self.root.option_add("*TCombobox*Listbox.background", "#102c1e")
        self.root.option_add("*TCombobox*Listbox.foreground", "#f4faef")
        self.root.option_add("*TCombobox*Listbox.selectBackground", FOREST)
        self.root.option_add("*TCombobox*Listbox.selectForeground", LIME)
        self._icon_image = tk.PhotoImage(width=32, height=32)
        self._icon_image.put(FOREST, to=(0, 0, 32, 32))
        self._icon_image.put(LIME, to=(8, 7, 24, 11))
        self._icon_image.put(LIME, to=(14, 7, 18, 26))
        self._icon_image.put(LIME, to=(27, 25, 30, 28))
        try:
            self.root.iconphoto(True, self._icon_image)
        except tk.TclError:
            pass
        self.root.update_idletasks()
        width = 1240
        height = 980
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 2 - 16)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG, foreground=INK, font=(FONT_UI, 10))
        style.configure("TFrame", background=BG)
        style.configure("TPC.TNotebook", background=BG, borderwidth=0, tabmargins=(0, 8, 0, 0))
        style.configure(
            "TPC.TNotebook.Tab",
            background=SURFACE_ALT,
            foreground=MUTED,
            padding=(15, 7),
            borderwidth=0,
            font=(FONT_UI, 9),
        )
        style.map(
            "TPC.TNotebook.Tab",
            background=[("selected", SURFACE), ("active", "#efeadb")],
            foreground=[("selected", INK), ("active", INK_SOFT)],
        )
        style.configure(
            "TPC.Treeview",
            background=SURFACE,
            fieldbackground=SURFACE,
            foreground=INK,
            rowheight=30,
            borderwidth=0,
            font=(FONT_UI, 9),
        )
        style.map(
            "TPC.Treeview",
            background=[("selected", "#dce8d5")],
            foreground=[("selected", INK)],
        )
        style.configure(
            "TPC.Treeview.Heading",
            background=SURFACE_ALT,
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            font=(FONT_UI, 8, "bold"),
            padding=(8, 7),
        )
        style.map("TPC.Treeview.Heading", background=[("active", "#e2dccd")])
        style.configure(
            "Dark.TCombobox",
            fieldbackground="#10291d",
            background="#284f3b",
            foreground="#f1f8ec",
            arrowcolor=LIME,
            bordercolor="#315d47",
            lightcolor="#315d47",
            darkcolor="#315d47",
            padding=(6, 4),
            font=(FONT_UI, 9),
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", "#10291d"), ("disabled", "#10291d")],
            foreground=[("readonly", "#f1f8ec"), ("disabled", "#779183")],
            selectbackground=[("readonly", "#10291d")],
            selectforeground=[("readonly", "#f1f8ec")],
        )
        style.configure(
            "TPC.Vertical.TScrollbar",
            background=LINE_DARK,
            troughcolor=SURFACE_ALT,
            borderwidth=0,
            arrowsize=12,
        )

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root, tearoff=False)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="选择扫描目录…", accelerator="Ctrl+O", command=self.choose_directory)
        file_menu.add_separator()
        file_menu.add_command(label="导出终端学习手册…", accelerator="Ctrl+E", command=self.export_guide)
        file_menu.add_command(label="导出扫描报告 JSON…", command=self.export_report)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件", menu=file_menu)

        scan_menu = tk.Menu(menubar, tearoff=False)
        scan_menu.add_command(label="开始扫描", accelerator="F5", command=self.start_scan)
        self._menu_background = scan_menu
        scan_menu.add_checkbutton(
            label="窗口内静默检测",
            variable=self.background_var,
            command=self.toggle_background,
        )
        scan_menu.add_command(
            label="Windows 计划任务…",
            command=self.open_scheduler_dialog,
        )
        scan_menu.add_separator()
        scan_menu.add_command(label="打开后台报告目录", command=self.open_background_folder)
        menubar.add_cascade(label="检测", menu=scan_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="关于 TermPrecheck", command=self.show_about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.root.configure(menu=menubar)

    def _build_layout(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=28, pady=18)
        outer.pack(fill=tk.BOTH, expand=True)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(5, weight=1)

        self._build_topbar(outer)
        self._build_hero(outer)
        self._build_console(outer)
        self._build_summary(outer)
        self._build_warning(outer)
        self._build_notebook(outer)
        self._build_statusbar(outer)

    def _build_topbar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=BG)
        bar.grid(row=0, column=0, sticky="ew")
        left = tk.Frame(bar, bg=BG)
        left.pack(side=tk.LEFT)
        mark = tk.Canvas(left, width=44, height=44, bg=BG, highlightthickness=0)
        mark.pack(side=tk.LEFT)
        mark.create_polygon(
            9, 0, 35, 0, 44, 9, 44, 35, 35, 44, 9, 44, 0, 35, 0, 9,
            fill=FOREST,
            outline="",
            smooth=True,
        )
        mark.create_text(22, 21, text="T", fill=LIME, font=(FONT_MONO, 18, "bold"))
        mark.create_oval(30, 29, 35, 34, fill=LIME, outline="")
        brand = tk.Frame(left, bg=BG)
        brand.pack(side=tk.LEFT, padx=(12, 0))
        tk.Label(brand, text="TermPrecheck", bg=BG, fg=INK, font=(FONT_DISPLAY, 15, "bold"), anchor="w").pack(anchor="w")
        tk.Label(
            brand,
            text="TPC / 终端预检",
            bg=BG,
            fg=MUTED,
            font=(FONT_MONO, 8),
            anchor="w",
        ).pack(anchor="w")

        badges = tk.Frame(bar, bg=BG)
        badges.pack(side=tk.RIGHT)
        for text, color in (("●  只读扫描", GREEN), ("离线运行", MUTED), (f"v{__version__}", MUTED)):
            label = tk.Label(
                badges,
                text=text,
                bg="#ebe6d9",
                fg=color,
                font=(FONT_MONO, 8),
                padx=9,
                pady=5,
                bd=0,
                highlightthickness=1,
                highlightbackground=LINE,
            )
            label.pack(side=tk.LEFT, padx=(6, 0))

    def _build_hero(self, parent: tk.Frame) -> None:
        hero = tk.Frame(parent, bg=BG)
        hero.grid(row=1, column=0, sticky="ew", pady=(9, 0))
        tk.Label(
            hero,
            text="配置先看清，命令再放行。",
            bg=BG,
            fg=INK,
            font=(FONT_DISPLAY, 18, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        tk.Label(
            hero,
            text="扫描本地 Agent 配置，终端命令只做静态分级；不执行、不上传。",
            bg=BG,
            fg=INK_SOFT,
            font=(FONT_UI, 9),
            anchor="w",
        ).pack(side=tk.LEFT, padx=(14, 0), pady=(4, 0))

    def _build_console(self, parent: tk.Frame) -> None:
        console = tk.Frame(parent, bg=FOREST, padx=17, pady=11)
        console.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        console.grid_columnconfigure(0, weight=1)
        tk.Label(
            console,
            text="扫描目标  /  TARGET DIRECTORY",
            bg=FOREST,
            fg="#b8cdbd",
            font=(FONT_MONO, 8),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        row = tk.Frame(console, bg=FOREST)
        row.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        row.grid_columnconfigure(0, weight=1)
        self.path_entry = tk.Entry(
            row,
            textvariable=self.path_var,
            bg="#10281d",
            fg="#f1f8ec",
            insertbackground=LIME,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=1,
            highlightbackground="#325b46",
            highlightcolor=LIME,
            font=(FONT_MONO, 10),
        )
        self.path_entry.grid(row=0, column=0, sticky="ew", ipady=9)
        self.path_entry.bind("<Return>", lambda _event: self.start_scan())
        self.browse_button = tk.Button(
            row,
            text="浏览…",
            command=self.choose_directory,
            bg="#284f3b",
            fg="#f1f8ec",
            activebackground="#326147",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            padx=15,
            pady=9,
            font=(FONT_UI, 9),
            cursor="hand2",
        )
        self.browse_button.grid(row=0, column=1, padx=(8, 0))
        self.scan_button = tk.Button(
            row,
            text="开始扫描  →",
            command=self.start_scan,
            bg=LIME,
            fg=FOREST,
            activebackground=LIME_BRIGHT,
            activeforeground=FOREST,
            relief=tk.FLAT,
            bd=0,
            padx=22,
            pady=9,
            font=(FONT_UI, 9, "bold"),
            cursor="hand2",
        )
        self.scan_button.grid(row=0, column=2, padx=(8, 0))

        options = tk.Frame(console, bg=FOREST)
        options.grid(row=2, column=0, sticky="ew", pady=(7, 0))
        self.user_check = tk.Checkbutton(
            options,
            text="包含用户级配置",
            variable=self.include_user_var,
            bg=FOREST,
            fg="#dce9d9",
            activebackground=FOREST,
            activeforeground=LIME,
            selectcolor="#10281d",
            font=(FONT_UI, 9),
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.user_check.pack(side=tk.LEFT)
        self.background_check = tk.Checkbutton(
            options,
            text="窗口内静默检测",
            variable=self.background_var,
            command=self.toggle_background,
            bg=FOREST,
            fg="#dce9d9",
            activebackground=FOREST,
            activeforeground=LIME,
            selectcolor="#10281d",
            font=(FONT_UI, 9),
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.background_check.pack(side=tk.LEFT, padx=(18, 0))
        self.interval_combo = ttk.Combobox(
            options,
            textvariable=self.interval_var,
            values=tuple(INTERVALS),
            width=7,
            state="disabled",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.interval_combo.pack(side=tk.LEFT, padx=(6, 0))
        self.interval_combo.bind("<<ComboboxSelected>>", self._on_interval_changed)
        self.scheduler_button = tk.Button(
            options,
            text="计划任务…",
            command=self.open_scheduler_dialog,
            bg="#284f3b",
            fg="#eef7e9",
            activebackground="#326147",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            padx=9,
            pady=2,
            font=(FONT_UI, 8),
            cursor="hand2",
        )
        self.scheduler_button.pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(
            options,
            text="只读 · 离线 · 不执行命令",
            bg=FOREST,
            fg="#779384",
            font=(FONT_MONO, 8),
        ).pack(side=tk.RIGHT)

    def _build_summary(self, parent: tk.Frame) -> None:
        summary = tk.Frame(parent, bg=BG)
        summary.grid(row=3, column=0, sticky="ew", pady=(11, 0))
        summary.grid_columnconfigure(0, weight=1)
        head = tk.Frame(summary, bg=BG)
        head.grid(row=0, column=0, sticky="ew")
        self.verdict_label = tk.Label(
            head,
            textvariable=self.verdict_var,
            bg=BG,
            fg=INK,
            font=(FONT_DISPLAY, 14, "bold"),
            anchor="w",
        )
        self.verdict_label.pack(side=tk.LEFT)
        self.verdict_detail = tk.Label(
            head,
            textvariable=self.verdict_detail_var,
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
            anchor="w",
        )
        self.verdict_detail.pack(side=tk.LEFT, padx=(10, 0))
        self.ops_meta = tk.Label(
            head,
            textvariable=self.ops_meta_var,
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
            anchor="e",
        )
        self.ops_meta.pack(side=tk.RIGHT)

        metrics = tk.Frame(summary, bg=BG)
        metrics.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        for index in range(5):
            metrics.grid_columnconfigure(index, weight=1)
        self._metric_widgets = {}
        metric_specs = (
            ("critical", "严重 / CRITICAL", CRITICAL),
            ("high", "高 / HIGH", HIGH),
            ("medium", "中 / MEDIUM", MEDIUM),
            ("low", "低 / LOW", LOW),
            ("files", "已扫描 / FILES", LIME),
        )
        for index, (key, label, color) in enumerate(metric_specs):
            is_files = key == "files"
            card = tk.Frame(
                metrics,
                bg=FOREST if is_files else SURFACE,
                highlightthickness=1,
                highlightbackground=FOREST if is_files else LINE,
            )
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 7, 0))
            strip = tk.Frame(card, bg=color, height=2)
            strip.pack(fill=tk.X)
            body = tk.Frame(card, bg=FOREST if is_files else SURFACE, padx=12, pady=5)
            body.pack(fill=tk.X)
            tk.Label(
                body,
                text=label,
                bg=FOREST if is_files else SURFACE,
                fg="#80968a" if is_files else MUTED,
                font=(FONT_MONO, 8),
                anchor="w",
            ).pack(anchor="w")
            value = tk.Label(
                body,
                textvariable=self.metric_vars[key],
                bg=FOREST if is_files else SURFACE,
                fg=color,
                font=(FONT_DISPLAY, 17, "bold"),
                anchor="w",
            )
            value.pack(anchor="w", pady=(1, 0))
            self._metric_widgets[key] = value

    def _build_warning(self, parent: tk.Frame) -> None:
        self.warning_frame = tk.Frame(
            parent,
            bg=WARNING_BG,
            highlightthickness=1,
            highlightbackground=WARNING_LINE,
            padx=13,
            pady=7,
        )
        self.warning_label = tk.Label(
            self.warning_frame,
            text="扫描不完整，结果可能漏报。请查看“扫描问题”。",
            bg=WARNING_BG,
            fg=HIGH,
            font=(FONT_UI, 9),
            anchor="w",
        )
        self.warning_label.pack(fill=tk.X)
        self.warning_frame.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.warning_frame.grid_remove()

    def _build_notebook(self, parent: tk.Frame) -> None:
        self.notebook = ttk.Notebook(parent, style="TPC.TNotebook")
        self.notebook.grid(row=5, column=0, sticky="nsew", pady=(10, 0))
        self.findings_tab = tk.Frame(self.notebook, bg=BG)
        self.operations_tab = tk.Frame(self.notebook, bg=BG)
        self.knowledge_tab = tk.Frame(self.notebook, bg=BG)
        self.issues_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(self.findings_tab, text="发现")
        self.notebook.add(self.operations_tab, text="命令报告")
        self.notebook.add(self.knowledge_tab, text="知识库")
        self.notebook.add(self.issues_tab, text="扫描问题")
        self._build_findings_tab()
        self._build_operations_tab()
        self._build_knowledge_tab()
        self._build_issues_tab()

    def _tab_heading(self, parent: tk.Frame, left_text: str, meta_var: tk.StringVar) -> tk.Frame:
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill=tk.X, pady=(5, 5))
        tk.Label(
            bar,
            text=left_text,
            bg=BG,
            fg=INK,
            font=(FONT_UI, 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        tk.Label(bar, textvariable=meta_var, bg=BG, fg=MUTED, font=(FONT_MONO, 8)).pack(side=tk.LEFT, padx=(10, 0))
        return bar

    def _build_tree(
        self,
        parent: tk.Frame,
        columns: tuple[tuple[str, int, int], ...],
        *,
        height: int = 10,
    ) -> tk.Frame:
        holder = tk.Frame(
            parent,
            bg=SURFACE,
            highlightthickness=1,
            highlightbackground=LINE,
        )
        tree = ttk.Treeview(
            holder,
            columns=tuple(item[0] for item in columns),
            show="headings",
            style="TPC.Treeview",
            selectmode="browse",
            height=height,
        )
        for name, width, stretch in columns:
            tree.heading(name, text=name, anchor="w")
            tree.column(name, width=width, minwidth=60, stretch=bool(stretch), anchor="w")
        scrollbar = ttk.Scrollbar(
            holder,
            orient=tk.VERTICAL,
            command=tree.yview,
            style="TPC.Vertical.TScrollbar",
        )
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        tree._tpc_holder = holder  # type: ignore[attr-defined]
        return tree

    def _build_text_panel(
        self,
        parent: tk.Frame,
        *,
        bg: str = SURFACE,
        manage: bool = True,
    ) -> tk.Text:
        holder = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=LINE)
        if manage:
            holder.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(
            holder,
            bg=bg,
            fg=INK_SOFT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=16,
            pady=13,
            wrap=tk.WORD,
            font=(FONT_UI, 10),
            spacing1=0,
            spacing2=2,
            width=1,
            height=1,
            cursor="arrow",
        )
        scrollbar = ttk.Scrollbar(
            holder,
            orient=tk.VERTICAL,
            command=text.yview,
            style="TPC.Vertical.TScrollbar",
        )
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._configure_text_tags(text)
        text.configure(state=tk.DISABLED)
        text._tpc_holder = holder  # type: ignore[attr-defined]
        return text

    def _configure_text_tags(self, text: tk.Text) -> None:
        text.tag_configure("h1", font=(FONT_DISPLAY, 17, "bold"), foreground=INK, spacing1=3, spacing3=8)
        text.tag_configure("h2", font=(FONT_UI, 12, "bold"), foreground=FOREST, spacing1=12, spacing3=5)
        text.tag_configure("h3", font=(FONT_UI, 10, "bold"), foreground=INK, spacing1=9, spacing3=3)
        text.tag_configure("h4", font=(FONT_UI, 10, "bold"), foreground=FOREST_2, spacing1=8, spacing3=3)
        text.tag_configure("meta", font=(FONT_MONO, 8), foreground=MUTED, spacing3=10)
        text.tag_configure("section", font=(FONT_UI, 9, "bold"), foreground=FOREST_2, spacing1=10, spacing3=3)
        text.tag_configure("body", font=(FONT_UI, 10), foreground=INK_SOFT, spacing3=3)
        text.tag_configure("muted", font=(FONT_UI, 9), foreground=MUTED, spacing3=2)
        text.tag_configure("quote", font=(FONT_UI, 9), foreground=INK_SOFT, lmargin1=12, lmargin2=12, spacing3=3)
        text.tag_configure("bullet", font=(FONT_UI, 10), foreground=INK_SOFT, lmargin1=9, lmargin2=22, spacing3=3)
        text.tag_configure("code", font=(FONT_MONO, 9), foreground=FOREST_2, background="#f0ede3", spacing3=2)
        text.tag_configure("table", font=(FONT_MONO, 8), foreground=INK_SOFT, spacing3=1)
        text.tag_configure("bold", font=(FONT_UI, 10, "bold"), foreground=INK)
        text.tag_configure("critical", font=(FONT_UI, 10, "bold"), foreground=CRITICAL, spacing3=3)
        text.tag_configure("high", font=(FONT_UI, 10, "bold"), foreground=HIGH, spacing3=3)
        text.tag_configure("medium", font=(FONT_UI, 10, "bold"), foreground=MEDIUM, spacing3=3)
        text.tag_configure("low", font=(FONT_UI, 10, "bold"), foreground=LOW, spacing3=3)
        text.tag_configure("pass", font=(FONT_UI, 10, "bold"), foreground=GREEN, spacing3=3)

    def _build_findings_tab(self) -> None:
        self._tab_heading(self.findings_tab, "发现 / FINDINGS", self.findings_meta_var)
        body = tk.Frame(self.findings_tab, bg=BG)
        body.pack(fill=tk.BOTH, expand=True)
        body.grid_columnconfigure(0, weight=3, minsize=560)
        body.grid_columnconfigure(1, weight=2, minsize=380)
        body.grid_rowconfigure(0, weight=1)
        tree_holder = tk.Frame(body, bg=BG)
        tree_holder.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.findings_tree = self._build_tree(
            tree_holder,
            (("严重度", 88, False), ("标题", 310, True), ("位置", 270, True)),
        )
        self.findings_tree._tpc_holder.pack(fill=tk.BOTH, expand=True)  # type: ignore[attr-defined]
        self.findings_tree.bind("<<TreeviewSelect>>", self._on_finding_selected)
        self.findings_detail = self._build_text_panel(body, manage=False)
        self.findings_detail._tpc_holder.grid(row=0, column=1, sticky="nsew")  # type: ignore[attr-defined]
        self._set_detail_empty(self.findings_detail, "扫描后，在左侧选择一条发现查看解释。")

    def _action_button(
        self,
        parent: tk.Frame,
        text: str,
        command,
        *,
        accent: bool = False,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=FOREST if accent else SURFACE_ALT,
            fg="#f3f9ee" if accent else INK_SOFT,
            activebackground=FOREST_2 if accent else LINE,
            activeforeground="#ffffff" if accent else INK,
            disabledforeground=MUTED,
            relief=tk.FLAT,
            bd=0,
            padx=11,
            pady=4,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
            state=tk.DISABLED,
        )

    def _build_operations_tab(self) -> None:
        bar = self._tab_heading(
            self.operations_tab,
            "命令报告 / COMMAND REPORT",
            self.operations_meta_var,
        )
        tk.Label(
            bar,
            text="本次扫描识别到的全部命令；TPC 未执行它们。",
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
        ).pack(side=tk.RIGHT)

        actions = tk.Frame(self.operations_tab, bg=BG)
        actions.pack(fill=tk.X, pady=(0, 7))
        self.remember_button = self._action_button(
            actions,
            "记住选中的安全命令",
            self.remember_selected_operation,
            accent=True,
        )
        self.remember_button.pack(side=tk.LEFT)
        self.forget_button = self._action_button(
            actions,
            "撤销本条学习",
            self.forget_selected_operation,
        )
        self.forget_button.pack(side=tk.LEFT, padx=(6, 0))
        self.clear_learning_button = self._action_button(
            actions,
            "清除本项目学习",
            self.clear_project_learning,
        )
        self.clear_learning_button.pack(side=tk.LEFT, padx=(6, 0))
        tk.Label(
            actions,
            textvariable=self.learning_meta_var,
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
        ).pack(side=tk.LEFT, padx=(10, 0))
        self._export_guide_button = self._action_button(
            actions,
            "导出学习手册…",
            self.export_guide,
        )
        self._export_guide_button.pack(side=tk.RIGHT)

        body = tk.Frame(self.operations_tab, bg=BG)
        body.pack(fill=tk.BOTH, expand=True)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=0)
        body.grid_rowconfigure(1, weight=1)
        tree_holder = tk.Frame(body, bg=BG)
        tree_holder.grid(row=0, column=0, sticky="nsew")
        self.operations_tree = self._build_tree(
            tree_holder,
            (("状态", 90, False), ("命令", 370, True), ("来源", 230, True), ("位置", 230, True)),
            height=3,
        )
        self.operations_tree._tpc_holder.pack(fill=tk.BOTH, expand=True)  # type: ignore[attr-defined]
        self.operations_tree.bind("<<TreeviewSelect>>", self._on_operation_selected)
        self.operations_detail = self._build_text_panel(body, manage=False)
        self.operations_detail._tpc_holder.grid(  # type: ignore[attr-defined]
            row=1,
            column=0,
            sticky="nsew",
            pady=(9, 0),
        )
        self._set_detail_empty(
            self.operations_detail,
            "扫描配置中的命令后，这里列出本次识别到的全部命令和静态分级。",
        )

    def _build_knowledge_tab(self) -> None:
        self._tab_heading(self.knowledge_tab, "知识库 / KNOWLEDGE", self.knowledge_meta_var)
        self.knowledge_text = self._build_text_panel(self.knowledge_tab)
        self._set_detail_empty(
            self.knowledge_text,
            "未加载知识库。可选文件：项目 .termprecheck/knowledge.json；"
            "开启用户级配置时读取 ~/.termprecheck/knowledge.json。",
        )

    def _build_issues_tab(self) -> None:
        self._tab_heading(self.issues_tab, "扫描问题 / INCOMPLETE", self.issues_meta_var)
        self.issues_text = self._build_text_panel(self.issues_tab)
        self._set_detail_empty(self.issues_text, "本次扫描没有报告完整性问题。")

    def _build_statusbar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=SURFACE_ALT, padx=11, pady=6)
        bar.grid(row=6, column=0, sticky="ew", pady=(10, 0))
        tk.Label(
            bar,
            textvariable=self.status_var,
            bg=SURFACE_ALT,
            fg=INK_SOFT,
            font=(FONT_MONO, 8),
            anchor="w",
        ).pack(side=tk.LEFT)
        self.background_status_label = tk.Label(
            bar,
            textvariable=self.background_status_var,
            bg=SURFACE_ALT,
            fg=MUTED,
            font=(FONT_MONO, 8),
            anchor="e",
        )
        self.background_status_label.pack(side=tk.RIGHT)

    # -------------------------------------------------------------- scan flow

    def _startup(self) -> None:
        self.start_scan()
        if self._start_in_background:
            self.root.after(900, self._enable_background_from_startup)

    def _enable_background_from_startup(self) -> None:
        self.background_var.set(True)
        self.toggle_background()

    def _set_busy(self, busy: bool, status: str | None = None) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        self.scan_button.configure(state=state)
        self.browse_button.configure(state=state)
        if status:
            self.status_var.set(status)
        self.root.configure(cursor="watch" if busy else "")

    def start_scan(self) -> None:
        if self._busy:
            return
        target = self.path_var.get().strip()
        if not target:
            messagebox.showwarning("TermPrecheck", "请先选择要扫描的目录。", parent=self.root)
            return
        self._set_busy(True, "正在只读扫描…")
        self.root.update_idletasks()
        try:
            report = scan(target, include_user=self.include_user_var.get())
        except ScanTargetError as exc:
            self._set_busy(False, "扫描目标不可用")
            messagebox.showerror("无法扫描", str(exc), parent=self.root)
            return
        except Exception as exc:  # noqa: BLE001 - GUI boundary
            self._set_busy(False, "扫描内部错误")
            messagebox.showerror(
                "扫描失败",
                f"扫描过程中发生内部错误（{type(exc).__name__}）。",
                parent=self.root,
            )
            return
        self._apply_report(report, origin="manual")
        self._set_busy(False, f"扫描完成 · {len(report.files)} 个文件 · {report.duration_ms:.0f} ms")

    def _apply_report(self, report: ScanReport, *, origin: str) -> None:
        self.report = report
        counts = report.severity_counts()
        self.metric_vars["critical"].set(str(counts["critical"]))
        self.metric_vars["high"].set(str(counts["high"]))
        self.metric_vars["medium"].set(str(counts["medium"]))
        self.metric_vars["low"].set(str(counts["low"]))
        self.metric_vars["files"].set(str(len(report.files)))
        ops = report.operation_counts()
        self.ops_meta_var.set(
            f"命令 {ops['precleared']} 预放行 · {ops['learned']} 已学习 · "
            f"{ops['review']} 待确认 · {ops['flagged']} 已标记"
        )

        if report.issues:
            self.verdict_var.set("扫描不完整，结果可能漏报。")
            self.verdict_label.configure(fg=HIGH)
            self.verdict_detail_var.set(
                f"{len(report.issues)} 个读取/解析问题 · 已知发现 {len(report.findings)} 条"
            )
            self.warning_frame.grid(
                row=4,
                column=0,
                sticky="ew",
                pady=(10, 0),
            )
        elif not report.files:
            self.verdict_var.set("没有找到可扫描的配置。")
            self.verdict_label.configure(fg=MEDIUM)
            self.verdict_detail_var.set("换一个项目目录，或打开“包含用户级配置”后重试。")
            self.warning_frame.grid_remove()
        elif report.has_blocking_findings:
            self.verdict_var.set("发现需要处理的问题。")
            self.verdict_label.configure(fg=CRITICAL if counts["critical"] else HIGH)
            self.verdict_detail_var.set(
                f"critical / high 共 {counts['critical'] + counts['high']} 条；逐条查看再决定如何收窄。"
            )
            self.warning_frame.grid_remove()
        elif report.findings:
            self.verdict_var.set("没有 critical/high，但仍有值得看的配置。")
            self.verdict_label.configure(fg=MEDIUM)
            self.verdict_detail_var.set("中低风险项也需要结合项目场景判断。")
            self.warning_frame.grid_remove()
        else:
            self.verdict_var.set("没有命中当前规则集。")
            self.verdict_label.configure(fg=GREEN)
            self.verdict_detail_var.set("静态预检不等于运行时安全。")
            self.warning_frame.grid_remove()

        self.findings_meta_var.set(f"{len(report.findings)} 项 · {report.duration_ms:.0f} ms")
        self.operations_meta_var.set(
            f"{ops['total']} 条 · {ops['precleared']} 预放行 · {ops['learned']} 已学习 · "
            f"{ops['review']} 待确认 · {ops['flagged']} 已标记"
        )
        self.knowledge_meta_var.set(
            f"{len(report.knowledge.files)} 个来源 · {len(report.knowledge.notes)} 条笔记 · "
            f"{len(report.knowledge.lessons)} 节自定义课程"
        )
        self.issues_meta_var.set(f"{len(report.issues)} 项")
        self.notebook.tab(self.findings_tab, text=f"发现 · {len(report.findings)}")
        self.notebook.tab(self.operations_tab, text=f"命令报告 · {ops['total']}")
        self.notebook.tab(self.knowledge_tab, text=f"知识库 · {len(report.knowledge.files)}")
        self.notebook.tab(self.issues_tab, text=f"扫描问题 · {len(report.issues)}")

        self._fill_findings(report.findings)
        self._fill_operations(report)
        self._render_knowledge(report)
        self._render_issues(report)
        if self._export_guide_button is not None:
            self._export_guide_button.configure(state=tk.NORMAL)
        if self.learning_store.load_error:
            self.learning_meta_var.set("学习记录：损坏，已忽略")
        else:
            self.learning_meta_var.set(
                f"学习记录：{self.learning_store.learned_count(report.root)} 条"
            )

        if report.has_blocking_findings:
            self.root.title(
                f"TermPrecheck · {counts['critical'] + counts['high']} 条 critical/high"
            )
        else:
            self.root.title("TermPrecheck · 终端预检")
        if origin == "background":
            self.background_status_var.set(
                f"后台检测完成 · {len(report.findings)} 条发现 · {ops['total']} 条命令"
            )
            self.status_var.set(f"后台静默检测 · {len(report.files)} 个文件 · {report.duration_ms:.0f} ms")

    def _fill_findings(self, findings: list[Finding]) -> None:
        tree = self.findings_tree
        for item in tree.get_children():
            tree.delete(item)
        self._findings.clear()
        for index, finding in enumerate(findings):
            iid = f"finding-{index}"
            location = finding.location.path
            if finding.location.line is not None:
                location += f":{finding.location.line}"
            tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    finding.severity.label,
                    _clean(finding.title),
                    _clean(location),
                ),
                tags=(finding.severity.value,),
            )
            self._findings[iid] = finding
        for severity, background in SEVERITY_BACKGROUNDS.items():
            tree.tag_configure(severity, background=background, foreground=INK_SOFT)
        tree.tag_configure("critical", background=CRITICAL_BG, foreground=CRITICAL)
        tree.tag_configure("high", background=HIGH_BG, foreground=HIGH)
        tree.tag_configure("medium", background=MEDIUM_BG, foreground=MEDIUM)
        tree.tag_configure("low", background=LOW_BG, foreground=LOW)
        if findings:
            first = tree.get_children()[0]
            tree.selection_set(first)
            tree.focus(first)
            self._show_finding(first)
        else:
            self._set_detail_empty(
                self.findings_detail,
                "没有可展示的发现。这代表静态规则未命中，不代表 Agent 运行时安全。",
            )

    def _fill_operations(self, report: ScanReport) -> None:
        tree = self.operations_tree
        for item in tree.get_children():
            tree.delete(item)
        self._operations.clear()
        for index, operation in enumerate(report.operations):
            iid = f"operation-{index}"
            state = operation.state.value
            location = operation.location.path
            if operation.location.line is not None:
                location += f":{operation.location.line}"
            command = operation.command or operation.label
            if len(command) > 130:
                command = command[:130] + "…"
            tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    operation.state.label,
                    _clean(command),
                    _clean(operation.source),
                    _clean(location),
                ),
                tags=(state,),
            )
            self._operations[iid] = operation
        tree.tag_configure("precleared", background="#edf5e8", foreground=GREEN)
        tree.tag_configure("learned", background="#e7f1e8", foreground=FOREST_2)
        tree.tag_configure("review", background=WARNING_BG, foreground=HIGH)
        tree.tag_configure("flagged", background=CRITICAL_BG, foreground=CRITICAL)
        if report.operations:
            first = tree.get_children()[0]
            tree.selection_set(first)
            tree.focus(first)
            self._show_operation(first)
        else:
            self._set_detail_empty(
                self.operations_detail,
                "本次配置中没有可预检的命令。只有 hooks、MCP command/args 等命令字段会被收集。",
            )
        self._update_learning_buttons()

    def _on_finding_selected(self, _event=None) -> None:
        selection = self.findings_tree.selection()
        if selection:
            self._show_finding(selection[0])

    def _show_finding(self, iid: str) -> None:
        finding = self._findings.get(iid)
        if finding is None:
            return
        text = self.findings_detail
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        text.insert(tk.END, f"{finding.severity.label} / {finding.severity.value.upper()}\n", (finding.severity.value,))
        text.insert(tk.END, _clean(finding.title) + "\n", "h1")
        text.insert(
            tk.END,
            f"{finding.rule_id}  ·  {finding.category}\n{_clean(finding.location.display())}\n",
            "meta",
        )
        for label, value in (
            ("它在做什么", finding.what_it_does),
            ("最坏会发生什么", finding.consequence),
            ("建议怎么改", finding.recommendation),
        ):
            text.insert(tk.END, label + "\n", "section")
            text.insert(tk.END, _clean(value) + "\n", "body")
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)

    def _on_operation_selected(self, _event=None) -> None:
        selection = self.operations_tree.selection()
        if selection:
            self._show_operation(selection[0])
        else:
            self._update_learning_buttons()

    def _selected_operation(self):
        selection = self.operations_tree.selection()
        if not selection:
            return None
        return self._operations.get(selection[0])

    def _show_operation(self, iid: str) -> None:
        operation = self._operations.get(iid)
        if operation is None:
            self._update_learning_buttons()
            return
        text = self.operations_detail
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        tag = {
            OperationState.PRECLEARED: "pass",
            OperationState.LEARNED: "pass",
            OperationState.REVIEW: "high",
            OperationState.FLAGGED: "critical",
        }[operation.state]
        text.insert(tk.END, f"{operation.state.label}\n", tag)
        text.insert(tk.END, "配置中的命令（TPC 没有执行；已对已知凭据脱敏）\n", "section")
        text.insert(tk.END, (operation.command or "（未提供）") + "\n", "code")
        text.insert(tk.END, _clean(operation.label) + "\n", "h3")
        text.insert(tk.END, f"{_clean(operation.source)}\n{_clean(operation.location.display())}\n", "meta")
        text.insert(tk.END, "判定说明\n", "section")
        text.insert(tk.END, _clean(operation.reason) + "\n", "body")
        if operation.rule_id:
            text.insert(tk.END, f"\n关联 finding 规则：{operation.rule_id}\n", "muted")
        if operation.state is OperationState.REVIEW:
            text.insert(
                tk.END,
                "\n如果已人工确认此精确命令只做预期操作，可在上方“记住选中的安全命令”。"
                "学习不会覆盖危险规则或已有 finding。\n",
                "muted",
            )
        elif operation.state is OperationState.LEARNED:
            text.insert(
                tk.END,
                "\n这条状态来自本项目之前的学习记录；可在上方撤销。\n",
                "muted",
            )
        elif operation.state is OperationState.FLAGGED:
            text.insert(
                tk.END,
                "\n危险规则优先级高于学习记录，这条命令不能被学习为安全。\n",
                "muted",
            )
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)
        self._update_learning_buttons()

    def _update_learning_buttons(self) -> None:
        if not hasattr(self, "remember_button"):
            return
        operation = self._selected_operation()
        report = self.report
        remember = operation is not None and operation.state is OperationState.REVIEW
        forget = operation is not None and operation.state is OperationState.LEARNED
        learned_count = (
            self.learning_store.learned_count(report.root) if report is not None else 0
        )
        self.remember_button.configure(
            state=tk.NORMAL if remember else tk.DISABLED,
            bg=FOREST if remember else SURFACE_ALT,
            fg="#f3f9ee" if remember else MUTED,
            cursor="hand2" if remember else "",
        )
        self.forget_button.configure(state=tk.NORMAL if forget else tk.DISABLED)
        self.clear_learning_button.configure(
            state=tk.NORMAL if learned_count else tk.DISABLED
        )
        if report is not None:
            self.learning_meta_var.set(f"学习记录：{learned_count} 条")

    def _rescan_after_learning(self, fingerprint: str | None, status: str) -> None:
        self.start_scan()
        if fingerprint:
            for iid, operation in self._operations.items():
                if operation.fingerprint == fingerprint:
                    self.operations_tree.selection_set(iid)
                    self.operations_tree.focus(iid)
                    self._show_operation(iid)
                    break
        self.status_var.set(status)

    def remember_selected_operation(self) -> None:
        operation = self._selected_operation()
        if operation is None or self.report is None:
            return
        if operation.state is not OperationState.REVIEW:
            return
        try:
            self.learning_store.learn_safe(
                self.report.root,
                operation.fingerprint,
                operation.label,
            )
        except (LearningError, OSError) as exc:
            messagebox.showerror("学习失败", str(exc), parent=self.root)
            return
        self._rescan_after_learning(
            operation.fingerprint,
            "已记住为安全；后续扫描和后台检测会自动应用，危险规则仍优先。",
        )

    def forget_selected_operation(self) -> None:
        operation = self._selected_operation()
        if operation is None or self.report is None:
            return
        try:
            self.learning_store.forget_safe(
                self.report.root,
                operation.fingerprint,
            )
        except OSError as exc:
            messagebox.showerror("撤销失败", str(exc), parent=self.root)
            return
        self._rescan_after_learning(
            operation.fingerprint,
            "已撤销这条学习记录。",
        )

    def clear_project_learning(self) -> None:
        if self.report is None:
            return
        if not messagebox.askyesno(
            "清除学习记录",
            "清除本项目全部自动学习记录？这不会删除扫描报告或配置。",
            parent=self.root,
        ):
            return
        try:
            self.learning_store.clear_project(self.report.root)
        except OSError as exc:
            messagebox.showerror("清除失败", str(exc), parent=self.root)
            return
        self._rescan_after_learning(None, "已清除本项目的自动学习记录。")

    # --------------------------------------------------------------- rendering

    def _set_detail_empty(self, text: tk.Text, message: str) -> None:
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        text.insert(tk.END, message, "muted")
        text.configure(state=tk.DISABLED)

    def _render_knowledge(self, report: ScanReport) -> None:
        text = self.knowledge_text
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        knowledge = report.knowledge
        text.insert(tk.END, "本地知识库\n", "h2")
        if not knowledge.files:
            text.insert(
                tk.END,
                "本次没有加载知识库。可创建项目级或用户级 knowledge.json，"
                "让后续命令报告与学习手册使用你的上下文。\n",
                "body",
            )
        else:
            text.insert(tk.END, "已读取：\n", "section")
            for source in knowledge.files:
                label = source
                if source.startswith(".termprecheck/"):
                    label += "  （项目内容，未验证）"
                text.insert(tk.END, f"• {_clean(label)}\n", "body")
        untrusted = [
            item
            for item in (*knowledge.notes, *knowledge.lessons)
            if not item.trusted
        ]
        if untrusted:
            text.insert(
                tk.END,
                "\n⚠ 项目知识库内容可能由仓库作者控制，只是可阅读的数据，"
                "不是 TPC 的安全结论或执行指令；不要执行其中出现的命令。\n",
                "high",
            )
        text.insert(tk.END, "\n规则\n", "section")
        text.insert(
            tk.END,
            "项目知识库可以补充笔记和资料，但不能让命令自我豁免，内容也未经安全验证。"
            "只有个人知识库的 safe_commands 会参与静态预分级；"
            "任何现有 finding 都不会被知识库压制。\n",
            "body",
        )
        if knowledge.notes:
            text.insert(tk.END, "\n笔记\n", "section")
            for note in knowledge.notes:
                source = note.source if note.trusted else f"{note.source} · 未验证"
                text.insert(tk.END, f"{_clean(note.key)}  ", "bold")
                text.insert(tk.END, _clean(note.note) + "\n", "body")
                text.insert(tk.END, source + "\n", "muted")
        if knowledge.lessons:
            text.insert(tk.END, "\n自定义课程\n", "section")
            for lesson in knowledge.lessons:
                source = lesson.source if lesson.trusted else f"{lesson.source} · 未验证"
                text.insert(tk.END, _clean(lesson.title) + "\n", "h3")
                text.insert(tk.END, _clean(lesson.body) + "\n", "body")
                text.insert(tk.END, source + "\n", "muted")
        if not knowledge.notes and not knowledge.lessons and knowledge.files:
            text.insert(tk.END, "\n尚未包含 notes 或 lessons。\n", "muted")
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)

    def _render_issues(self, report: ScanReport) -> None:
        text = self.issues_text
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        if not report.issues:
            text.insert(tk.END, "本次扫描没有报告完整性问题。\n", "body")
            text.insert(tk.END, "退出码 0 或 1 表示扫描完整。\n", "muted")
        else:
            text.insert(
                tk.END,
                "这些问题使扫描不完整，退出码为 2。已知发现仍会显示。\n",
                "body",
            )
            for issue in report.issues:
                text.insert(tk.END, "\n", "body")
                text.insert(tk.END, f"{issue.kind}  ·  {_clean(issue.path)}", "h3")
                if issue.line:
                    text.insert(tk.END, f":{issue.line}", "meta")
                text.insert(tk.END, "\n" + _clean(issue.message) + "\n", "body")
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)

    # --------------------------------------------------------------- commands

    def choose_directory(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="选择要扫描的项目目录",
            initialdir=self.path_var.get() or str(Path.cwd()),
            mustexist=True,
        )
        if chosen:
            self.path_var.set(chosen)

    def export_guide(self) -> None:
        if self.report is None:
            messagebox.showinfo("TermPrecheck", "请先完成一次扫描。", parent=self.root)
            return
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出终端学习手册",
            defaultextension=".md",
            initialfile="tpc-learning-guide.md",
            filetypes=(("Markdown", "*.md"), ("Text", "*.txt"), ("All files", "*.*")),
        )
        if not target:
            return
        overwrite = False
        if Path(target).exists():
            overwrite = messagebox.askyesno(
                "覆盖文件",
                "目标文件已存在，是否覆盖？",
                parent=self.root,
            )
            if not overwrite:
                return
        try:
            path = write_guide(self.report, target, overwrite=overwrite)
        except GuideWriteError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        self.status_var.set(f"学习手册已导出 · {path}")

    def export_report(self) -> None:
        if self.report is None:
            messagebox.showinfo("TermPrecheck", "请先完成一次扫描。", parent=self.root)
            return
        target = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出扫描报告",
            defaultextension=".json",
            initialfile="tpc-report.json",
            filetypes=(("JSON", "*.json"), ("All files", "*.*")),
        )
        if not target:
            return
        try:
            Path(target).write_text(
                json.dumps(self.report.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            messagebox.showerror("导出失败", f"无法写入报告：{exc}", parent=self.root)
            return
        self.status_var.set(f"扫描报告已导出 · {target}")

    def show_about(self) -> None:
        messagebox.showinfo(
            "关于 TermPrecheck",
            "TermPrecheck / TPC / 终端预检\n"
            f"版本 {__version__}\n\n"
            "只读、离线的 AI Agent 配置预检器。\n"
            "不执行配置中的命令，不访问外网，不修改被扫描的配置。\n\n"
            "命令分级是静态结果；已学习放行只影响预检分组，不代表运行时保证。\n"
            "学习记录只保存在本机应用数据中，危险规则始终优先。",
            parent=self.root,
        )

    # --------------------------------------------------------------- background

    def toggle_background(self) -> None:
        if self.background_var.get():
            self._start_background()
        else:
            self._stop_background()

    def _start_background(self) -> None:
        target = self.path_var.get().strip()
        try:
            target_path = Path(target).expanduser()
        except (OSError, RuntimeError):
            target_path = None
        if not target_path or not target_path.is_dir():
            self.background_var.set(False)
            messagebox.showerror(
                "无法启用后台检测",
                "扫描目录不存在或不是目录。",
                parent=self.root,
            )
            return
        interval_seconds = INTERVALS.get(self.interval_var.get(), INTERVALS[DEFAULT_INTERVAL])
        self._stop_background(silent=True)
        monitor = BackgroundMonitor(
            str(target_path),
            include_user=self.include_user_var.get(),
            interval_seconds=interval_seconds,
        )
        self._background_monitor = monitor
        self._background_target = str(target_path)
        monitor.start()
        self.interval_combo.configure(state="readonly")
        self.background_status_var.set(
            f"后台静默检测中 · 每 {self.interval_var.get()} · 关闭程序会停止"
        )
        self.background_status_label.configure(fg=GREEN)
        self.status_var.set(
            f"后台静默检测已启用 · {_short_path(str(target_path), 60)} · 窗口已最小化"
        )
        self.root.after(350, self.root.iconify)

    def _stop_background(self, *, silent: bool = False) -> None:
        monitor = self._background_monitor
        if monitor is not None:
            monitor.stop()
        self._background_monitor = None
        self._background_target = None
        self.interval_combo.configure(state="disabled")
        self.background_status_var.set("后台检测关闭")
        self.background_status_label.configure(fg=MUTED)
        if not silent:
            self.status_var.set("后台静默检测已停止")

    def _on_interval_changed(self, _event=None) -> None:
        if self._background_monitor is not None:
            self._start_background()

    def open_scheduler_dialog(self) -> None:
        target_text = self.path_var.get().strip()
        if not target_text:
            messagebox.showwarning("TermPrecheck", "请先选择扫描目录。", parent=self.root)
            return
        try:
            target = Path(target_text).expanduser().resolve()
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("无法使用计划任务", str(exc), parent=self.root)
            return
        if not target.is_dir():
            messagebox.showerror(
                "无法使用计划任务",
                "计划任务扫描目录不存在或不是目录。",
                parent=self.root,
            )
            return
        exe = packaged_exe()
        task_name = task_name_for_project(target)
        report_path = default_background_report_path()

        dialog = tk.Toplevel(self.root)
        dialog.title("TermPrecheck · Windows 计划任务")
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        frame = tk.Frame(dialog, bg=BG, padx=22, pady=18)
        frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            frame,
            text="后台静默检测 · Windows 计划任务",
            bg=BG,
            fg=INK,
            font=(FONT_DISPLAY, 15, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            frame,
            text=(
                "把无窗口检测注册到 Windows 任务计划程序。关闭 TermPrecheck "
                "或重新登录 Windows 后，它仍会按间隔运行；仅当当前用户已登录时执行。"
            ),
            bg=BG,
            fg=INK_SOFT,
            font=(FONT_UI, 9),
            justify=tk.LEFT,
            wraplength=650,
            anchor="w",
        ).pack(anchor="w", pady=(5, 5))
        tk.Label(
            frame,
            text=(
                "为让单文件 exe 在计划任务中稳定解包，TPC 会在本机状态目录生成一个"
                "固定内容的隐藏启动器；它只设置可写临时目录并启动本程序，不运行配置命令。"
            ),
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
            justify=tk.LEFT,
            wraplength=650,
            anchor="w",
        ).pack(anchor="w", pady=(0, 12))

        path_box = tk.Frame(frame, bg=SURFACE, highlightthickness=1, highlightbackground=LINE, padx=11, pady=9)
        path_box.pack(fill=tk.X)
        tk.Label(path_box, text="扫描目标", bg=SURFACE, fg=MUTED, font=(FONT_UI, 8)).pack(anchor="w")
        tk.Label(
            path_box,
            text=_short_path(str(target), 86),
            bg=SURFACE,
            fg=INK_SOFT,
            font=(FONT_MONO, 8),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))
        tk.Label(
            path_box,
            text=f"任务名：{task_name}",
            bg=SURFACE,
            fg=MUTED,
            font=(FONT_MONO, 8),
            anchor="w",
        ).pack(anchor="w", pady=(4, 0))
        tk.Label(
            path_box,
            text=f"报告：{_short_path(str(report_path), 110)}",
            bg=SURFACE,
            fg=MUTED,
            font=(FONT_MONO, 8),
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        options = tk.Frame(frame, bg=BG)
        options.pack(fill=tk.X, pady=(12, 0))
        include_var = tk.BooleanVar(value=self.include_user_var.get())
        include_check = tk.Checkbutton(
            options,
            text="包含用户级配置",
            variable=include_var,
            bg=BG,
            fg=INK_SOFT,
            activebackground=BG,
            activeforeground=INK,
            selectcolor=SURFACE_ALT,
            font=(FONT_UI, 9),
            bd=0,
            highlightthickness=0,
        )
        include_check.pack(side=tk.LEFT)
        tk.Label(options, text="间隔", bg=BG, fg=MUTED, font=(FONT_UI, 9)).pack(side=tk.LEFT, padx=(18, 6))
        interval_var = tk.StringVar(value="15 分钟")
        interval_combo = ttk.Combobox(
            options,
            textvariable=interval_var,
            values=("5 分钟", "15 分钟", "30 分钟", "60 分钟"),
            state="readonly",
            width=8,
            font=(FONT_UI, 9),
        )
        interval_combo.pack(side=tk.LEFT)

        status_var = tk.StringVar(value="正在查询任务状态…")
        status_label = tk.Label(
            frame,
            textvariable=status_var,
            bg=BG,
            fg=MUTED,
            font=(FONT_UI, 8),
            justify=tk.LEFT,
            anchor="w",
            wraplength=590,
        )
        status_label.pack(fill=tk.X, pady=(11, 0))
        if exe is None:
            tk.Label(
                frame,
                text="当前从 Python 源码运行；注册计划任务只支持打包后的 TermPrecheck.exe。",
                bg=WARNING_BG,
                fg=HIGH,
                font=(FONT_UI, 8),
                justify=tk.LEFT,
                anchor="w",
                wraplength=590,
                padx=9,
                pady=6,
            ).pack(fill=tk.X, pady=(9, 0))

        buttons = tk.Frame(frame, bg=BG)
        buttons.pack(fill=tk.X, pady=(14, 0))

        def refresh_status() -> None:
            try:
                result = query_background_task(target)
            except SchedulerError as exc:
                status_label.configure(fg=HIGH)
                status_var.set(str(exc))
                return
            text = result.message if result.ok else "当前项目尚未注册计划任务。"
            status_label.configure(fg=GREEN if result.ok else MUTED)
            lines = text.splitlines()
            status_var.set("\n".join(lines[:12]))

        def create_task() -> None:
            if exe is None:
                messagebox.showerror("无法注册", "请运行打包后的 TermPrecheck.exe。", parent=dialog)
                return
            interval_minutes = int(interval_var.get().split()[0])
            if not messagebox.askyesno(
                "注册计划任务",
                f"将在 Windows 任务计划程序中创建/更新任务：\n\n{task_name}\n\n"
                f"每 {interval_minutes} 分钟无窗口扫描一次；关闭本程序后仍会运行。继续？",
                parent=dialog,
            ):
                return
            buttons.configure(cursor="watch")
            dialog.update_idletasks()
            try:
                result = register_background_task(
                    exe,
                    target,
                    include_user=include_var.get(),
                    interval_minutes=interval_minutes,
                )
            except SchedulerError as exc:
                messagebox.showerror("计划任务失败", str(exc), parent=dialog)
                refresh_status()
                return
            finally:
                buttons.configure(cursor="")
            if result.ok:
                messagebox.showinfo("计划任务", result.message, parent=dialog)
                self.background_status_var.set("Windows 计划任务已注册")
                self.background_status_label.configure(fg=GREEN)
            else:
                messagebox.showerror("计划任务失败", result.message, parent=dialog)
            refresh_status()

        def delete_task() -> None:
            if not messagebox.askyesno(
                "移除计划任务",
                f"移除本项目的计划任务？\n\n{task_name}",
                parent=dialog,
            ):
                return
            try:
                result = remove_background_task(target)
            except SchedulerError as exc:
                messagebox.showerror("移除失败", str(exc), parent=dialog)
                return
            if result.ok:
                messagebox.showinfo("计划任务", result.message, parent=dialog)
                self.background_status_var.set("Windows 计划任务已移除")
            else:
                messagebox.showerror("移除计划任务", result.message, parent=dialog)
            refresh_status()

        def _close_dialog() -> None:
            try:
                dialog.grab_release()
            except tk.TclError:
                pass
            dialog.destroy()

        register_button = self._action_button(
            buttons,
            "注册 / 更新计划任务",
            create_task,
            accent=True,
        )
        register_button.configure(state=tk.NORMAL if exe is not None else tk.DISABLED)
        register_button.pack(side=tk.LEFT)
        remove_button = self._action_button(buttons, "移除计划任务", delete_task)
        remove_button.configure(state=tk.NORMAL)
        remove_button.pack(side=tk.LEFT, padx=(7, 0))
        close_button = self._action_button(buttons, "关闭", _close_dialog)
        close_button.pack(side=tk.RIGHT)

        dialog.protocol("WM_DELETE_WINDOW", _close_dialog)
        self.root.update_idletasks()
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + 120
        y = self.root.winfo_rooty() + 100
        dialog.geometry(f"+{x}+{y}")
        refresh_status()

    def _poll_background(self) -> None:
        if self._closing:
            return
        monitor = self._background_monitor
        if monitor is not None:
            while True:
                try:
                    event = monitor.events.get_nowait()
                except queue.Empty:
                    break
                self._handle_background_event(event)
        self.root.after(300, self._poll_background)

    def _handle_background_event(self, event: BackgroundEvent) -> None:
        if event.error and event.report is None:
            self.background_status_var.set(f"后台检测失败 · {_clean(event.error)}")
            self.background_status_label.configure(fg=HIGH)
            return
        if event.report is not None:
            self._apply_report(event.report, origin="background")
            if event.error:
                self.background_status_var.set(
                    f"后台完成 {event.finished_at[11:19]}，但报告保存失败 · {_clean(event.error)}"
                )
                self.background_status_label.configure(fg=HIGH)
            else:
                saved = _short_path(str(event.report_path)) if event.report_path else "未保存"
                self.background_status_var.set(
                    f"后台完成 {event.finished_at[11:19]} · {saved}"
                )
                self.background_status_label.configure(fg=GREEN)

    def open_background_folder(self) -> None:
        path = default_background_report_path().parent
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("后台报告目录", str(path), parent=self.root)
        except OSError as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=self.root)

    # ------------------------------------------------------------------ close

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._stop_background(silent=True)
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main(
    *,
    path: str = ".",
    include_user: bool = False,
    start_background: bool = False,
    initial_tab: int = 0,
) -> int:
    _enable_high_dpi()
    try:
        root = tk.Tk()
    except tk.TclError:
        return 2
    app = TermPrecheckApp(
        root,
        initial_path=path,
        include_user=include_user,
        start_background=start_background,
        initial_tab=initial_tab,
    )
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app._on_close()
    return 0
