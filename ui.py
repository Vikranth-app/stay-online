"""Modern 2-column Tkinter dashboard for Stay Online with 12-hour Schedule, Corner Stop Box, Stop Prompt, and Dark/Light Themes."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import ttk
from typing import Literal
from urllib.parse import quote
import webbrowser

from stay_online import GITHUB_REPO, __version__
from stay_online.mover import Direction, EngineState, MouseMoverEngine, MoverConfig
from stay_online.updater import UpdateInfo, check_latest_release
from stay_online.win_input import (
    MouseBackend,
    WindowsMouseBackend,
)

ThemeName = Literal["dark", "light"]

_THEMES: dict[ThemeName, dict[str, str]] = {
    "dark": {
        "bg": "#0b1120",
        "card_bg": "#151e32",
        "border": "#26334d",
        "text": "#f8fafc",
        "muted": "#94a3b8",
        "trough": "#0b1120",
        "badge_bg": "#1e293b",
        "btn_idle": "#26334d",
        "btn_idle_text": "#cbd5e1",
        "accent": "#3b82f6",
        "accent_hover": "#2563eb",
        "success": "#22c55e",
        "warning": "#f59e0b",
        "danger": "#ef4444",
        "danger_hover": "#dc2626",
    },
    "light": {
        "bg": "#f1f5f9",
        "card_bg": "#ffffff",
        "border": "#cbd5e1",
        "text": "#0f172a",
        "muted": "#475569",
        "trough": "#e2e8f0",
        "badge_bg": "#e2e8f0",
        "btn_idle": "#e2e8f0",
        "btn_idle_text": "#334155",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "success": "#16a34a",
        "warning": "#d97706",
        "danger": "#dc2626",
        "danger_hover": "#b91c1c",
    },
}


def format_countdown(seconds: float | None) -> str:
    """Format remaining seconds as MM:SS or HH:MM:SS."""
    if seconds is None:
        return "--:--"
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class StayOnlineApp:
    """Main desktop application window."""

    def __init__(
        self,
        root: tk.Tk,
        backend: MouseBackend | None = None,
        enable_system_integrations: bool = True,
    ) -> None:
        self.root = root
        self.root.title("Stay Online")
        self.root.resizable(True, True)
        self.root.minsize(720, 490)

        self._backend = backend or WindowsMouseBackend()
        self._engine = MouseMoverEngine(
            backend=self._backend,
            config=MoverConfig(),
            on_status=self._on_engine_status,
        )

        # Theme & state variables
        self._theme_name: ThemeName = "dark"
        self._icon_img: tk.PhotoImage | None = None
        self._header_logo_img: tk.PhotoImage | None = None
        self._load_logo()
        self._direction_var = tk.StringVar(value="diagonal")
        self._distance_var = tk.IntVar(value=40)
        self._minutes_var = tk.IntVar(value=0)
        self._auto_stop_var = tk.IntVar(value=0)

        # 12-hour schedule variables
        self._schedule_enabled_var = tk.BooleanVar(value=False)
        self._start_hour_var = tk.IntVar(value=9)
        self._start_min_var = tk.StringVar(value="00")
        self._start_ampm = "AM"
        self._end_hour_var = tk.IntVar(value=5)
        self._end_min_var = tk.StringVar(value="30")
        self._end_ampm = "PM"

        self._show_corner_box_var = tk.BooleanVar(value=True)
        self._prevent_sleep_var = tk.BooleanVar(value=True)
        self._natural_drift_var = tk.BooleanVar(value=False)

        self._last_state: EngineState = "stopped"
        self._is_closing = False
        self._prefs_path = Path.home() / ".stay_online_prefs.json"
        self._first_run = self._is_first_run()
        self._stop_prompt_armed = True
        self._stop_prompt_win: tk.Toplevel | None = None
        self._stop_prompt_after_id: str | None = None
        self._stop_prompt_remaining: int = 120
        self._stop_prompt_countdown_lbl: tk.Label | None = None
        self._tour_win: tk.Toplevel | None = None
        self._tour_step_idx: int = 0
        self._tour_highlighted: tk.Widget | None = None

        # Corner Stop Box
        self._corner_win: tk.Toplevel | None = None
        self._corner_dot_canvas: tk.Canvas | None = None
        self._corner_dot_id: int | None = None
        self._corner_lbl: tk.Label | None = None
        self._corner_stop_btn: tk.Button | None = None

        # Tracking widgets for live theme switching
        self._bordered_cards: list[tk.Frame] = []
        self._inner_frames: list[tk.Frame] = []
        self._bg_frames: list[tk.Frame] = []
        self._primary_labels: list[tuple[tk.Label, str]] = []
        self._muted_labels: list[tuple[tk.Label, str]] = []
        self._scales: list[tk.Scale] = []
        self._checkbuttons: list[tk.Checkbutton] = []

        self._build_ui()
        self._apply_theme()
        self._update_interval_label()

        if enable_system_integrations and self._first_run:
            self.root.after(350, self._start_guided_tour)

        self.root.protocol("WM_DELETE_WINDOW", self._quit_app)

    def _load_logo(self) -> None:
        base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        assets_dir = base_dir / "assets"
        png_path = assets_dir / "logo.png"
        ico_path = assets_dir / "logo.ico"
        try:
            if png_path.exists():
                full_img = tk.PhotoImage(file=str(png_path))
                scale = max(1, full_img.width() // 64)
                self._icon_img = full_img.subsample(scale, scale) if scale > 1 else full_img
                self.root.iconphoto(True, self._icon_img)
                hdr_scale = max(1, full_img.width() // 32)
                self._header_logo_img = full_img.subsample(hdr_scale, hdr_scale) if hdr_scale > 1 else full_img
            if ico_path.exists():
                self.root.iconbitmap(default=str(ico_path))
        except tk.TclError:
            pass

    def _c(self, key: str) -> str:
        return _THEMES[self._theme_name][key]

    def _make_card(self, parent: tk.Widget, **pack_kw: object) -> tk.Frame:
        card = tk.Frame(parent, highlightthickness=1, padx=16, pady=12)
        if pack_kw:
            card.pack(**pack_kw)  # type: ignore[arg-type]
        self._bordered_cards.append(card)
        return card

    def _make_inner(self, parent: tk.Widget) -> tk.Frame:
        frame = tk.Frame(parent)
        self._inner_frames.append(frame)
        return frame

    def _make_bg(self, parent: tk.Widget) -> tk.Frame:
        frame = tk.Frame(parent)
        self._bg_frames.append(frame)
        return frame

    def _build_ui(self) -> None:
        self._outer = tk.Frame(self.root)
        self._outer.pack(fill="both", expand=True)
        self._bg_frames.append(self._outer)

        self._container = tk.Frame(self._outer, width=740, padx=22, pady=16)
        self._container.pack(anchor="center", expand=True)
        self._bg_frames.append(self._container)

        # --- Top Bar ---
        header = self._make_bg(self._container)
        header.pack(fill="x", pady=(0, 12))

        brand = self._make_bg(header)
        brand.pack(side="left")

        if self._header_logo_img is not None:
            self._logo_lbl = tk.Label(brand, image=self._header_logo_img, bd=0)
            self._logo_lbl.pack(side="left", padx=(0, 10))
            self._primary_labels.append((self._logo_lbl, "bg"))

        title_stack = self._make_bg(brand)
        title_stack.pack(side="left")

        title_lbl = tk.Label(title_stack, text="Stay Online", font=("Segoe UI", 18, "bold"))
        title_lbl.pack(anchor="w")
        self._primary_labels.append((title_lbl, "bg"))

        sub_lbl = tk.Label(title_stack, text="Click-Free Presence Keeper", font=("Segoe UI", 9))
        sub_lbl.pack(anchor="w")
        self._muted_labels.append((sub_lbl, "bg"))

        right_hdr = self._make_bg(header)
        right_hdr.pack(side="right")

        self._move_count_lbl = tk.Label(
            right_hdr,
            text="Moves: 0",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=5,
        )
        self._move_count_lbl.pack(side="left", padx=(0, 8))
        self._muted_labels.append((self._move_count_lbl, "badge_bg"))

        self._guide_btn: tk.Button | None = None
        if self._first_run:
            self._guide_btn = tk.Button(
                right_hdr,
                text="? Guide",
                font=("Segoe UI", 9, "bold"),
                bd=0,
                padx=11,
                pady=6,
                cursor="hand2",
                command=self._start_guided_tour,
            )
            self._guide_btn.pack(side="left", padx=(0, 6))

        self._feedback_btn = tk.Button(
            right_hdr,
            text="Feedback",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=11,
            pady=6,
            cursor="hand2",
            command=self._show_feedback_dialog,
        )
        self._feedback_btn.pack(side="left", padx=(0, 6))

        self._updates_btn = tk.Button(
            right_hdr,
            text="Updates",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=11,
            pady=6,
            cursor="hand2",
            command=self._show_updates_dialog,
        )
        self._updates_btn.pack(side="left", padx=(0, 6))

        self._theme_btn = tk.Button(
            right_hdr,
            text="Light Mode",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._toggle_theme,
        )
        self._theme_btn.pack(side="left")

        # --- Hero Status & Action Banner ---
        hero = self._make_card(self._container, fill="x", pady=(0, 12))

        self._hero_accent_bar = tk.Frame(hero, width=4)
        self._hero_accent_bar.pack(side="left", fill="y", padx=(0, 12))

        hero_left = self._make_inner(hero)
        hero_left.pack(side="left", fill="x", expand=True)

        status_row = self._make_inner(hero_left)
        status_row.pack(anchor="w")

        self._status_dot = tk.Canvas(status_row, width=14, height=14, highlightthickness=0)
        self._dot_id = self._status_dot.create_oval(2, 2, 12, 12, outline="")
        self._status_dot.pack(side="left", padx=(0, 8))

        self._status_lbl = tk.Label(status_row, text="Stopped", font=("Segoe UI", 12, "bold"))
        self._status_lbl.pack(side="left")
        self._primary_labels.append((self._status_lbl, "card_bg"))

        self._session_lbl = tk.Label(hero_left, text="Click-free cursor keeper ready", font=("Segoe UI", 9))
        self._session_lbl.pack(anchor="w", pady=(2, 0))
        self._muted_labels.append((self._session_lbl, "card_bg"))

        self._toggle_btn = tk.Button(
            hero,
            text="Start Staying Online",
            font=("Segoe UI", 11, "bold"),
            bd=0,
            padx=22,
            pady=10,
            cursor="hand2",
            command=self._toggle_engine,
        )
        self._toggle_btn.pack(side="right", padx=(12, 0))

        # --- 2-Column Dashboard Grid ---
        grid = self._make_bg(self._container)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1, uniform="col")
        grid.columnconfigure(1, weight=1, uniform="col")

        left_col = self._make_bg(grid)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 7))

        right_col = self._make_bg(grid)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

        # === LEFT COLUMN ===
        # 1. Movement Direction & Distance
        self._move_card = self._make_card(left_col, fill="x", pady=(0, 12))
        move_card = self._move_card
        move_title = tk.Label(move_card, text="Movement Pattern & Length", font=("Segoe UI", 10, "bold"))
        move_title.pack(anchor="w", pady=(0, 8))
        self._muted_labels.append((move_title, "card_bg"))

        dir_row = self._make_inner(move_card)
        dir_row.pack(fill="x", pady=(0, 10))

        self._diag_btn = tk.Button(
            dir_row,
            text="Diagonal (↗↙)",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            pady=7,
            cursor="hand2",
            command=lambda: self._set_direction("diagonal"),
        )
        self._diag_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self._vert_btn = tk.Button(
            dir_row,
            text="Vertical (↕)",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            pady=7,
            cursor="hand2",
            command=lambda: self._set_direction("vertical"),
        )
        self._vert_btn.pack(side="left", fill="x", expand=True, padx=(2, 2))

        self._rand_btn = tk.Button(
            dir_row,
            text="Random (✦)",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            pady=7,
            cursor="hand2",
            command=lambda: self._set_direction("random"),
        )
        self._rand_btn.pack(side="left", fill="x", expand=True, padx=(4, 0))

        dist_top = self._make_inner(move_card)
        dist_top.pack(fill="x")

        dist_cap = tk.Label(dist_top, text="Sweep Distance:", font=("Segoe UI", 9))
        dist_cap.pack(side="left")
        self._muted_labels.append((dist_cap, "card_bg"))

        self._distance_lbl = tk.Label(dist_top, text="40 px", font=("Segoe UI", 10, "bold"))
        self._distance_lbl.pack(side="right")

        self._distance_slider = tk.Scale(
            move_card,
            from_=10,
            to=600,
            orient="horizontal",
            showvalue=False,
            highlightthickness=0,
            bd=0,
            sliderlength=20,
            command=self._on_distance_slider_changed,
        )
        self._distance_slider.set(40)
        self._distance_slider.pack(fill="x", pady=(2, 6))
        self._scales.append(self._distance_slider)

        dist_preset_row = self._make_inner(move_card)
        dist_preset_row.pack(fill="x")

        self._dist_preset_buttons: dict[int, tk.Button] = {}
        for px, label in [
            (40, "Small (40px)"),
            (150, "Med (150px)"),
            (350, "Large (350px)"),
            (500, "Full (500px)"),
        ]:
            btn = tk.Button(
                dist_preset_row,
                text=label,
                font=("Segoe UI", 9, "bold"),
                bd=0,
                pady=5,
                cursor="hand2",
                command=lambda p=px: self._set_distance(p),
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self._dist_preset_buttons[px] = btn

        # 2. Time Adjustment Lever
        self._time_card = self._make_card(left_col, fill="both", expand=True)
        time_card = self._time_card
        top_row = self._make_inner(time_card)
        top_row.pack(fill="x", pady=(0, 4))

        lever_lbl = tk.Label(top_row, text="Time Adjustment Lever", font=("Segoe UI", 10, "bold"))
        lever_lbl.pack(side="left")
        self._muted_labels.append((lever_lbl, "card_bg"))

        self._interval_summary_lbl = tk.Label(top_row, text="Continuous", font=("Segoe UI", 10, "bold"))
        self._interval_summary_lbl.pack(side="right")

        self._lever = tk.Scale(
            time_card,
            from_=0,
            to=60,
            orient="horizontal",
            showvalue=False,
            highlightthickness=0,
            bd=0,
            sliderlength=20,
            command=self._on_lever_changed,
        )
        self._lever.set(0)
        self._lever.pack(fill="x", pady=(2, 6))
        self._scales.append(self._lever)

        custom_row = self._make_inner(time_card)
        custom_row.pack(fill="x", pady=(0, 8))

        cust_lbl = tk.Label(custom_row, text="Custom (min):", font=("Segoe UI", 9))
        cust_lbl.pack(side="left")
        self._muted_labels.append((cust_lbl, "card_bg"))

        self._spinbox = ttk.Spinbox(
            custom_row,
            from_=0,
            to=999,
            width=5,
            font=("Segoe UI", 10),
            textvariable=self._minutes_var,
            command=self._on_spinbox_changed,
        )
        self._spinbox.pack(side="left", padx=(6, 6))
        self._spinbox.bind("<Return>", lambda _e: self._on_spinbox_changed())
        self._spinbox.bind("<FocusOut>", lambda _e: self._on_spinbox_changed())

        zero_hint = tk.Label(custom_row, text="(0 = Continuous)", font=("Segoe UI", 9))
        zero_hint.pack(side="left")
        self._muted_labels.append((zero_hint, "card_bg"))

        preset_row = self._make_inner(time_card)
        preset_row.pack(fill="x")

        self._preset_buttons: dict[int, tk.Button] = {}
        for mins, label in [(0, "Continuous"), (2, "2 min"), (10, "10 min"), (30, "30 min")]:
            btn = tk.Button(
                preset_row,
                text=label,
                font=("Segoe UI", 9, "bold"),
                bd=0,
                pady=5,
                cursor="hand2",
                command=lambda m=mins: self._set_minutes(m),
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self._preset_buttons[mins] = btn

        # === RIGHT COLUMN ===
        # 1. 12-Hour Schedule (From -> To)
        self._sched_card = self._make_card(right_col, fill="x", pady=(0, 12))
        sched_card = self._sched_card

        sched_chk = tk.Checkbutton(
            sched_card,
            text="Schedule (12-Hour Clock)",
            variable=self._schedule_enabled_var,
            command=self._push_config,
            font=("Segoe UI", 10, "bold"),
            highlightthickness=0,
            cursor="hand2",
            anchor="w",
        )
        sched_chk.pack(fill="x", pady=(0, 8))
        self._checkbuttons.append(sched_chk)

        # From row
        from_row = self._make_inner(sched_card)
        from_row.pack(fill="x", pady=(0, 6))

        from_lbl = tk.Label(from_row, text="From:", font=("Segoe UI", 9, "bold"), width=5, anchor="w")
        from_lbl.pack(side="left")
        self._muted_labels.append((from_lbl, "card_bg"))

        self._start_hr_spin = ttk.Spinbox(
            from_row,
            from_=1,
            to=12,
            width=3,
            font=("Segoe UI", 10),
            textvariable=self._start_hour_var,
            command=self._push_config,
        )
        self._start_hr_spin.pack(side="left", padx=(4, 2))
        self._start_hr_spin.bind("<FocusOut>", lambda _e: self._push_config())

        colon1 = tk.Label(from_row, text=":", font=("Segoe UI", 10, "bold"))
        colon1.pack(side="left")
        self._muted_labels.append((colon1, "card_bg"))

        self._start_min_spin = ttk.Spinbox(
            from_row,
            values=[f"{m:02d}" for m in range(60)],
            width=3,
            font=("Segoe UI", 10),
            textvariable=self._start_min_var,
            command=self._push_config,
        )
        self._start_min_spin.pack(side="left", padx=(2, 8))
        self._start_min_spin.bind("<FocusOut>", lambda _e: self._push_config())

        self._start_ampm_btn = tk.Button(
            from_row,
            text="AM",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=self._toggle_start_ampm,
        )
        self._start_ampm_btn.pack(side="left")

        # To row
        to_row = self._make_inner(sched_card)
        to_row.pack(fill="x")

        to_lbl = tk.Label(to_row, text="To:", font=("Segoe UI", 9, "bold"), width=5, anchor="w")
        to_lbl.pack(side="left")
        self._muted_labels.append((to_lbl, "card_bg"))

        self._end_hr_spin = ttk.Spinbox(
            to_row,
            from_=1,
            to=12,
            width=3,
            font=("Segoe UI", 10),
            textvariable=self._end_hour_var,
            command=self._push_config,
        )
        self._end_hr_spin.pack(side="left", padx=(4, 2))
        self._end_hr_spin.bind("<FocusOut>", lambda _e: self._push_config())

        colon2 = tk.Label(to_row, text=":", font=("Segoe UI", 10, "bold"))
        colon2.pack(side="left")
        self._muted_labels.append((colon2, "card_bg"))

        self._end_min_spin = ttk.Spinbox(
            to_row,
            values=[f"{m:02d}" for m in range(60)],
            width=3,
            font=("Segoe UI", 10),
            textvariable=self._end_min_var,
            command=self._push_config,
        )
        self._end_min_spin.pack(side="left", padx=(2, 8))
        self._end_min_spin.bind("<FocusOut>", lambda _e: self._push_config())

        self._end_ampm_btn = tk.Button(
            to_row,
            text="PM",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=self._toggle_end_ampm,
        )
        self._end_ampm_btn.pack(side="left")

        # 2. Auto-Stop Timer Card
        timer_card = self._make_card(right_col, fill="x", pady=(0, 12))
        timer_title = tk.Label(timer_card, text="Auto-Stop Timer", font=("Segoe UI", 10, "bold"))
        timer_title.pack(anchor="w", pady=(0, 8))
        self._muted_labels.append((timer_title, "card_bg"))

        stop_row = self._make_inner(timer_card)
        stop_row.pack(fill="x")

        self._auto_stop_spin = ttk.Spinbox(
            stop_row,
            from_=0,
            to=1440,
            width=5,
            font=("Segoe UI", 10),
            textvariable=self._auto_stop_var,
            command=self._on_auto_stop_changed,
        )
        self._auto_stop_spin.pack(side="left", padx=(0, 6))
        self._auto_stop_spin.bind("<Return>", lambda _e: self._on_auto_stop_changed())
        self._auto_stop_spin.bind("<FocusOut>", lambda _e: self._on_auto_stop_changed())

        min_lbl = tk.Label(stop_row, text="min", font=("Segoe UI", 9))
        min_lbl.pack(side="left", padx=(0, 8))
        self._muted_labels.append((min_lbl, "card_bg"))

        self._auto_stop_buttons: dict[int, tk.Button] = {}
        for mins, label in [(0, "Off"), (60, "1h"), (120, "2h"), (240, "4h")]:
            btn = tk.Button(
                stop_row,
                text=label,
                font=("Segoe UI", 9, "bold"),
                bd=0,
                padx=9,
                pady=4,
                cursor="hand2",
                command=lambda m=mins: self._set_auto_stop(m),
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self._auto_stop_buttons[mins] = btn

        # 3. Options Card
        opts_card = self._make_card(right_col, fill="both", expand=True)
        opts_title = tk.Label(opts_card, text="Options", font=("Segoe UI", 10, "bold"))
        opts_title.pack(anchor="w", pady=(0, 6))
        self._muted_labels.append((opts_title, "card_bg"))

        for var, text in [
            (self._show_corner_box_var, "Show floating Stop box at corner"),
            (self._prevent_sleep_var, "Prevent Windows sleep & screen lock"),
            (self._natural_drift_var, "Natural drift (±20% random timing & distance)"),
        ]:
            chk = tk.Checkbutton(
                opts_card,
                text=text,
                variable=var,
                command=self._on_option_toggled,
                font=("Segoe UI", 9),
                highlightthickness=0,
                cursor="hand2",
                anchor="w",
            )
            chk.pack(fill="x", pady=2)
            self._checkbuttons.append(chk)

        # --- Footer ---
        footer = self._make_bg(self._container)
        footer.pack(fill="x", pady=(10, 0))

        self._footer_lbl = tk.Label(
            footer,
            text="Click-Free Guarantee: Moves cursor only — never clicks",
            font=("Segoe UI", 9),
        )
        self._footer_lbl.pack()
        self._muted_labels.append((self._footer_lbl, "bg"))

    def _toggle_start_ampm(self) -> None:
        self._start_ampm = "PM" if self._start_ampm == "AM" else "AM"
        self._start_ampm_btn.configure(text=self._start_ampm)
        self._push_config()

    def _toggle_end_ampm(self) -> None:
        self._end_ampm = "PM" if self._end_ampm == "AM" else "AM"
        self._end_ampm_btn.configure(text=self._end_ampm)
        self._push_config()

    def _format_12h(self, hour_var: tk.IntVar, min_var: tk.StringVar, ampm: str) -> str:
        try:
            hr = max(1, min(12, int(hour_var.get())))
        except (ValueError, tk.TclError):
            hr = 9
        try:
            mn = max(0, min(59, int(min_var.get())))
        except (ValueError, tk.TclError):
            mn = 0
        return f"{hr:02d}:{mn:02d} {ampm}"

    def _toggle_theme(self) -> None:
        self._theme_name = "light" if self._theme_name == "dark" else "dark"
        self._theme_btn.configure(text="Dark Mode" if self._theme_name == "light" else "Light Mode")
        self._apply_theme()

    def _apply_theme(self) -> None:
        bg = self._c("bg")
        card_bg = self._c("card_bg")
        border = self._c("border")
        text = self._c("text")
        muted = self._c("muted")
        accent = self._c("accent")
        trough = self._c("trough")
        btn_idle = self._c("btn_idle")
        btn_idle_text = self._c("btn_idle_text")

        self.root.configure(bg=bg)
        for frame in self._bg_frames:
            frame.configure(bg=bg)
        for card in self._bordered_cards:
            card.configure(bg=card_bg, highlightbackground=border)
        for frame in self._inner_frames:
            frame.configure(bg=card_bg)

        for lbl, role in self._primary_labels:
            lbl.configure(fg=text, bg=self._c(role))
        for lbl, role in self._muted_labels:
            lbl.configure(fg=muted, bg=self._c(role))

        self._distance_lbl.configure(fg=accent, bg=card_bg)
        self._interval_summary_lbl.configure(fg=accent, bg=card_bg)
        self._status_dot.configure(bg=card_bg)

        for scale in self._scales:
            scale.configure(
                bg=card_bg,
                fg=text,
                troughcolor=trough,
                activebackground=accent,
            )

        for chk in self._checkbuttons:
            chk.configure(
                fg=text,
                bg=card_bg,
                activebackground=card_bg,
                activeforeground=text,
                selectcolor=trough,
            )

        if self._guide_btn is not None:
            self._guide_btn.configure(bg=btn_idle, fg=btn_idle_text)
        self._feedback_btn.configure(bg=btn_idle, fg=btn_idle_text)
        self._updates_btn.configure(bg=btn_idle, fg=btn_idle_text)
        self._theme_btn.configure(bg=btn_idle, fg=btn_idle_text)
        self._start_ampm_btn.configure(bg=accent, fg="#ffffff")
        self._end_ampm_btn.configure(bg=accent, fg="#ffffff")

        self._sync_direction_styles()
        self._sync_distance_styles()
        self._sync_preset_styles()
        self._sync_auto_stop_styles()
        self._refresh_toggle_button_style()
        self._refresh_status_dot_color()
        self._apply_corner_box_theme()

    def _refresh_status_dot_color(self) -> None:
        if self._last_state == "stopped":
            color = self._c("muted")
        elif self._last_state in ("paused_user_active", "scheduled_wait"):
            color = self._c("warning")
        else:
            color = self._c("success")
        self._status_dot.itemconfigure(self._dot_id, fill=color)
        if hasattr(self, "_hero_accent_bar"):
            self._hero_accent_bar.configure(bg=color)
        if self._corner_dot_canvas and self._corner_dot_id:
            self._corner_dot_canvas.itemconfigure(self._corner_dot_id, fill=color)

    def _refresh_toggle_button_style(self) -> None:
        if self._engine.is_running():
            self._toggle_btn.configure(
                text="Stop",
                fg="#ffffff",
                bg=self._c("danger"),
                activebackground=self._c("danger_hover"),
                activeforeground="#ffffff",
            )
        else:
            self._toggle_btn.configure(
                text="Start Staying Online",
                fg="#ffffff",
                bg=self._c("accent"),
                activebackground=self._c("accent_hover"),
                activeforeground="#ffffff",
            )

    def _set_direction(self, direction: Direction) -> None:
        self._direction_var.set(direction)
        self._sync_direction_styles()
        self._push_config()

    def _sync_direction_styles(self) -> None:
        accent = self._c("accent")
        idle = self._c("btn_idle")
        idle_txt = self._c("btn_idle_text")
        current = self._direction_var.get()
        for key, btn in (
            ("diagonal", self._diag_btn),
            ("vertical", self._vert_btn),
            ("random", self._rand_btn),
        ):
            btn.configure(
                bg=accent if current == key else idle,
                fg="#ffffff" if current == key else idle_txt,
            )

    def _on_distance_slider_changed(self, value: str) -> None:
        px = max(10, min(600, int(float(value))))
        self._distance_var.set(px)
        self._distance_lbl.configure(text=f"{px} px")
        self._sync_distance_styles()
        self._push_config()

    def _set_distance(self, px: int) -> None:
        px = max(10, min(600, px))
        self._distance_var.set(px)
        self._distance_slider.set(px)
        self._distance_lbl.configure(text=f"{px} px")
        self._sync_distance_styles()
        self._push_config()

    def _sync_distance_styles(self) -> None:
        current = self._safe_distance()
        accent = self._c("accent")
        idle = self._c("btn_idle")
        idle_txt = self._c("btn_idle_text")
        for px, btn in self._dist_preset_buttons.items():
            btn.configure(bg=accent if px == current else idle, fg="#ffffff" if px == current else idle_txt)

    def _safe_distance(self) -> int:
        try:
            return max(10, min(600, int(self._distance_var.get())))
        except (ValueError, tk.TclError):
            return 40

    def _on_lever_changed(self, value: str) -> None:
        mins = int(float(value))
        if self._minutes_var.get() != mins:
            self._minutes_var.set(mins)
        self._sync_preset_styles()
        self._update_interval_label()
        self._push_config()

    def _on_spinbox_changed(self) -> None:
        try:
            mins = max(0, min(999, int(self._minutes_var.get())))
        except (ValueError, tk.TclError):
            mins = 0
        self._minutes_var.set(mins)
        self._lever.set(min(60, mins))
        self._sync_preset_styles()
        self._update_interval_label()
        self._push_config()

    def _set_minutes(self, mins: int) -> None:
        self._minutes_var.set(mins)
        self._lever.set(min(60, mins))
        self._sync_preset_styles()
        self._update_interval_label()
        self._push_config()

    def _sync_preset_styles(self) -> None:
        current = self._safe_minutes()
        accent = self._c("accent")
        idle = self._c("btn_idle")
        idle_txt = self._c("btn_idle_text")
        for mins, btn in self._preset_buttons.items():
            btn.configure(bg=accent if mins == current else idle, fg="#ffffff" if mins == current else idle_txt)

    def _on_auto_stop_changed(self) -> None:
        try:
            mins = max(0, min(1440, int(self._auto_stop_var.get())))
        except (ValueError, tk.TclError):
            mins = 0
        self._auto_stop_var.set(mins)
        self._sync_auto_stop_styles()
        self._push_config()

    def _set_auto_stop(self, mins: int) -> None:
        self._auto_stop_var.set(mins)
        self._sync_auto_stop_styles()
        self._push_config()

    def _sync_auto_stop_styles(self) -> None:
        current = self._safe_auto_stop()
        accent = self._c("accent")
        idle = self._c("btn_idle")
        idle_txt = self._c("btn_idle_text")
        for mins, btn in self._auto_stop_buttons.items():
            btn.configure(bg=accent if mins == current else idle, fg="#ffffff" if mins == current else idle_txt)

    def _update_interval_label(self) -> None:
        mins = self._safe_minutes()
        if mins == 0:
            self._interval_summary_lbl.configure(text="Continuous (3s)")
        else:
            self._interval_summary_lbl.configure(text=f"Every {mins} min")

    def _safe_minutes(self) -> int:
        try:
            return max(0, int(self._minutes_var.get()))
        except (ValueError, tk.TclError):
            return 0

    def _safe_auto_stop(self) -> int:
        try:
            return max(0, min(1440, int(self._auto_stop_var.get())))
        except (ValueError, tk.TclError):
            return 0

    def _current_config(self) -> MoverConfig:
        raw_dir = self._direction_var.get()
        direction: Direction = (
            raw_dir if raw_dir in ("diagonal", "vertical", "random") else "diagonal"
        )
        return MoverConfig(
            direction=direction,
            interval_minutes=self._safe_minutes(),
            distance_px=self._safe_distance(),
            auto_pause=True,
            natural_drift=bool(self._natural_drift_var.get()),
            prevent_sleep=bool(self._prevent_sleep_var.get()),
            auto_stop_minutes=self._safe_auto_stop(),
            schedule_enabled=bool(self._schedule_enabled_var.get()),
            schedule_start=self._format_12h(self._start_hour_var, self._start_min_var, self._start_ampm),
            schedule_end=self._format_12h(self._end_hour_var, self._end_min_var, self._end_ampm),
        )

    def _on_option_toggled(self) -> None:
        self._push_config()
        if self._engine.is_running() and self._show_corner_box_var.get():
            self._show_corner_box()
        else:
            self._hide_corner_box()

    def _push_config(self) -> None:
        self._engine.update_config(self._current_config())

    def _toggle_engine(self) -> None:
        if self._engine.is_running():
            self._stop_from_ui()
        else:
            self._stop_prompt_armed = True
            self._engine.update_config(self._current_config())
            self._engine.start()
            if self._show_corner_box_var.get():
                self._show_corner_box()
        self._refresh_toggle_button_style()

    def _stop_from_ui(self) -> None:
        self._dismiss_stop_prompt()
        self._hide_corner_box()
        self._engine.stop()
        self._refresh_toggle_button_style()

    # --- Floating Corner Stop Box ---

    def _show_corner_box(self) -> None:
        if self._is_closing:
            return
        if self._corner_win is not None and self._corner_win.winfo_exists():
            self._corner_win.deiconify()
            return

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)

        frame = tk.Frame(win, highlightthickness=1, padx=10, pady=6)
        frame.pack()

        dot = tk.Canvas(frame, width=12, height=12, highlightthickness=0)
        dot_id = dot.create_oval(2, 2, 10, 10, fill=self._c("success"), outline="")
        dot.pack(side="left", padx=(0, 6))

        lbl = tk.Label(frame, text="Online", font=("Segoe UI", 9, "bold"))
        lbl.pack(side="left", padx=(0, 8))

        stop_btn = tk.Button(
            frame,
            text="Stop",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._stop_from_ui,
        )
        stop_btn.pack(side="left")

        self._corner_win = win
        self._corner_dot_canvas = dot
        self._corner_dot_id = dot_id
        self._corner_lbl = lbl
        self._corner_stop_btn = stop_btn
        self._apply_corner_box_theme()

        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        win.geometry(f"{w}x{h}+{sw - w - 20}+{sh - h - 90}")

    def _apply_corner_box_theme(self) -> None:
        if self._corner_win is None or not self._corner_win.winfo_exists():
            return
        card_bg = self._c("card_bg")
        border = self._c("border")
        text = self._c("text")
        for child in self._corner_win.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=card_bg, highlightbackground=border)
        if self._corner_dot_canvas:
            self._corner_dot_canvas.configure(bg=card_bg)
        if self._corner_lbl:
            self._corner_lbl.configure(bg=card_bg, fg=text)
        if self._corner_stop_btn:
            self._corner_stop_btn.configure(
                bg=self._c("danger"),
                fg="#ffffff",
                activebackground=self._c("danger_hover"),
                activeforeground="#ffffff",
            )

    def _hide_corner_box(self) -> None:
        if self._corner_win is not None and self._corner_win.winfo_exists():
            self._corner_win.destroy()
        self._corner_win = None
        self._corner_dot_canvas = None
        self._corner_dot_id = None
        self._corner_lbl = None
        self._corner_stop_btn = None

    # --- Mouse Movement Confirmation Popup (Auto-continues after 2 min) ---

    def _show_stop_prompt(self, timeout_sec: int = 120) -> None:
        if self._is_closing:
            return
        if self._stop_prompt_win is not None and self._stop_prompt_win.winfo_exists():
            return

        win = tk.Toplevel(self.root)
        win.title("Stay Online")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.configure(bg=self._c("card_bg"))

        body = tk.Frame(win, bg=self._c("card_bg"), padx=22, pady=18)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text="Mouse movement detected.\nShould Stay Online stop?",
            font=("Segoe UI", 11, "bold"),
            fg=self._c("text"),
            bg=self._c("card_bg"),
            justify="center",
        ).pack(pady=(0, 6))

        self._stop_prompt_remaining = max(1, int(timeout_sec))
        countdown_lbl = tk.Label(
            body,
            text=f"Auto-continuing in {format_countdown(self._stop_prompt_remaining)} if no response",
            font=("Segoe UI", 9),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
        )
        countdown_lbl.pack(pady=(0, 14))
        self._stop_prompt_countdown_lbl = countdown_lbl

        btn_row = tk.Frame(body, bg=self._c("card_bg"))
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Stop",
            font=("Segoe UI", 10, "bold"),
            bg=self._c("danger"),
            fg="#ffffff",
            activebackground=self._c("danger_hover"),
            activeforeground="#ffffff",
            bd=0,
            padx=18,
            pady=7,
            cursor="hand2",
            command=self._stop_from_ui,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(
            btn_row,
            text="Keep Running",
            font=("Segoe UI", 10, "bold"),
            bg=self._c("btn_idle"),
            fg=self._c("btn_idle_text"),
            bd=0,
            padx=14,
            pady=7,
            cursor="hand2",
            command=self._dismiss_stop_prompt,
        ).pack(side="left", fill="x", expand=True, padx=(6, 0))

        win.protocol("WM_DELETE_WINDOW", self._dismiss_stop_prompt)
        self._stop_prompt_win = win

        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        self._stop_prompt_after_id = self.root.after(1000, self._tick_stop_prompt)

    def _tick_stop_prompt(self) -> None:
        if self._is_closing or self._stop_prompt_win is None or not self._stop_prompt_win.winfo_exists():
            self._stop_prompt_after_id = None
            return
        self._stop_prompt_remaining -= 1
        if self._stop_prompt_remaining <= 0:
            self._dismiss_stop_prompt()
            return
        if self._stop_prompt_countdown_lbl is not None:
            self._stop_prompt_countdown_lbl.configure(
                text=f"Auto-continuing in {format_countdown(self._stop_prompt_remaining)} if no response"
            )
        self._stop_prompt_after_id = self.root.after(1000, self._tick_stop_prompt)

    def _dismiss_stop_prompt(self) -> None:
        if self._stop_prompt_after_id is not None:
            try:
                self.root.after_cancel(self._stop_prompt_after_id)
            except tk.TclError:
                pass
            self._stop_prompt_after_id = None
        if self._stop_prompt_win is not None and self._stop_prompt_win.winfo_exists():
            self._stop_prompt_win.destroy()
        self._stop_prompt_win = None
        self._stop_prompt_countdown_lbl = None

    # --- First-Time User Guide & Feedback ---

    def _is_first_run(self) -> bool:
        try:
            if not self._prefs_path.exists():
                return True
            data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            return not bool(data.get("seen_guide", False))
        except Exception:
            return False

    def _mark_guide_seen(self) -> None:
        try:
            data = {}
            if self._prefs_path.exists():
                data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            data["seen_guide"] = True
            self._prefs_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _start_guided_tour(self) -> None:
        if self._is_closing:
            return
        self._tour_step_idx = 0
        self._show_tour_step()

    def _tour_steps(self) -> list[tuple[tk.Widget, str, str, str]]:
        return [
            (
                self._toggle_btn,
                "▲",
                "1. Start / Stop Keeping Online",
                "Click this button anytime to start or stop moving your cursor. While active, a small Stop box also appears at the bottom-right corner of your screen.",
            ),
            (
                self._move_card,
                "◀",
                "2. Movement Pattern & Length",
                "Pick Diagonal, Vertical, or Random (multi-point loop) sweeps and adjust the sweep distance from 10 to 600 px. Zero clicks are ever made.",
            ),
            (
                self._time_card,
                "◀",
                "3. Time Adjustment Lever",
                "Keep at Continuous (every 3s) or drag the lever / pick presets (2 min, 10 min, 30 min, or any custom number).",
            ),
            (
                self._sched_card,
                "▶",
                "4. 12-Hour Schedule & Auto-Stop",
                "Optionally limit activity to a 12-hour From → To window (AM/PM) or set an Auto-Stop timer. If you move the mouse by mistake, a 2-minute popup asks before stopping.",
            ),
        ]

    def _clear_tour_highlight(self) -> None:
        if self._tour_highlighted is not None:
            try:
                if isinstance(self._tour_highlighted, tk.Frame):
                    self._tour_highlighted.configure(
                        highlightthickness=1,
                        highlightbackground=self._c("border"),
                    )
            except tk.TclError:
                pass
            self._tour_highlighted = None

    def _show_tour_step(self) -> None:
        if self._is_closing:
            return
        self._close_tour_window()
        self._clear_tour_highlight()

        steps = self._tour_steps()
        if self._tour_step_idx >= len(steps):
            self._finish_guided_tour()
            return

        target, arrow, title, desc = steps[self._tour_step_idx]
        if isinstance(target, tk.Frame):
            target.configure(highlightthickness=2, highlightbackground="#38bdf8")
            self._tour_highlighted = target

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#38bdf8")

        inner = tk.Frame(win, bg=self._c("card_bg"), padx=16, pady=14)
        inner.pack(padx=2, pady=2)

        hdr = tk.Frame(inner, bg=self._c("card_bg"))
        hdr.pack(fill="x", pady=(0, 6))

        tk.Label(
            hdr,
            text=f"{arrow}  {title}",
            font=("Segoe UI", 11, "bold"),
            fg="#38bdf8",
            bg=self._c("card_bg"),
        ).pack(side="left")

        tk.Label(
            hdr,
            text=f"{self._tour_step_idx + 1}/{len(steps)}",
            font=("Segoe UI", 9, "bold"),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
        ).pack(side="right", padx=(10, 0))

        tk.Label(
            inner,
            text=desc,
            font=("Segoe UI", 9),
            fg=self._c("text"),
            bg=self._c("card_bg"),
            wraplength=310,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        btn_row = tk.Frame(inner, bg=self._c("card_bg"))
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Skip",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("btn_idle"),
            fg=self._c("btn_idle_text"),
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
            command=self._finish_guided_tour,
        ).pack(side="left")

        is_last = self._tour_step_idx == len(steps) - 1
        tk.Button(
            btn_row,
            text="Done ✓" if is_last else "Next →",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("accent"),
            fg="#ffffff",
            activebackground=self._c("accent_hover"),
            activeforeground="#ffffff",
            bd=0,
            padx=16,
            pady=5,
            cursor="hand2",
            command=self._advance_tour_step,
        ).pack(side="right")

        self._tour_win = win
        self.root.update_idletasks()
        win.update_idletasks()

        tx = target.winfo_rootx()
        ty = target.winfo_rooty()
        tw = target.winfo_width()
        th = target.winfo_height()
        ww = win.winfo_reqwidth()
        wh = win.winfo_reqheight()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()

        if arrow == "▲":
            px = min(max(12, tx + (tw - ww) // 2), sw - ww - 12)
            py = min(ty + th + 8, sh - wh - 40)
        elif arrow == "◀":
            px = min(tx + tw + 10, sw - ww - 12)
            py = min(max(12, ty + (th - wh) // 2), sh - wh - 40)
        else:
            px = max(12, tx - ww - 10)
            py = min(max(12, ty + (th - wh) // 2), sh - wh - 40)

        win.geometry(f"{ww}x{wh}+{px}+{py}")

    def _advance_tour_step(self) -> None:
        self._tour_step_idx += 1
        self._show_tour_step()

    def _close_tour_window(self) -> None:
        if self._tour_win is not None and self._tour_win.winfo_exists():
            self._tour_win.destroy()
        self._tour_win = None

    def _finish_guided_tour(self) -> None:
        self._close_tour_window()
        self._clear_tour_highlight()
        self._mark_guide_seen()
        self._first_run = False
        if self._guide_btn is not None:
            self._guide_btn.pack_forget()
            self._guide_btn.destroy()
            self._guide_btn = None

    def _show_feedback_dialog(self) -> None:
        if self._is_closing:
            return
        target_email = "stayonline.app@gmail.com"

        win = tk.Toplevel(self.root)
        win.title("Send Feedback & Suggestions")
        win.resizable(False, False)
        win.configure(bg=self._c("card_bg"))

        body = tk.Frame(win, bg=self._c("card_bg"), padx=22, pady=18)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text="Feedback & Feature Suggestions",
            font=("Segoe UI", 13, "bold"),
            fg=self._c("text"),
            bg=self._c("card_bg"),
        ).pack(anchor="w", pady=(0, 4))

        tk.Label(
            body,
            text=f"Sends to: {target_email}",
            font=("Segoe UI", 9),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
        ).pack(anchor="w", pady=(0, 10))

        cat_var = tk.StringVar(value="Feature Suggestion")
        cat_combo = ttk.Combobox(
            body,
            textvariable=cat_var,
            values=["Feature Suggestion", "Bug Report", "General Feedback"],
            state="readonly",
            font=("Segoe UI", 9),
            width=26,
        )
        cat_combo.pack(anchor="w", pady=(0, 8))

        subj_var = tk.StringVar(value="")
        tk.Label(
            body,
            text="Subject:",
            font=("Segoe UI", 9, "bold"),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
        ).pack(anchor="w")
        subj_entry = ttk.Entry(body, textvariable=subj_var, width=46, font=("Segoe UI", 10))
        subj_entry.pack(fill="x", pady=(2, 8))

        tk.Label(
            body,
            text="Message / Suggestion:",
            font=("Segoe UI", 9, "bold"),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
        ).pack(anchor="w")
        msg_text = tk.Text(body, width=46, height=6, font=("Segoe UI", 10), wrap="word")
        msg_text.pack(fill="x", pady=(2, 10))

        status_lbl = tk.Label(
            body,
            text="",
            font=("Segoe UI", 9),
            fg=self._c("success"),
            bg=self._c("card_bg"),
        )
        status_lbl.pack(anchor="w", pady=(0, 6))

        def build_subject_and_body() -> tuple[str, str]:
            s = subj_var.get().strip() or "Stay Online Feedback"
            full_subj = f"[{cat_var.get()}] {s}"
            full_body = msg_text.get("1.0", "end").strip()
            return full_subj, full_body

        def send_gmail_browser() -> None:
            s, b = build_subject_and_body()
            gmail_url = (
                f"https://mail.google.com/mail/?view=cm&fs=1"
                f"&to={quote(target_email)}&su={quote(s)}&body={quote(b)}"
            )
            webbrowser.open(gmail_url)
            status_lbl.configure(text=f"Opened Gmail in browser for {target_email}")

        def send_outlook_browser() -> None:
            s, b = build_subject_and_body()
            outlook_url = (
                f"https://outlook.live.com/mail/0/deeplink/compose"
                f"?to={quote(target_email)}&subject={quote(s)}&body={quote(b)}"
            )
            webbrowser.open(outlook_url)
            status_lbl.configure(text=f"Opened Outlook in browser for {target_email}")

        def copy_details() -> None:
            s, b = build_subject_and_body()
            self.root.clipboard_clear()
            self.root.clipboard_append(f"To: {target_email}\nSubject: {s}\n\n{b}")
            status_lbl.configure(text=f"Copied {target_email} & message to clipboard!")

        btn_row = tk.Frame(body, bg=self._c("card_bg"))
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Send in Gmail (Browser)",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("accent"),
            fg="#ffffff",
            activebackground=self._c("accent_hover"),
            activeforeground="#ffffff",
            bd=0,
            padx=12,
            pady=7,
            cursor="hand2",
            command=send_gmail_browser,
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_row,
            text="Outlook Web",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("btn_idle"),
            fg=self._c("btn_idle_text"),
            bd=0,
            padx=11,
            pady=7,
            cursor="hand2",
            command=send_outlook_browser,
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_row,
            text="Copy Text",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("btn_idle"),
            fg=self._c("btn_idle_text"),
            bd=0,
            padx=11,
            pady=7,
            cursor="hand2",
            command=copy_details,
        ).pack(side="left")

    def _show_updates_dialog(self) -> None:
        if self._is_closing:
            return
        win = tk.Toplevel(self.root)
        win.title("Stay Online — Check for Updates")
        win.resizable(False, False)
        win.configure(bg=self._c("card_bg"))

        body = tk.Frame(win, bg=self._c("card_bg"), padx=22, pady=18)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=f"Stay Online v{__version__}",
            font=("Segoe UI", 13, "bold"),
            fg=self._c("text"),
            bg=self._c("card_bg"),
        ).pack(anchor="w", pady=(0, 6))

        msg_lbl = tk.Label(
            body,
            text="Checking GitHub Releases for updates...",
            font=("Segoe UI", 9),
            fg=self._c("muted"),
            bg=self._c("card_bg"),
            wraplength=340,
            justify="left",
        )
        msg_lbl.pack(anchor="w", pady=(0, 14))

        btn_row = tk.Frame(body, bg=self._c("card_bg"))
        btn_row.pack(fill="x")

        dl_btn = tk.Button(
            btn_row,
            text="Download Update",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("accent"),
            fg="#ffffff",
            activebackground=self._c("accent_hover"),
            activeforeground="#ffffff",
            bd=0,
            padx=14,
            pady=7,
            cursor="hand2",
        )

        tk.Button(
            btn_row,
            text="Close",
            font=("Segoe UI", 9, "bold"),
            bg=self._c("btn_idle"),
            fg=self._c("btn_idle_text"),
            bd=0,
            padx=14,
            pady=7,
            cursor="hand2",
            command=win.destroy,
        ).pack(side="right")

        if not GITHUB_REPO.strip():
            msg_lbl.configure(
                text=(
                    "You are running v" + __version__ + ".\n\n"
                    "To push updates to users automatically, set GITHUB_REPO = "
                    "\"<your-username>/stay-online\" in stay_online/__init__.py "
                    "and publish new releases on GitHub."
                )
            )
            return

        def worker() -> None:
            try:
                info: UpdateInfo = check_latest_release(GITHUB_REPO, __version__)
                def on_done() -> None:
                    if not win.winfo_exists():
                        return
                    if info.available:
                        notes = f"\n\n{info.release_notes[:220]}" if info.release_notes else ""
                        msg_lbl.configure(
                            text=f"New version available: v{info.latest_version}!{notes}",
                            fg=self._c("success"),
                        )
                        dl_btn.configure(command=lambda: webbrowser.open(info.download_url))
                        dl_btn.pack(side="left")
                    else:
                        msg_lbl.configure(text=f"You are up to date (v{info.current_version}).")
                self._schedule_ui(on_done)
            except Exception as exc:
                def on_err() -> None:
                    if win.winfo_exists():
                        msg_lbl.configure(text=f"Could not check updates: {exc}")
                self._schedule_ui(on_err)

        threading.Thread(target=worker, daemon=True).start()

    def _schedule_ui(self, fn: object) -> None:
        if self._is_closing:
            return
        try:
            self.root.after(0, fn)  # type: ignore[arg-type]
        except (tk.TclError, RuntimeError):
            pass

    def _on_engine_status(
        self,
        state: EngineState,
        remaining_sec: float | None,
        move_count: int,
        session_remaining_sec: float | None,
    ) -> None:
        self._schedule_ui(
            lambda: self._apply_status_ui(
                state, remaining_sec, move_count, session_remaining_sec
            )
        )

    def _apply_status_ui(
        self,
        state: EngineState,
        remaining_sec: float | None,
        move_count: int,
        session_remaining_sec: float | None,
    ) -> None:
        if self._is_closing:
            return
        self._last_state = state
        self._move_count_lbl.configure(text=f"Moves: {move_count}")
        self._refresh_status_dot_color()

        if session_remaining_sec is not None and state != "stopped":
            self._session_lbl.configure(
                text=f"Auto-stop in {format_countdown(session_remaining_sec)}"
            )
        elif state == "stopped":
            self._session_lbl.configure(text="Click-free cursor keeper ready")
        else:
            self._session_lbl.configure(text="Running continuously")

        if state == "stopped":
            self._status_lbl.configure(text="Stopped")
            self._refresh_toggle_button_style()
            self._hide_corner_box()
            self._dismiss_stop_prompt()
        elif state == "scheduled_wait":
            s_start = self._format_12h(self._start_hour_var, self._start_min_var, self._start_ampm)
            s_end = self._format_12h(self._end_hour_var, self._end_min_var, self._end_ampm)
            self._status_lbl.configure(text=f"Scheduled ({s_start} – {s_end})")
            if self._corner_lbl:
                self._corner_lbl.configure(text="Waiting")
        elif state == "paused_user_active":
            self._status_lbl.configure(text="Paused — User Active")
            if self._corner_lbl:
                self._corner_lbl.configure(text="Paused")
            if self._stop_prompt_armed:
                self._stop_prompt_armed = False
                self._show_stop_prompt()
        else:
            self._stop_prompt_armed = True
            mins = self._safe_minutes()
            if mins == 0:
                self._status_lbl.configure(text="Active — Continuous")
            else:
                self._status_lbl.configure(
                    text=f"Active — Next move in {format_countdown(remaining_sec)}"
                )
            if self._corner_lbl:
                self._corner_lbl.configure(text="Online")

    def _quit_app(self) -> None:
        self._is_closing = True
        self._close_tour_window()
        self._dismiss_stop_prompt()
        self._hide_corner_box()
        self._engine.stop()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
