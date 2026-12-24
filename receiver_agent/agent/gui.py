"""Desktop GUI for configuring, monitoring, and running the standalone Vision Through WiFi Receiver Agent."""

from __future__ import annotations

import json
import logging
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, Callable, Deque, Dict, Optional

import httpx

from agent import __version__
from agent.agent import ReceiverAgent
from agent.config import (
    AgentConfig,
    default_config_path,
    load_raw_config_dict,
    validate_config_input,
)
from agent.device_info import DeviceInfo
from agent.network_scanner import list_available_wifi_interfaces

AUTO_INTERFACE_LABEL = "تلقائي (أول بطاقة Wi-Fi متاحة)"
LOG_LEVELS = ("INFO", "DEBUG", "WARNING", "ERROR")
LOG_FILTERS = ("الكل (All)", "تحذيرات وأخطاء (WARN+)", "أخطاء فقط (ERROR)")

# Cohesive design tokens aligned with Central Controller (Slate + Blue)
PALETTE = {
    "bg_app": "#f1f5f9",
    "bg_surface": "#ffffff",
    "bg_subtle": "#f8fafc",
    "bg_header": "#0b1120",
    "border": "#e2e8f0",
    "border_strong": "#cbd5e1",
    "text_primary": "#0f172a",
    "text_secondary": "#334155",
    "text_muted": "#64748b",
    "text_on_dark": "#f8fafc",
    "text_on_dark_muted": "#94a3b8",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_soft": "#dbeafe",
    "accent_fg": "#1e40af",
    "success_bg": "#dcfce7",
    "success_fg": "#166534",
    "warning_bg": "#fef3c7",
    "warning_fg": "#92400e",
    "danger_bg": "#fee2e2",
    "danger_fg": "#991b1b",
    "neutral_bg": "#e2e8f0",
    "neutral_fg": "#1e293b",
    "term_bg": "#0f172a",
    "term_fg": "#e2e8f0",
}

STATUS_LABELS_AR = {
    "Idle": "جاهز (Idle)",
    "Configuring": "جارٍ التهيئة (Configuring)",
    "Recording": "قيد التسجيل (Recording)",
    "Stopping": "جارٍ الإيقاف (Stopping)",
    "Scanning": "مسح الشبكات (Scanning)",
    "Uploading": "جارٍ الرفع (Uploading)",
    "Upload Complete": "اكتمل الرفع (Upload Complete)",
    "Error": "خطأ (Error)",
}


class _QueueLogHandler(logging.Handler):
    """Thread-safe bounded logging handler forwarding formatted records to the Tkinter UI queue."""

    def __init__(self, log_queue: "queue.Queue[str]") -> None:
        super().__init__()
        self._queue = log_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            try:
                self._queue.put_nowait(msg)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._queue.put_nowait(msg)
                except queue.Full:
                    pass
        except Exception:
            pass


def configure_agent_logging(
    config: AgentConfig, gui_handler: Optional[logging.Handler] = None
) -> None:
    """Configure root logging safely for both console and windowed (.exe) modes."""
    level = getattr(logging, config.log_level.upper(), logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        config.log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(level)
    for existing in list(root.handlers):
        root.removeHandler(existing)
        if existing is not gui_handler:
            try:
                existing.close()
            except Exception:
                pass
    root.addHandler(file_handler)

    if sys.stdout is not None:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(fmt)
        root.addHandler(stream_handler)

    if gui_handler is not None:
        gui_handler.setFormatter(fmt)
        root.addHandler(gui_handler)


class ReceiverAgentGUI:
    """Tkinter configuration, live monitoring, and runtime control window for the Receiver Agent."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = Path(config_path).resolve() if config_path else default_config_path()
        self.root = tk.Tk()
        self.root.title("Vision Through WiFi — عميل جهاز الاستقبال")
        self.root.geometry("960x740")
        self.root.minsize(840, 640)
        self.root.configure(bg=PALETTE["bg_app"])

        self._agent: Optional[ReceiverAgent] = None
        self._starting_agent: Optional[ReceiverAgent] = None
        self._agent_lock = threading.Lock()
        self._starting = False
        self._stopping = False
        self._closing = False
        self._start_cancel_event = threading.Event()
        self._pending_stop_callbacks: list[Callable[[], None]] = []
        self._loading_form = False
        self._dirty = False

        self._log_queue: "queue.Queue[str]" = queue.Queue(maxsize=2000)
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._log_buffer: Deque[str] = deque(maxlen=1500)
        self._gui_log_handler = _QueueLogHandler(self._log_queue)
        self._auto_scroll = True
        self._token_visible = False
        self._mqtt_pass_visible = False

        self._field_widgets: Dict[str, tk.Widget] = {}
        self._field_tabs: Dict[str, int] = {}
        self._editable_widgets: list[tk.Widget] = []

        self._configure_styles()
        self._init_vars()
        self._build_ui()
        self._bind_shortcuts()
        self._load_initial_values()

        # Defer interface enumeration slightly so window appears instantaneously
        self.root.after(80, lambda: self._refresh_wifi_interfaces(silent=True))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(200, self._poll_ui_updates)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass

        self.root.option_add("*Font", ("Segoe UI", 9))

        style.configure("App.TFrame", background=PALETTE["bg_app"])
        style.configure("Card.TFrame", background=PALETTE["bg_surface"])
        style.configure("Subtle.TFrame", background=PALETTE["bg_subtle"])

        style.configure(
            "CardTitle.TLabel",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_primary"],
            font=("Segoe UI", 10, "bold"),
        )
        style.configure(
            "FieldLabel.TLabel",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Hint.TLabel",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_muted"],
            font=("Segoe UI", 8),
        )
        style.configure(
            "SubHeader.TLabel",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_muted"],
            font=("Segoe UI", 9),
        )
        style.configure(
            "Card.TCheckbutton",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_secondary"],
            font=("Segoe UI", 9),
        )

        # Notebook styling
        style.configure(
            "Modern.TNotebook",
            background=PALETTE["bg_app"],
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "Modern.TNotebook.Tab",
            background=PALETTE["neutral_bg"],
            foreground=PALETTE["text_secondary"],
            padding=(14, 7),
            font=("Segoe UI", 9, "bold"),
            borderwidth=0,
        )
        style.map(
            "Modern.TNotebook.Tab",
            background=[("selected", PALETTE["bg_surface"]), ("active", "#cbd5e1")],
            foreground=[("selected", PALETTE["accent"])],
        )

        # Buttons
        style.configure(
            "Primary.TButton",
            background=PALETTE["accent"],
            foreground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            padding=(14, 7),
            borderwidth=0,
        )
        style.map(
            "Primary.TButton",
            background=[
                ("disabled", "#93c5fd"),
                ("pressed", PALETTE["accent_hover"]),
                ("active", PALETTE["accent_hover"]),
            ],
            foreground=[("disabled", "#f8fafc")],
        )

        style.configure(
            "Danger.TButton",
            background="#dc2626",
            foreground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            padding=(12, 7),
            borderwidth=0,
        )
        style.map(
            "Danger.TButton",
            background=[
                ("disabled", "#fca5a5"),
                ("pressed", "#b91c1c"),
                ("active", "#b91c1c"),
            ],
            foreground=[("disabled", "#fef2f2")],
        )

        style.configure(
            "Secondary.TButton",
            background=PALETTE["bg_surface"],
            foreground=PALETTE["text_primary"],
            font=("Segoe UI", 9),
            padding=(10, 6),
            bordercolor=PALETTE["border_strong"],
            borderwidth=1,
        )
        style.map(
            "Secondary.TButton",
            background=[("disabled", "#f1f5f9"), ("active", "#f8fafc")],
            foreground=[("disabled", "#94a3b8")],
        )

        style.configure(
            "Small.TButton",
            background=PALETTE["bg_subtle"],
            foreground=PALETTE["text_secondary"],
            font=("Segoe UI", 8),
            padding=(8, 4),
            bordercolor=PALETTE["border_strong"],
            borderwidth=1,
        )
        style.map(
            "Small.TButton",
            background=[("disabled", "#f1f5f9"), ("active", "#e2e8f0")],
        )

        style.configure("TEntry", padding=(6, 4))
        style.configure("TCombobox", padding=(6, 4))

    def _init_vars(self) -> None:
        self.vars: Dict[str, tk.Variable] = {
            "device_id": tk.StringVar(),
            "device_token": tk.StringVar(),
            "mqtt_host": tk.StringVar(),
            "mqtt_port": tk.StringVar(),
            "controller_url": tk.StringVar(),
            "mqtt_username": tk.StringVar(),
            "mqtt_password": tk.StringVar(),
            "local_data_dir": tk.StringVar(),
            "heartbeat_interval_seconds": tk.StringVar(),
            "upload_chunk_size": tk.StringVar(),
            "upload_retry_base_seconds": tk.StringVar(),
            "upload_retry_max_seconds": tk.StringVar(),
            "ntp_server": tk.StringVar(),
            "preferred_interface": tk.StringVar(),
            "delete_local_after_upload": tk.BooleanVar(value=False),
            "log_level": tk.StringVar(value="INFO"),
            "log_file": tk.StringVar(),
        }
        for var in self.vars.values():
            var.trace_add("write", self._on_var_changed)

        self._status_text = tk.StringVar(value="متوقف — في انتظار التشغيل")
        self._conn_text = tk.StringVar(value="MQTT: غير متصل")
        self._dirty_text = tk.StringVar(value="")

        # Telemetry display variables
        self._tel_identity = tk.StringVar(value="—")
        self._tel_network = tk.StringVar(value="IP: —  •  Wi-Fi: —")
        self._tel_recording = tk.StringVar(value="خامل (Idle)")
        self._tel_rssi = tk.StringVar(value="القياسات: 0  •  آخر RSSI: —")
        self._tel_uploads = tk.StringVar(value="قيد الانتظار: 0  •  مكتمل: 0")
        self._tel_upload_detail = tk.StringVar(value="لا توجد عمليات رفع نشطة")
        self._tel_resources = tk.StringVar(value="الساعة: local")
        self._tel_sys = tk.StringVar(value="CPU: —  •  RAM: —  •  القرص: —")

        self._log_filter_var = tk.StringVar(value=LOG_FILTERS[0])

    def _on_var_changed(self, *_args: Any) -> None:
        if self._loading_form or self._is_running():
            return
        if not self._dirty:
            self._dirty = True
            self._dirty_text.set("• تعديلات غير محفوظة")

    def _clear_dirty(self) -> None:
        self._dirty = False
        self._dirty_text.set("")

    def _build_ui(self) -> None:
        # Dark Top Header Bar (matches Central Controller navigation bar)
        header_bar = tk.Frame(self.root, bg=PALETTE["bg_header"], padx=16, pady=12)
        header_bar.pack(fill=tk.X)

        title_col = tk.Frame(header_bar, bg=PALETTE["bg_header"])
        title_col.pack(side=tk.RIGHT, fill=tk.X, expand=True)

        title_row = tk.Frame(title_col, bg=PALETTE["bg_header"])
        title_row.pack(anchor="e")
        tk.Label(
            title_row,
            text="Vision Through WiFi — عميل جهاز الاستقبال",
            bg=PALETTE["bg_header"],
            fg=PALETTE["text_on_dark"],
            font=("Segoe UI", 13, "bold"),
        ).pack(side=tk.RIGHT)
        tk.Label(
            title_row,
            text=f"v{__version__}",
            bg="#1e293b",
            fg="#93c5fd",
            font=("Consolas", 8, "bold"),
            padx=6,
            pady=2,
        ).pack(side=tk.RIGHT, padx=(0, 8))

        tk.Label(
            title_col,
            text=f"ملف الإعدادات: {self.config_path}",
            bg=PALETTE["bg_header"],
            fg=PALETTE["text_on_dark_muted"],
            font=("Segoe UI", 8),
        ).pack(anchor="e", pady=(3, 0))

        status_col = tk.Frame(header_bar, bg=PALETTE["bg_header"])
        status_col.pack(side=tk.LEFT, padx=(0, 12))

        self._status_badge = tk.Label(
            status_col,
            textvariable=self._status_text,
            bg=PALETTE["neutral_bg"],
            fg=PALETTE["neutral_fg"],
            padx=12,
            pady=4,
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
        )
        self._status_badge.pack(anchor="w")

        tk.Label(
            status_col,
            textvariable=self._conn_text,
            bg=PALETTE["bg_header"],
            fg=PALETTE["text_on_dark_muted"],
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(4, 0))

        # Main workspace container
        outer = tk.Frame(self.root, bg=PALETTE["bg_app"], padx=14, pady=10)
        outer.pack(fill=tk.BOTH, expand=True)

        # Inline feedback banner (hidden until needed)
        self._banner_frame = tk.Frame(
            outer,
            bg=PALETTE["accent_soft"],
            highlightbackground=PALETTE["border_strong"],
            highlightthickness=1,
            padx=10,
            pady=6,
        )
        self._banner_label = tk.Label(
            self._banner_frame,
            text="",
            bg=PALETTE["accent_soft"],
            fg=PALETTE["accent_fg"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
            justify=tk.RIGHT,
            wraplength=760,
        )
        self._banner_label.pack(side=tk.RIGHT, fill=tk.X, expand=True)
        self._banner_close = tk.Button(
            self._banner_frame,
            text="✕",
            command=self._hide_banner,
            bg=PALETTE["accent_soft"],
            fg=PALETTE["accent_fg"],
            bd=0,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            padx=4,
        )
        self._banner_close.pack(side=tk.LEFT)

        # Live Device & Operations Monitor Card
        self._build_telemetry_card(outer)

        # Notebook tabs for Configuration
        self._notebook = ttk.Notebook(outer, style="Modern.TNotebook")
        self._notebook.pack(fill=tk.X, pady=(0, 8))

        basic_tab = tk.Frame(
            self._notebook,
            bg=PALETTE["bg_surface"],
            padx=12,
            pady=10,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
        )
        adv_tab = tk.Frame(
            self._notebook,
            bg=PALETTE["bg_surface"],
            padx=12,
            pady=10,
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
        )
        self._notebook.add(basic_tab, text="  الإعدادات الأساسية والاتصال  ")
        self._notebook.add(adv_tab, text="  الإعدادات المتقدمة والتخزين  ")

        self._build_basic_tab(basic_tab)
        self._build_advanced_tab(adv_tab)

        # Primary Action Bar
        self._build_action_bar(outer)

        # Live Logs Card
        self._build_logs_card(outer)

    def _build_telemetry_card(self, parent: tk.Frame) -> None:
        card = tk.Frame(
            parent,
            bg=PALETTE["bg_surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=8,
            pady=6,
        )
        card.pack(fill=tk.X, pady=(0, 6))
        for col in range(4):
            card.columnconfigure(col, weight=1, uniform="tel")

        # Tile 4 (Rightmost in RTL feel): Device Identity & Network
        self._make_telemetry_tile(
            card,
            col=3,
            title="هوية الجهاز والشبكة",
            primary_var=self._tel_identity,
            secondary_var=self._tel_network,
        )
        # Tile 3: Recording Status
        self._make_telemetry_tile(
            card,
            col=2,
            title="حالة التسجيل (RSSI)",
            primary_var=self._tel_recording,
            secondary_var=self._tel_rssi,
        )
        # Tile 2: Upload Queue + Retry button
        upl_tile = self._make_telemetry_tile(
            card,
            col=1,
            title="طابور الرفع للخادم",
            primary_var=self._tel_uploads,
            secondary_var=self._tel_upload_detail,
        )
        self._retry_upload_btn = ttk.Button(
            upl_tile,
            text="إعادة الرفع الآن",
            style="Small.TButton",
            command=self._on_retry_uploads,
            state=tk.DISABLED,
        )
        self._retry_upload_btn.pack(anchor="e", pady=(3, 0))

        # Tile 1 (Leftmost): Clock Sync & System Resources
        self._make_telemetry_tile(
            card,
            col=0,
            title="المزامنة وموارد الجهاز",
            primary_var=self._tel_resources,
            secondary_var=self._tel_sys,
        )

    def _make_telemetry_tile(
        self,
        parent: tk.Frame,
        col: int,
        title: str,
        primary_var: tk.StringVar,
        secondary_var: tk.StringVar,
    ) -> tk.Frame:
        tile = tk.Frame(
            parent,
            bg=PALETTE["bg_subtle"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=8,
            pady=5,
        )
        tile.grid(row=0, column=col, sticky="nsew", padx=3)
        tk.Label(
            tile,
            text=title,
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_muted"],
            font=("Segoe UI", 8, "bold"),
            anchor="e",
        ).pack(fill=tk.X)
        tk.Label(
            tile,
            textvariable=primary_var,
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_primary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).pack(fill=tk.X, pady=(1, 0))
        tk.Label(
            tile,
            textvariable=secondary_var,
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 8),
            anchor="e",
        ).pack(fill=tk.X, pady=(1, 0))
        return tile

    def _build_basic_tab(self, parent: tk.Frame) -> None:
        toolbar = tk.Frame(parent, bg=PALETTE["bg_surface"])
        toolbar.pack(fill=tk.X, pady=(0, 8))

        self._paste_btn = ttk.Button(
            toolbar,
            text="لصق إعدادات JSON من لوحة التحكم",
            style="Secondary.TButton",
            command=self._on_paste_json,
        )
        self._paste_btn.pack(side=tk.RIGHT, padx=(6, 0))

        self._test_conn_btn = ttk.Button(
            toolbar,
            text="اختبار الاتصال بالخادم",
            style="Secondary.TButton",
            command=self._on_test_connection,
        )
        self._test_conn_btn.pack(side=tk.RIGHT, padx=(6, 0))

        self._sync_url_btn = ttk.Button(
            toolbar,
            text="مزامنة رابط الخادم من IP",
            style="Secondary.TButton",
            command=self._sync_controller_url_from_host,
        )
        self._sync_url_btn.pack(side=tk.RIGHT, padx=(6, 0))

        self._reset_btn = ttk.Button(
            toolbar,
            text="استعادة القيم الافتراضية",
            style="Small.TButton",
            command=self._reset_defaults,
        )
        self._reset_btn.pack(side=tk.LEFT)
        self._editable_widgets.extend([self._paste_btn, self._sync_url_btn, self._reset_btn])

        grid = tk.Frame(parent, bg=PALETTE["bg_surface"])
        grid.pack(fill=tk.X)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, minsize=210)

        self._add_rtl_entry_row(
            grid,
            row=0,
            tab_index=0,
            label="معرف الجهاز (device_id):",
            var_key="device_id",
            hint="مثال: rx-01 (أحرف إنجليزية وأرقام و . _ -)",
            mono=True,
        )

        # Device token with show/hide toggle
        tk.Label(
            grid,
            text="رمز الجهاز (device_token):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=1, column=1, sticky="e", pady=4, padx=(10, 0))
        token_frame = tk.Frame(grid, bg=PALETTE["bg_surface"])
        token_frame.grid(row=1, column=0, sticky="ew", pady=4)
        self._token_entry = ttk.Entry(
            token_frame, textvariable=self.vars["device_token"], show="•", font=("Consolas", 9)
        )
        self._token_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._toggle_token_btn = ttk.Button(
            token_frame,
            text="إظهار",
            width=7,
            style="Small.TButton",
            command=self._toggle_token_visibility,
        )
        self._toggle_token_btn.pack(side=tk.LEFT, padx=(6, 0))
        self._editable_widgets.append(self._token_entry)
        self._field_widgets["device_token"] = self._token_entry
        self._field_tabs["device_token"] = 0

        self._add_rtl_entry_row(
            grid,
            row=2,
            tab_index=0,
            label="عنوان الجهاز الرئيسي (mqtt_host):",
            var_key="mqtt_host",
            hint="IP الخادم المركزي فقط مثل 192.168.1.100",
            mono=True,
        )
        self._add_rtl_entry_row(
            grid,
            row=3,
            tab_index=0,
            label="منفذ MQTT (mqtt_port):",
            var_key="mqtt_port",
            hint="الافتراضي: 1883",
            mono=True,
        )
        self._add_rtl_entry_row(
            grid,
            row=4,
            tab_index=0,
            label="رابط الخادم المركزي (controller_url):",
            var_key="controller_url",
            hint="مثال: http://192.168.1.100:8000",
            mono=True,
        )

    def _build_advanced_tab(self, parent: tk.Frame) -> None:
        grid = tk.Frame(parent, bg=PALETTE["bg_surface"])
        grid.pack(fill=tk.X)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, minsize=175)
        grid.columnconfigure(2, weight=1)
        grid.columnconfigure(3, minsize=175)

        # Row 0: MQTT optional credentials
        self._add_adv_pair_row(
            grid,
            row=0,
            right_label="اسم مستخدم MQTT (اختياري):",
            right_key="mqtt_username",
            left_label="كلمة مرور MQTT (اختياري):",
            left_key="mqtt_password",
            left_secret=True,
        )

        # Row 1: Local data dir with browse
        tk.Label(
            grid,
            text="مجلد حفظ البيانات (local_data_dir):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=1, column=3, sticky="e", pady=4, padx=(8, 0))
        dir_frame = tk.Frame(grid, bg=PALETTE["bg_surface"])
        dir_frame.grid(row=1, column=0, columnspan=3, sticky="ew", pady=4)
        dir_entry = ttk.Entry(dir_frame, textvariable=self.vars["local_data_dir"], font=("Consolas", 9))
        dir_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        browse_btn = ttk.Button(
            dir_frame, text="استعراض...", style="Small.TButton", command=self._browse_data_dir
        )
        browse_btn.pack(side=tk.LEFT, padx=(6, 0))
        self._editable_widgets.extend([dir_entry, browse_btn])
        self._field_widgets["local_data_dir"] = dir_entry
        self._field_tabs["local_data_dir"] = 1

        # Row 2: Wi-Fi interface selector
        tk.Label(
            grid,
            text="بطاقة Wi-Fi المفضلة:",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=2, column=3, sticky="e", pady=4, padx=(8, 0))
        iface_frame = tk.Frame(grid, bg=PALETTE["bg_surface"])
        iface_frame.grid(row=2, column=0, columnspan=3, sticky="ew", pady=4)
        self._iface_combo = ttk.Combobox(
            iface_frame, textvariable=self.vars["preferred_interface"], state="normal"
        )
        self._iface_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._refresh_iface_btn = ttk.Button(
            iface_frame,
            text="تحديث البطاقات",
            style="Small.TButton",
            command=lambda: self._refresh_wifi_interfaces(silent=False),
        )
        self._refresh_iface_btn.pack(side=tk.LEFT, padx=(6, 0))
        self._editable_widgets.extend([self._iface_combo, self._refresh_iface_btn])
        self._field_widgets["preferred_interface"] = self._iface_combo
        self._field_tabs["preferred_interface"] = 1

        # Row 3 & 4: Heartbeat + Upload settings
        self._add_adv_pair_row(
            grid,
            row=3,
            right_label="فترة نبضات الاتصال (ثانية):",
            right_key="heartbeat_interval_seconds",
            left_label="حجم جزء الرفع (بايت):",
            left_key="upload_chunk_size",
        )
        self._add_adv_pair_row(
            grid,
            row=4,
            right_label="أقل انتظار لإعادة الرفع (ث):",
            right_key="upload_retry_base_seconds",
            left_label="أقصى انتظار لإعادة الرفع (ث):",
            left_key="upload_retry_max_seconds",
        )

        # Row 5: NTP server & Log level
        tk.Label(
            grid,
            text="خادم الوقت (ntp_server):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=5, column=3, sticky="e", pady=4, padx=(8, 0))
        ntp_entry = ttk.Entry(grid, textvariable=self.vars["ntp_server"], font=("Consolas", 9))
        ntp_entry.grid(row=5, column=2, sticky="ew", pady=4)
        self._editable_widgets.append(ntp_entry)
        self._field_widgets["ntp_server"] = ntp_entry
        self._field_tabs["ntp_server"] = 1

        tk.Label(
            grid,
            text="مستوى السجل (log_level):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=5, column=1, sticky="e", pady=4, padx=(12, 8))
        level_combo = ttk.Combobox(
            grid, textvariable=self.vars["log_level"], values=LOG_LEVELS, state="readonly"
        )
        level_combo.grid(row=5, column=0, sticky="ew", pady=4)
        self._editable_widgets.append(level_combo)
        self._field_widgets["log_level"] = level_combo
        self._field_tabs["log_level"] = 1

        # Row 6: Log file path
        tk.Label(
            grid,
            text="مسار ملف السجل (log_file):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=6, column=3, sticky="e", pady=4, padx=(8, 0))
        log_entry = ttk.Entry(grid, textvariable=self.vars["log_file"], font=("Consolas", 9))
        log_entry.grid(row=6, column=0, columnspan=3, sticky="ew", pady=4)
        self._editable_widgets.append(log_entry)
        self._field_widgets["log_file"] = log_entry
        self._field_tabs["log_file"] = 1

        # Row 7: Auto-delete local after verified upload
        del_chk = ttk.Checkbutton(
            grid,
            text="حذف الملفات المحلية تلقائياً بعد تأكيد الرفع بسلامة SHA-256 (delete_local_after_upload)",
            variable=self.vars["delete_local_after_upload"],
            style="Card.TCheckbutton",
        )
        del_chk.grid(row=7, column=0, columnspan=4, sticky="e", pady=(6, 0))
        self._editable_widgets.append(del_chk)

    def _add_rtl_entry_row(
        self,
        parent: tk.Frame,
        row: int,
        tab_index: int,
        label: str,
        var_key: str,
        hint: Optional[str] = None,
        mono: bool = False,
    ) -> ttk.Entry:
        tk.Label(
            parent,
            text=label,
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=row, column=1, sticky="e", pady=4, padx=(10, 0))

        container = tk.Frame(parent, bg=PALETTE["bg_surface"])
        container.grid(row=row, column=0, sticky="ew", pady=4)
        entry = ttk.Entry(
            container,
            textvariable=self.vars[var_key],
            font=("Consolas", 9) if mono else ("Segoe UI", 9),
        )
        entry.pack(fill=tk.X, expand=True)
        if hint:
            tk.Label(
                container,
                text=hint,
                bg=PALETTE["bg_surface"],
                fg=PALETTE["text_muted"],
                font=("Segoe UI", 8),
                anchor="e",
            ).pack(anchor="e")
        self._editable_widgets.append(entry)
        self._field_widgets[var_key] = entry
        self._field_tabs[var_key] = tab_index
        return entry

    def _add_adv_pair_row(
        self,
        parent: tk.Frame,
        row: int,
        right_label: str,
        right_key: str,
        left_label: str,
        left_key: str,
        left_secret: bool = False,
    ) -> None:
        tk.Label(
            parent,
            text=right_label,
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=row, column=3, sticky="e", pady=4, padx=(8, 0))
        r_entry = ttk.Entry(parent, textvariable=self.vars[right_key], font=("Consolas", 9))
        r_entry.grid(row=row, column=2, sticky="ew", pady=4)

        tk.Label(
            parent,
            text=left_label,
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_secondary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).grid(row=row, column=1, sticky="e", pady=4, padx=(12, 8))

        if left_secret:
            sec_frame = tk.Frame(parent, bg=PALETTE["bg_surface"])
            sec_frame.grid(row=row, column=0, sticky="ew", pady=4)
            self._mqtt_pass_entry = ttk.Entry(
                sec_frame, textvariable=self.vars[left_key], show="•", font=("Consolas", 9)
            )
            self._mqtt_pass_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self._toggle_mqtt_pass_btn = ttk.Button(
                sec_frame,
                text="إظهار",
                width=6,
                style="Small.TButton",
                command=self._toggle_mqtt_pass_visibility,
            )
            self._toggle_mqtt_pass_btn.pack(side=tk.LEFT, padx=(4, 0))
            l_entry: tk.Widget = self._mqtt_pass_entry
        else:
            l_entry = ttk.Entry(parent, textvariable=self.vars[left_key], font=("Consolas", 9))
            l_entry.grid(row=row, column=0, sticky="ew", pady=4)

        self._editable_widgets.extend([r_entry, l_entry])
        self._field_widgets[right_key] = r_entry
        self._field_widgets[left_key] = l_entry
        self._field_tabs[right_key] = 1
        self._field_tabs[left_key] = 1

    def _build_action_bar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(
            parent,
            bg=PALETTE["bg_surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        bar.pack(fill=tk.X, pady=(0, 8))

        self._start_btn = ttk.Button(
            bar,
            text="حفظ وتشغيل العميل",
            style="Primary.TButton",
            command=self._on_save_and_start,
        )
        self._start_btn.pack(side=tk.RIGHT, padx=(0, 6))

        self._stop_btn = ttk.Button(
            bar,
            text="إيقاف العميل",
            style="Danger.TButton",
            command=self._on_stop,
            state=tk.DISABLED,
        )
        self._stop_btn.pack(side=tk.RIGHT, padx=(0, 6))

        self._save_btn = ttk.Button(
            bar,
            text="حفظ الإعدادات فقط",
            style="Secondary.TButton",
            command=self._on_save_only,
        )
        self._save_btn.pack(side=tk.RIGHT, padx=(0, 6))

        tk.Label(
            bar,
            textvariable=self._dirty_text,
            bg=PALETTE["bg_surface"],
            fg=PALETTE["warning_fg"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.RIGHT, padx=(0, 10))

        ttk.Button(
            bar,
            text="فتح مجلد البيانات",
            style="Secondary.TButton",
            command=self._open_data_dir,
        ).pack(side=tk.LEFT)

    def _build_logs_card(self, parent: tk.Frame) -> None:
        log_card = tk.Frame(
            parent,
            bg=PALETTE["bg_surface"],
            highlightbackground=PALETTE["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        log_card.pack(fill=tk.BOTH, expand=True)

        toolbar = tk.Frame(log_card, bg=PALETTE["bg_surface"])
        toolbar.pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            toolbar,
            text="السجل المباشر (Live Logs)",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_primary"],
            font=("Segoe UI", 10, "bold"),
        ).pack(side=tk.RIGHT)

        tk.Label(
            toolbar,
            text="تظهر هنا حالة الاتصال، المسح، التسجيل، وعمليات الرفع",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_muted"],
            font=("Segoe UI", 8),
        ).pack(side=tk.RIGHT, padx=(0, 10))

        ttk.Button(
            toolbar, text="مسح", style="Small.TButton", command=self._clear_logs
        ).pack(side=tk.LEFT)

        ttk.Button(
            toolbar, text="نسخ السجل", style="Small.TButton", command=self._copy_logs
        ).pack(side=tk.LEFT, padx=(0, 4))

        ttk.Button(
            toolbar, text="ملف السجل", style="Small.TButton", command=self._open_log_file
        ).pack(side=tk.LEFT, padx=(0, 4))

        self._scroll_btn = ttk.Button(
            toolbar,
            text="إيقاف التمرير",
            style="Small.TButton",
            command=self._toggle_autoscroll,
        )
        self._scroll_btn.pack(side=tk.LEFT, padx=(0, 6))

        filter_combo = ttk.Combobox(
            toolbar,
            textvariable=self._log_filter_var,
            values=LOG_FILTERS,
            state="readonly",
            width=22,
        )
        filter_combo.pack(side=tk.LEFT, padx=(0, 6))
        filter_combo.bind("<<ComboboxSelected>>", lambda _e: self._rerender_logs())

        self._log_box = scrolledtext.ScrolledText(
            log_card,
            height=6,
            state=tk.DISABLED,
            font=("Consolas", 9),
            bg=PALETTE["term_bg"],
            fg=PALETTE["term_fg"],
            insertbackground=PALETTE["term_fg"],
            relief=tk.FLAT,
            borderwidth=0,
            padx=8,
            pady=6,
            wrap=tk.WORD,
        )
        self._log_box.pack(fill=tk.BOTH, expand=True)
        self._log_box.tag_configure("ERROR", foreground="#fca5a5")
        self._log_box.tag_configure("WARNING", foreground="#fcd34d")
        self._log_box.tag_configure("GUI", foreground="#93c5fd")
        self._log_box.tag_configure("SUCCESS", foreground="#86efac")
        self._log_box.tag_configure("INFO", foreground=PALETTE["term_fg"])

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-s>", lambda _e: self._on_save_only() if not self._is_running() else None)
        self.root.bind("<F5>", lambda _e: self._on_test_connection())

    # ------------------------------------------------------------------
    # Inline Banner Helpers
    # ------------------------------------------------------------------

    def _show_banner(self, message: str, level: str = "info") -> None:
        colors = {
            "info": (PALETTE["accent_soft"], PALETTE["accent_fg"]),
            "success": (PALETTE["success_bg"], PALETTE["success_fg"]),
            "warning": (PALETTE["warning_bg"], PALETTE["warning_fg"]),
            "error": (PALETTE["danger_bg"], PALETTE["danger_fg"]),
        }
        bg, fg = colors.get(level, colors["info"])
        self._banner_frame.configure(bg=bg, highlightbackground=fg)
        self._banner_label.configure(text=message, bg=bg, fg=fg)
        self._banner_close.configure(bg=bg, fg=fg)
        if not self._banner_frame.winfo_ismapped():
            self._banner_frame.pack(fill=tk.X, pady=(0, 8), before=self._banner_anchor())

    def _banner_anchor(self) -> tk.Widget:
        # Pack directly above the telemetry card (first child after banner in outer)
        children = self._banner_frame.master.winfo_children()
        for child in children:
            if child is not self._banner_frame:
                return child
        return self._notebook

    def _hide_banner(self) -> None:
        if self._banner_frame.winfo_ismapped():
            self._banner_frame.pack_forget()

    # ------------------------------------------------------------------
    # Config Form Population & Collection
    # ------------------------------------------------------------------

    def _populate_from_dict(self, data: Dict[str, Any]) -> None:
        self._loading_form = True
        try:
            for key, var in self.vars.items():
                val = data.get(key)
                if key == "delete_local_after_upload":
                    var.set(bool(val))
                elif key == "preferred_interface":
                    var.set(str(val) if val else AUTO_INTERFACE_LABEL)
                elif val is None:
                    var.set("")
                else:
                    var.set(str(val))
        finally:
            self._loading_form = False
        self._update_idle_telemetry()

    def _collect_raw_dict(self) -> Dict[str, Any]:
        raw: Dict[str, Any] = {}
        for key, var in self.vars.items():
            val = var.get()
            if key == "delete_local_after_upload":
                raw[key] = bool(val)
            elif key == "preferred_interface":
                text = str(val).strip()
                raw[key] = None if (not text or text == AUTO_INTERFACE_LABEL) else text
            else:
                raw[key] = str(val).strip()
        return raw

    def _load_initial_values(self) -> None:
        try:
            data = load_raw_config_dict(self.config_path)
        except Exception as exc:
            self._show_banner(
                f"تعذر قراءة ملف الإعدادات ({self.config_path}): {exc} — تم تحميل القيم الافتراضية.",
                level="warning",
            )
            data = load_raw_config_dict(Path("__nonexistent__"))
        self._populate_from_dict(data)
        self._clear_dirty()

    def _reset_defaults(self) -> None:
        if self._is_running():
            self._show_banner("أوقف العميل أولاً قبل استعادة القيم الافتراضية.", level="warning")
            return
        if not messagebox.askyesno(
            "استعادة القيم الافتراضية",
            "هل تريد إعادة جميع الحقول إلى القيم الافتراضية؟",
            parent=self.root,
        ):
            return
        self._populate_from_dict(load_raw_config_dict(Path("__nonexistent__")))
        self._dirty = True
        self._dirty_text.set("• تعديلات غير محفوظة")
        self._show_banner("تمت استعادة القيم الافتراضية — اضغط حفظ لتطبيقها.", level="info")

    def _toggle_token_visibility(self) -> None:
        self._token_visible = not self._token_visible
        self._token_entry.configure(show="" if self._token_visible else "•")
        self._toggle_token_btn.configure(text="إخفاء" if self._token_visible else "إظهار")

    def _toggle_mqtt_pass_visibility(self) -> None:
        self._mqtt_pass_visible = not self._mqtt_pass_visible
        self._mqtt_pass_entry.configure(show="" if self._mqtt_pass_visible else "•")
        self._toggle_mqtt_pass_btn.configure(text="إخفاء" if self._mqtt_pass_visible else "إظهار")

    def _sync_controller_url_from_host(self) -> None:
        host = str(self.vars["mqtt_host"].get()).strip()
        if not host:
            self._show_banner("أدخل عنوان الجهاز الرئيسي (mqtt_host) أولاً.", level="warning")
            self._focus_field("mqtt_host")
            return
        if "://" in host:
            host = host.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
            self.vars["mqtt_host"].set(host)
        self.vars["controller_url"].set(f"http://{host}:8000")
        self._show_banner(f"تمت مزامنة رابط الخادم المركزي إلى http://{host}:8000", level="info")

    def _browse_data_dir(self) -> None:
        selected = filedialog.askdirectory(title="اختر مجلد حفظ بيانات الاستقبال", parent=self.root)
        if selected:
            self.vars["local_data_dir"].set(selected)

    def _refresh_wifi_interfaces(self, silent: bool = False) -> None:
        if not silent:
            self._refresh_iface_btn.configure(state=tk.DISABLED)
            self._show_banner("جارٍ فحص بطاقات Wi-Fi المتاحة...", level="info")

        def _scan_ifaces() -> None:
            interfaces = list_available_wifi_interfaces()
            self._schedule_ui(lambda: self._apply_wifi_interfaces(interfaces, silent=silent))

        threading.Thread(target=_scan_ifaces, name="vtw-ifaces", daemon=True).start()

    def _apply_wifi_interfaces(self, interfaces: list[str], silent: bool) -> None:
        if self._closing:
            return
        values = [AUTO_INTERFACE_LABEL, *interfaces]
        self._iface_combo.configure(values=values)
        if not self._is_running():
            self._refresh_iface_btn.configure(state=tk.NORMAL)
        if not silent:
            if interfaces:
                self._show_banner(
                    "البطاقات المكتشفة: " + " | ".join(interfaces),
                    level="success",
                )
            else:
                self._show_banner(
                    "لم يتم العثور على بطاقات Wi-Fi فعّالة. تأكد من تشغيل Wi-Fi وتفعيل خدمات الموقع في ويندوز.",
                    level="warning",
                )

    def _focus_field_from_error(self, err_msg: str) -> None:
        for key in (
            "device_id",
            "device_token",
            "mqtt_host",
            "mqtt_port",
            "controller_url",
            "heartbeat_interval_seconds",
            "upload_chunk_size",
            "upload_retry_base_seconds",
            "upload_retry_max_seconds",
            "log_level",
        ):
            if key in err_msg:
                self._focus_field(key)
                return
        if "إعادة المحاولة" in err_msg:
            self._focus_field("upload_retry_base_seconds")

    def _focus_field(self, key: str) -> None:
        tab_idx = self._field_tabs.get(key)
        widget = self._field_widgets.get(key)
        if tab_idx is not None:
            self._notebook.select(tab_idx)
        if widget is not None:
            widget.focus_set()

    # ------------------------------------------------------------------
    # Paste JSON & Pre-flight Connection Test
    # ------------------------------------------------------------------

    def _on_paste_json(self) -> None:
        clipboard_text = ""
        try:
            clipboard_text = self.root.clipboard_get()
        except tk.TclError:
            pass

        if clipboard_text.strip().startswith("{"):
            if self._apply_json_text(clipboard_text, show_modal_error=False):
                self._notebook.select(0)
                self._show_banner(
                    "تم استيراد إعدادات JSON من الحافظة بنجاح — راجع الحقول ثم اضغط حفظ وتشغيل.",
                    level="success",
                )
                self._append_log("[GUI] تم استيراد إعدادات JSON من الحافظة.")
                return

        dialog = tk.Toplevel(self.root)
        dialog.title("لصق إعدادات JSON من لوحة التحكم")
        dialog.geometry("560x390")
        dialog.configure(bg=PALETTE["bg_surface"])
        dialog.transient(self.root)
        dialog.grab_set()

        frame = tk.Frame(dialog, bg=PALETTE["bg_surface"], padx=14, pady=12)
        frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            frame,
            text="ألصق نص JSON المنسوخ من لوحة التحكم (Device Management → Provision Receiver):",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["text_primary"],
            font=("Segoe UI", 9, "bold"),
            anchor="e",
        ).pack(fill=tk.X, pady=(0, 6))

        err_label = tk.Label(
            frame,
            text="",
            bg=PALETTE["bg_surface"],
            fg=PALETTE["danger_fg"],
            font=("Segoe UI", 8, "bold"),
            anchor="e",
        )

        txt = scrolledtext.ScrolledText(
            frame,
            height=13,
            font=("Consolas", 9),
            bg=PALETTE["term_bg"],
            fg=PALETTE["term_fg"],
            insertbackground=PALETTE["term_fg"],
            padx=8,
            pady=6,
        )
        txt.pack(fill=tk.BOTH, expand=True)
        if clipboard_text:
            txt.insert("1.0", clipboard_text)
        txt.focus_set()

        def _apply() -> None:
            content = txt.get("1.0", tk.END)
            try:
                parsed = json.loads(content)
                if not isinstance(parsed, dict):
                    raise ValueError("النص يجب أن يكون كائن JSON ({ ... }).")
            except Exception as exc:
                err_label.configure(text=f"تنسيق JSON غير صالح: {exc}")
                err_label.pack(fill=tk.X, pady=(6, 0))
                return
            self._apply_parsed_dict(parsed)
            dialog.destroy()
            self._notebook.select(0)
            self._show_banner("تم تطبيق إعدادات JSON بنجاح — اضغط حفظ وتشغيل.", level="success")
            self._append_log("[GUI] تم استيراد إعدادات JSON يدوياً.")

        btn_row = tk.Frame(frame, bg=PALETTE["bg_surface"])
        btn_row.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(btn_row, text="تطبيق على الحقول", style="Primary.TButton", command=_apply).pack(side=tk.RIGHT)
        ttk.Button(btn_row, text="إلغاء", style="Secondary.TButton", command=dialog.destroy).pack(side=tk.LEFT)

    def _apply_json_text(self, text: str, show_modal_error: bool = True) -> bool:
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("النص يجب أن يكون كائن JSON.")
        except Exception as exc:
            if show_modal_error:
                messagebox.showerror("خطأ في JSON", f"تنسيق JSON غير صالح:\n{exc}", parent=self.root)
            return False

        self._apply_parsed_dict(parsed)
        return True

    def _apply_parsed_dict(self, parsed: Dict[str, Any]) -> None:
        merged = self._collect_raw_dict()
        merged.update(parsed)
        self._populate_from_dict(merged)
        self._dirty = True
        self._dirty_text.set("• تعديلات غير محفوظة")

    def _on_test_connection(self) -> None:
        raw = self._collect_raw_dict()
        mqtt_host = str(raw.get("mqtt_host") or "").strip()
        controller_url = str(raw.get("controller_url") or "").strip().rstrip("/")
        try:
            mqtt_port = int(str(raw.get("mqtt_port") or "1883").strip())
        except ValueError:
            self._show_banner("منفذ MQTT غير صالح للاختبار.", level="error")
            self._focus_field("mqtt_port")
            return

        if not mqtt_host or "://" in mqtt_host:
            self._show_banner("أدخل عنوان mqtt_host صالحاً (IP أو اسم مضيف) قبل الفحص.", level="warning")
            self._focus_field("mqtt_host")
            return
        if not (controller_url.startswith("http://") or controller_url.startswith("https://")):
            self._show_banner("أدخل رابط controller_url يبدأ بـ http:// أو https:// قبل الفحص.", level="warning")
            self._focus_field("controller_url")
            return

        self._test_conn_btn.configure(state=tk.DISABLED)
        self._show_banner(f"جارٍ فحص الاتصال بـ {controller_url} و {mqtt_host}:{mqtt_port}...", level="info")

        def _probe() -> None:
            http_ok = False
            http_msg = ""
            mqtt_ok = False
            mqtt_msg = ""

            t0 = time.perf_counter()
            try:
                with httpx.Client(timeout=3.0, trust_env=False) as client:
                    resp = client.get(f"{controller_url}/api/time")
                    ms = int((time.perf_counter() - t0) * 1000)
                    if resp.status_code == 200:
                        http_ok = True
                        http_msg = f"خادم التحكم متصل ({ms}ms)"
                    else:
                        http_msg = f"خادم التحكم أعاد HTTP {resp.status_code}"
            except Exception as exc:
                http_msg = f"تعذر الوصول لخادم التحكم ({exc})"

            t1 = time.perf_counter()
            try:
                with socket.create_connection((mqtt_host, mqtt_port), timeout=2.5):
                    ms = int((time.perf_counter() - t1) * 1000)
                    mqtt_ok = True
                    mqtt_msg = f"منفذ MQTT مفتوح ({ms}ms)"
            except Exception as exc:
                mqtt_msg = f"منفذ MQTT غير متاح ({exc})"

            self._schedule_ui(lambda: self._on_test_result(http_ok, http_msg, mqtt_ok, mqtt_msg))

        threading.Thread(target=_probe, name="vtw-conn-test", daemon=True).start()

    def _on_test_result(self, http_ok: bool, http_msg: str, mqtt_ok: bool, mqtt_msg: str) -> None:
        if self._closing:
            return
        self._test_conn_btn.configure(state=tk.NORMAL)
        summary = f"{http_msg}  •  {mqtt_msg}"
        if http_ok and mqtt_ok:
            self._show_banner(f"نجح فحص الاتصال: {summary}", level="success")
            self._append_log(f"[GUI] فحص الاتصال ناجح: {summary}")
        elif http_ok or mqtt_ok:
            self._show_banner(f"اتصال جزئي: {summary}", level="warning")
            self._append_log(f"[WARNING] فحص الاتصال جزئي: {summary}")
        else:
            self._show_banner(f"فشل فحص الاتصال: {summary} — تحقق من IP وجدار الحماية.", level="error")
            self._append_log(f"[ERROR] فحص الاتصال فشل: {summary}")

    # ------------------------------------------------------------------
    # Save / Start / Stop Lifecycle
    # ------------------------------------------------------------------

    def _validate_and_save(self) -> Optional[AgentConfig]:
        raw = self._collect_raw_dict()
        try:
            config = validate_config_input(raw)
        except ValueError as exc:
            msg = str(exc)
            self._show_banner(msg, level="error")
            self._focus_field_from_error(msg)
            return None

        try:
            config.to_file(self.config_path)
            self._populate_from_dict(config.to_dict())
            self._clear_dirty()
            return config
        except Exception as exc:
            self._show_banner(f"تعذر حفظ ملف الإعدادات: {exc}", level="error")
            return None

    def _on_save_only(self) -> None:
        config = self._validate_and_save()
        if config is not None:
            self._append_log(f"[GUI] تم حفظ الإعدادات بنجاح في {self.config_path}")
            self._show_banner(f"تم حفظ الإعدادات بنجاح في {self.config_path.name}", level="success")

    def _schedule_ui(self, fn: Callable[[], None]) -> None:
        if self._closing:
            return
        self._ui_queue.put_nowait(fn)
        try:
            self.root.after(0, self._drain_ui_queue)
        except (tk.TclError, RuntimeError):
            pass

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as exc:
                logging.getLogger("vtw.agent.gui").debug("UI callback error: %s", exc)

    def _on_save_and_start(self) -> None:
        if self._is_running() or self._starting or self._stopping or self._closing:
            return
        config = self._validate_and_save()
        if config is None:
            return

        self._starting = True
        cancel_event = threading.Event()
        with self._agent_lock:
            self._start_cancel_event = cancel_event
        self._set_controls_state(running=True)
        self._set_badge("جارٍ التشغيل...", PALETTE["warning_bg"], PALETTE["warning_fg"])
        self._show_banner(f"جارٍ بدء تشغيل العميل '{config.device_id}' ومزامنة الساعة...", level="info")
        self._append_log(f"[GUI] بدء تشغيل العميل '{config.device_id}'...")

        def _worker() -> None:
            agent: Optional[ReceiverAgent] = None
            try:
                configure_agent_logging(config, gui_handler=self._gui_log_handler)
                agent = ReceiverAgent(config)
                with self._agent_lock:
                    if cancel_event.is_set() or self._closing:
                        self._schedule_ui(self._on_start_cancelled)
                        return
                    self._starting_agent = agent
                agent.start()
                with self._agent_lock:
                    self._starting_agent = None
                    if cancel_event.is_set() or self._closing or getattr(agent, "_stopped", False):
                        cancelled_agent = agent
                    else:
                        cancelled_agent = None
                        self._agent = agent
                        self._starting = False
                if cancelled_agent is not None:
                    try:
                        cancelled_agent.stop()
                    except Exception:
                        pass
                    self._schedule_ui(self._on_start_cancelled)
                    return
                self._schedule_ui(lambda: self._on_start_succeeded(config.device_id, cancel_event))
            except Exception as exc:
                with self._agent_lock:
                    self._starting_agent = None
                if agent is not None:
                    try:
                        agent.stop()
                    except Exception:
                        pass
                self._log_queue.put_nowait(f"[ERROR] فشل تشغيل العميل: {exc}")
                self._schedule_ui(lambda err=str(exc): self._on_start_failed(err, cancel_event))

        threading.Thread(target=_worker, name="vtw-gui-starter", daemon=True).start()

    def _on_start_succeeded(self, device_id: str, cancel_event: Optional[threading.Event] = None) -> None:
        self._starting = False
        if self._closing or (cancel_event and cancel_event.is_set()) or self._stopping:
            return
        with self._agent_lock:
            agent = self._agent
        snap = agent.get_ui_snapshot() if agent is not None else {}
        recov = snap.get("recovery") or {}
        if recov.get("recovered_recordings", 0) > 0 or recov.get("manifest_rebuilt"):
            rec_cnt = recov.get("recovered_recordings", 0)
            file_cnt = recov.get("recovered_files", 0)
            self._show_banner(
                f"العميل '{device_id}' يعمل — تمت استعادة {rec_cnt} تسجيل(ات) ({file_cnt} ملف) وإضافتها لطابور الرفع.",
                level="warning",
            )
            self._append_log(
                f"[GUI] استعادة عند التشغيل: {rec_cnt} تسجيل(ات)، {file_cnt} ملف، إعادة بناء الطابور={recov.get('manifest_rebuilt', False)}"
            )
        elif snap.get("clock_source") == "local":
            self._show_banner(
                f"العميل '{device_id}' يعمل لكن الساعة محلية (غير متزامنة) — تحقق من رابط الخادم أو NTP.",
                level="warning",
            )
        else:
            self._show_banner(f"العميل '{device_id}' يعمل الآن ويتصل بالخادم المركزي.", level="success")

    def _on_start_cancelled(self) -> None:
        self._starting = False
        if self._closing or self._stopping or self._is_running():
            return
        self._set_controls_state(running=False)
        self._set_badge("متوقف", PALETTE["neutral_bg"], PALETTE["neutral_fg"])
        self._conn_text.set("MQTT: غير متصل")
        self._update_idle_telemetry()

    def _on_start_failed(self, err: str, cancel_event: Optional[threading.Event] = None) -> None:
        self._starting = False
        if self._closing or (cancel_event and cancel_event.is_set()) or self._stopping:
            return
        self._set_controls_state(running=False)
        self._set_badge("خطأ في التشغيل", PALETTE["danger_bg"], PALETTE["danger_fg"])
        self._show_banner(f"فشل تشغيل العميل: {err}", level="error")
        messagebox.showerror("فشل التشغيل", f"تعذر تشغيل عميل الاستقبال:\n{err}", parent=self.root)

    def _on_stop(self, on_done: Optional[Callable[[], None]] = None) -> None:
        if on_done is not None:
            self._pending_stop_callbacks.append(on_done)
        with self._agent_lock:
            self._start_cancel_event.set()
        if self._stopping:
            return
        self._stopping = True
        self._stop_btn.configure(state=tk.DISABLED)
        self._set_badge("جارٍ الإيقاف...", PALETTE["warning_bg"], PALETTE["warning_fg"])

        def _stopper() -> None:
            with self._agent_lock:
                agent = self._agent
                self._agent = None
                starting_agent = self._starting_agent
            if agent is not None:
                try:
                    agent.stop()
                except Exception as exc:
                    self._log_queue.put_nowait(f"[WARNING] خطأ أثناء الإيقاف: {exc}")
            if starting_agent is not None and starting_agent is not agent:
                try:
                    starting_agent.stop()
                except Exception as exc:
                    self._log_queue.put_nowait(f"[WARNING] خطأ أثناء إلغاء التشغيل: {exc}")
            self._log_queue.put_nowait("[GUI] تم إيقاف العميل.")
            self._ui_queue.put_nowait(self._after_stopped)
            try:
                self.root.after(0, self._drain_ui_queue)
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=_stopper, name="vtw-gui-stopper", daemon=True).start()

    def _after_stopped(self) -> None:
        self._stopping = False
        self._starting = False
        callbacks = list(self._pending_stop_callbacks)
        self._pending_stop_callbacks.clear()
        if not self._closing:
            self._set_controls_state(running=False)
            self._set_badge("متوقف", PALETTE["neutral_bg"], PALETTE["neutral_fg"])
            self._conn_text.set("MQTT: غير متصل")
            self._retry_upload_btn.configure(state=tk.DISABLED)
            self._update_idle_telemetry()
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass

    def _is_running(self) -> bool:
        with self._agent_lock:
            return self._agent is not None

    def _set_controls_state(self, running: bool) -> None:
        widget_state = tk.DISABLED if running else tk.NORMAL
        for widget in self._editable_widgets:
            if isinstance(widget, ttk.Combobox) and widget is not self._iface_combo:
                widget.configure(state=tk.DISABLED if running else "readonly")
            else:
                widget.configure(state=widget_state)
        self._start_btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self._save_btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self._stop_btn.configure(state=tk.NORMAL if running else tk.DISABLED)

    def _set_badge(self, text: str, bg: str, fg: str) -> None:
        self._status_text.set(text)
        self._status_badge.configure(bg=bg, fg=fg)

    # ------------------------------------------------------------------
    # Live UI Polling & Telemetry Updates
    # ------------------------------------------------------------------

    def _update_idle_telemetry(self) -> None:
        dev_id = str(self.vars["device_id"].get()).strip() or "غير محدد"
        url = str(self.vars["controller_url"].get()).strip()
        ip_guess = DeviceInfo.get_ip_address(url)
        iface = str(self.vars["preferred_interface"].get()).strip() or AUTO_INTERFACE_LABEL
        short_iface = "تلقائي" if iface == AUTO_INTERFACE_LABEL else iface
        self._tel_identity.set(dev_id)
        self._tel_network.set(f"IP: {ip_guess}  •  البطاقة: {short_iface}")
        self._tel_recording.set("متوقف")
        self._tel_rssi.set("القياسات: 0  •  آخر RSSI: —")
        self._tel_uploads.set("قيد الانتظار: 0  •  مكتمل: 0")
        self._tel_upload_detail.set("العميل متوقف")
        self._tel_resources.set("الساعة: محلية (غير متزامنة)")
        self._tel_sys.set("CPU: —  •  RAM: —  •  القرص: —")

    def _poll_ui_updates(self) -> None:
        self._drain_ui_queue()
        if self._closing:
            return

        # Batch drain up to 250 queued log lines per tick for smooth UI responsiveness
        new_lines: list[str] = []
        for _ in range(250):
            try:
                new_lines.append(self._log_queue.get_nowait())
            except queue.Empty:
                break
        if new_lines:
            self._append_log_batch(new_lines)

        with self._agent_lock:
            agent = self._agent

        if agent is not None:
            snap = agent.get_ui_snapshot()

            # Detect remote disconnect triggered by Central Controller
            if snap["remote_disconnected"] and not self._stopping:
                reason = snap.get("remote_disconnect_reason") or "فصل بواسطة الخادم المركزي"
                self._append_log(f"[WARNING] تم فصل العميل عن بُعد: {reason}")
                self._show_banner(f"تم فصل الجهاز عن بُعد بواسطة الخادم المركزي ({reason}).", level="warning")
                self._on_stop()
                self.root.after(200, self._poll_ui_updates)
                return

            connected = snap["mqtt_connected"]
            mqtt_err = snap.get("mqtt_last_error")
            status = snap["status"]

            if connected:
                self._conn_text.set(f"MQTT: متصل ({agent.config.mqtt_host}:{agent.config.mqtt_port})")
            elif mqtt_err:
                self._conn_text.set(f"MQTT: {mqtt_err}")
            else:
                self._conn_text.set(f"MQTT: جارٍ الاتصال ({agent.config.mqtt_host}:{agent.config.mqtt_port})...")

            status_ar = STATUS_LABELS_AR.get(status, status)
            if not connected:
                if mqtt_err:
                    self._set_badge("خطأ اتصال MQTT", PALETTE["danger_bg"], PALETTE["danger_fg"])
                else:
                    self._set_badge("في انتظار اتصال MQTT...", PALETTE["warning_bg"], PALETTE["warning_fg"])
            elif status == "Error":
                self._set_badge(status_ar, PALETTE["danger_bg"], PALETTE["danger_fg"])
            elif status in ("Recording", "Scanning", "Uploading", "Configuring", "Stopping"):
                self._set_badge(status_ar, PALETTE["accent_soft"], PALETTE["accent_fg"])
            else:
                self._set_badge(f"متصل — {status_ar}", PALETTE["success_bg"], PALETTE["success_fg"])

            self._update_running_telemetry(snap)

        self.root.after(200, self._poll_ui_updates)

    def _update_running_telemetry(self, snap: Dict[str, Any]) -> None:
        adapter = snap.get("adapter_name") or "غير متاح"
        mac = snap.get("mac_address") or "—"
        self._tel_identity.set(f"{snap['device_id']}  ({mac})")
        self._tel_network.set(f"IP: {snap['ip_address']}  •  {adapter}")

        rec = snap["recording"]
        rec_status = rec.get("status", "Idle")
        rec_id = rec.get("recording_id")
        rec_err = rec.get("last_error")
        count = rec.get("measurement_count", 0)
        last_rssi = rec.get("last_rssi_dbm")
        rssi_str = f"{last_rssi:.1f} dBm" if last_rssi is not None else "—"

        if rec_status == "Error" and rec_err:
            err_short = str(rec_err)[:42]
            self._tel_recording.set(f"خطأ تسجيل: {err_short}")
            self._tel_rssi.set("تحقق من بطاقة Wi-Fi والصلاحيات ثم أعد المحاولة")
        else:
            if rec_id:
                self._tel_recording.set(f"{STATUS_LABELS_AR.get(rec_status, rec_status)} — {rec_id}")
            else:
                self._tel_recording.set(STATUS_LABELS_AR.get(rec_status, rec_status))
            self._tel_rssi.set(f"القياسات: {count}  •  آخر RSSI: {rssi_str}")

        upl = snap["upload"]
        recov = snap.get("recovery") or {}
        pending_cnt = upl.get("pending", 0) + upl.get("retry_wait", 0)
        failed_cnt = upl.get("failed", 0)
        completed_cnt = upl.get("completed", 0)
        self._tel_uploads.set(
            f"معلق: {pending_cnt}  •  فشل: {failed_cnt}  •  مكتمل: {completed_cnt}"
        )
        if upl.get("active") and upl.get("current_file"):
            self._tel_upload_detail.set(f"جارٍ رفع: {upl['current_file']}")
        elif failed_cnt > 0:
            err_short = str(upl.get("last_error") or "خطأ دائم")[:38]
            self._tel_upload_detail.set(f"توقف الرفع ({err_short}) — راجع الإعدادات ثم اضغط «إعادة الرفع الآن»")
        elif upl.get("retry_wait", 0) > 0:
            err_short = str(upl.get("last_error") or "انقطاع مؤقت")[:38]
            self._tel_upload_detail.set(f"انتظار إعادة المحاولة تلقائياً: {err_short}")
        elif recov.get("recovered_recordings", 0) > 0 or recov.get("manifest_rebuilt"):
            if pending_cnt > 0:
                self._tel_upload_detail.set(
                    f"تمت استعادة {recov.get('recovered_recordings', 0)} تسجيل(ات) — في انتظار الرفع"
                )
            else:
                self._tel_upload_detail.set(
                    f"تمت استعادة {recov.get('recovered_files', 0)} ملف ومزامنتها"
                )
        else:
            self._tel_upload_detail.set("طابور الرفع متزامن")

        can_retry = (upl.get("retry_wait", 0) + failed_cnt) > 0 and not upl.get("active")
        self._retry_upload_btn.configure(state=tk.NORMAL if can_retry else tk.DISABLED)

        offset_ms = snap.get("clock_offset_seconds", 0.0) * 1000.0
        clock_source = snap.get("clock_source", "local")
        if clock_source == "local":
            self._tel_resources.set("تحذير: الساعة محلية (غير متزامنة — تحقق من الخادم/NTP)")
        else:
            self._tel_resources.set(f"الساعة: {clock_source} ({offset_ms:+.1f}ms)")

        metrics = snap.get("metrics") or {}
        cpu = metrics.get("cpu_percent")
        ram = metrics.get("memory_percent")
        disk = metrics.get("disk_free_mb")
        cpu_s = f"{cpu:.0f}%" if cpu is not None else "—"
        ram_s = f"{ram:.0f}%" if ram is not None else "—"
        disk_s = f"{disk / 1024:.1f}GB" if isinstance(disk, (int, float)) else "—"
        self._tel_sys.set(f"CPU: {cpu_s}  •  RAM: {ram_s}  •  القرص: {disk_s}")

    def _on_retry_uploads(self) -> None:
        with self._agent_lock:
            agent = self._agent
        if agent is None:
            return
        count = agent.retry_uploads_now()
        self._append_log(f"[GUI] تم طلب إعادة محاولة الرفع فوراً ({count} ملف).")
        self._show_banner(f"تمت جدولة إعادة محاولة الرفع فوراً ({count} ملف).", level="info")

    # ------------------------------------------------------------------
    # Log Console Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_log_line(line: str) -> str:
        if "[ERROR]" in line or "[CRITICAL]" in line:
            return "ERROR"
        if "[WARNING]" in line:
            return "WARNING"
        if line.startswith("[GUI]"):
            return "GUI"
        if "successfully" in line or "نجح" in line or "تم حفظ" in line:
            return "SUCCESS"
        return "INFO"

    def _line_matches_filter(self, line: str) -> bool:
        flt = self._log_filter_var.get()
        tag = self._classify_log_line(line)
        if flt == LOG_FILTERS[2]:  # ERROR only
            return tag == "ERROR"
        if flt == LOG_FILTERS[1]:  # WARN+
            return tag in ("ERROR", "WARNING")
        return True

    def _append_log(self, text: str) -> None:
        self._append_log_batch([text])

    def _append_log_batch(self, lines: list[str]) -> None:
        self._log_buffer.extend(lines)
        visible = [(line, self._classify_log_line(line)) for line in lines if self._line_matches_filter(line)]
        if not visible:
            return

        self._log_box.configure(state=tk.NORMAL)
        for line, tag in visible:
            self._log_box.insert(tk.END, line + "\n", tag)
        total_lines = int(self._log_box.index("end-1c").split(".")[0])
        if total_lines > 1000:
            self._log_box.delete("1.0", f"{total_lines - 1000}.0")
        if self._auto_scroll:
            self._log_box.see(tk.END)
        self._log_box.configure(state=tk.DISABLED)

    def _rerender_logs(self) -> None:
        self._log_box.configure(state=tk.NORMAL)
        self._log_box.delete("1.0", tk.END)
        for line in self._log_buffer:
            if self._line_matches_filter(line):
                self._log_box.insert(tk.END, line + "\n", self._classify_log_line(line))
        if self._auto_scroll:
            self._log_box.see(tk.END)
        self._log_box.configure(state=tk.DISABLED)

    def _clear_logs(self) -> None:
        self._log_buffer.clear()
        self._log_box.configure(state=tk.NORMAL)
        self._log_box.delete("1.0", tk.END)
        self._log_box.configure(state=tk.DISABLED)

    def _toggle_autoscroll(self) -> None:
        self._auto_scroll = not self._auto_scroll
        self._scroll_btn.configure(text="إيقاف التمرير" if self._auto_scroll else "متابعة التمرير")
        if self._auto_scroll:
            self._log_box.see(tk.END)

    def _copy_logs(self) -> None:
        content = self._log_box.get("1.0", tk.END).strip()
        if not content:
            self._show_banner("السجل فارغ حالياً.", level="info")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self._show_banner("تم نسخ السجل المعروض إلى الحافظة.", level="success")

    def _open_log_file(self) -> None:
        raw_log = str(self.vars["log_file"].get()).strip() or "logs/receiver_agent.log"
        target = Path(raw_log)
        if not target.is_absolute():
            target = self.config_path.parent / target
        if not target.exists():
            self._show_banner(f"ملف السجل غير موجود بعد ({target}). سيُنشأ عند تشغيل العميل.", level="info")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("ملف السجل", str(target), parent=self.root)
        except Exception as exc:
            self._show_banner(f"تعذر فتح ملف السجل: {exc}", level="error")

    def _open_data_dir(self) -> None:
        raw_dir = str(self.vars["local_data_dir"].get()).strip() or "ReceiverData"
        target = Path(raw_dir)
        if not target.is_absolute():
            target = self.config_path.parent / target
        target.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("مجلد البيانات", str(target), parent=self.root)
        except Exception as exc:
            self._show_banner(f"تعذر فتح المجلد: {exc}", level="error")

    def _on_close(self) -> None:
        if self._is_running() or self._starting or self._stopping:
            if not messagebox.askyesno(
                "تأكيد الإغلاق",
                "العميل ما زال قيد التشغيل. هل تريد إيقافه وإغلاق النافذة؟",
                parent=self.root,
            ):
                return
            self._closing = True
            self._on_stop(on_done=self.root.destroy)
        elif self._dirty:
            if not messagebox.askyesno(
                "تعديلات غير محفوظة",
                "توجد تعديلات غير محفوظة في الإعدادات. هل تريد الإغلاق بدون حفظ؟",
                parent=self.root,
            ):
                return
            self._closing = True
            self.root.destroy()
        else:
            self._closing = True
            self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def launch_gui(config_path: Optional[Path] = None) -> None:
    """Launch the Receiver Agent desktop configuration and runtime GUI."""
    app = ReceiverAgentGUI(config_path=config_path)
    app.run()
