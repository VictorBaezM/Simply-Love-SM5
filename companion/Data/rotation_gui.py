"""
ITGmania Daily Rotation Manager GUI
A desktop form to customize per-category quotas, online candidate search depth,
and trigger fresh DDR simfiles from Zenius-I-vanisher.
"""

import sys
import os
import io
import time
import threading
import queue
import subprocess
from pathlib import Path

if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

# Import core rotation engine
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import itgmania_rotation_launcher as engine

GENRE_INFO = [
    ("Rhythm Game", "🎮 Rhythm Game & Hardcore", "BEMANI, Sound Voltex, Camellia, kors k, Laur..."),
    ("Electronic", "⚡ Electronic & Dance", "Knife Party, Skrillex, Avicii, Pendulum, KUURO..."),
    ("Subject & Anime Themes", "🌸 Subject & Anime Themes", "PinocchioP, Hatsune Miku, Ado, Flow, YOASOBI..."),
    ("Rock & Alternative", "🎸 Rock & Alternative", "Linkin Park, Fall Out Boy, DragonForce, Paramore..."),
    ("Remixes", "🎛️ Remixes & VIP Edits", "Remix, VIP, Bootleg, Extended Mix, Club Mix...")
]

DEFAULT_QUOTAS = {
    "Rhythm Game": 3,
    "Electronic": 3,
    "Subject & Anime Themes": 3,
    "Rock & Alternative": 3,
    "Remixes": 3
}

class RotationManagerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ITGmania Daily Rotation Manager")
        self.root.geometry("860x740")
        self.root.minsize(800, 680)
        self.root.configure(bg="#121214")

        # Set taskbar icon if available
        icon_path = engine.PROGRAM_DIR / "ITGmania.exe"
        try:
            self.root.iconbitmap(str(icon_path))
        except Exception:
            pass

        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))

        self.msg_queue = queue.Queue()
        self.is_running = False

        # Load persisted settings from state
        self.state = engine.load_state()
        saved_quotas = self.state.get("category_quotas", {})
        self.quotas = {}
        for g, _, _ in GENRE_INFO:
            self.quotas[g] = int(saved_quotas.get(g, DEFAULT_QUOTAS.get(g, 3)))

        self.search_depth = int(self.state.get("total_search_candidates", 50))
        self.focus_artists, self.focus_tags = engine.get_curated_focus_catalog()
        self.init_focus_mode = self.state.get("focus_mode", "none")
        self.init_focus_value = self.state.get("focus_value", "")

        self._apply_styles()
        self._build_ui()
        self._update_all_displays()
        self._refresh_pack_status()
        self._process_queue()

    def _apply_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        bg_dark = "#121214"
        card_bg = "#1e1e24"
        text_light = "#f4f4f5"
        text_muted = "#a1a1aa"
        accent_green = "#10b981"

        style.configure("TFrame", background=bg_dark)
        style.configure("Card.TFrame", background=card_bg, relief="flat")
        style.configure("TLabel", background=card_bg, foreground=text_light, font=("Segoe UI", 10))
        style.configure("Header.TLabel", background=bg_dark, foreground="#ffffff", font=("Segoe UI", 16, "bold"))
        style.configure("SubHeader.TLabel", background=bg_dark, foreground=text_muted, font=("Segoe UI", 9))
        style.configure("CategoryTitle.TLabel", background=card_bg, foreground="#ffffff", font=("Segoe UI", 10, "bold"))
        style.configure("CategorySub.TLabel", background=card_bg, foreground=text_muted, font=("Segoe UI", 8))
        style.configure("QuotaActive.TLabel", background=card_bg, foreground=accent_green, font=("Segoe UI", 10, "bold"))
        style.configure("QuotaZero.TLabel", background=card_bg, foreground="#71717a", font=("Segoe UI", 10))
        style.configure("Status.TLabel", background=card_bg, foreground="#38bdf8", font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background=card_bg, foreground=text_light, font=("Segoe UI", 9))

        # Horizontal Scales
        style.configure("Horizontal.TScale", background=card_bg, troughcolor="#27272a")

        # Buttons
        style.configure("Action.TButton", font=("Segoe UI", 11, "bold"), background=accent_green, foreground="#ffffff")
        style.map("Action.TButton", background=[("active", "#059669"), ("disabled", "#3f3f46")])

        style.configure("Secondary.TButton", font=("Segoe UI", 9), background="#27272a", foreground=text_light)
        style.map("Secondary.TButton", background=[("active", "#3f3f46")])

        style.configure("Preset.TButton", font=("Segoe UI", 8), background="#27272a", foreground="#d4d4d8")
        style.map("Preset.TButton", background=[("active", "#3f3f46")])

        style.configure("Pink.TButton", font=("Segoe UI", 10, "bold"), background="#ec4899", foreground="#ffffff")
        style.map("Pink.TButton", background=[("active", "#db2777")])

        style.configure("Blue.TButton", font=("Segoe UI", 10, "bold"), background="#3b82f6", foreground="#ffffff")
        style.map("Blue.TButton", background=[("active", "#2563eb")])

    def _build_ui(self):
        # Top Header Banner
        header_frame = ttk.Frame(self.root, padding="16 12 16 8")
        header_frame.pack(fill="x")

        ttk.Label(header_frame, text="🎮 ITGmania Daily Rotation Manager", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            header_frame,
            text="Customize per-category quotas and online search depth, then pull fresh trending DDR charts from Zenius-I-vanisher.",
            style="SubHeader.TLabel"
        ).pack(anchor="w", pady=(2, 0))

        # Main Layout: 2 Columns
        content_frame = ttk.Frame(self.root, padding="16 4 16 6")
        content_frame.pack(fill="both", expand=False)
        content_frame.columnconfigure(0, weight=3)
        content_frame.columnconfigure(1, weight=2)

        # ----------------------------------------------------
        # Left Column: Category Song Quotas
        # ----------------------------------------------------
        quotas_card = ttk.Frame(content_frame, style="Card.TFrame", padding="14")
        quotas_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=4)

        ttk.Label(quotas_card, text="Category Song Quotas", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Label(quotas_card, text="Adjust how many songs to pull from each musical category (0 to 10):", style="CategorySub.TLabel").pack(anchor="w", pady=(0, 10))

        self.quota_vars = {}
        self.quota_scales = {}
        self.quota_labels = {}

        for key, title, desc in GENRE_INFO:
            item_frame = ttk.Frame(quotas_card, style="Card.TFrame")
            item_frame.pack(fill="x", pady=4)

            # Titles row
            title_row = ttk.Frame(item_frame, style="Card.TFrame")
            title_row.pack(fill="x")
            ttk.Label(title_row, text=title, style="CategoryTitle.TLabel").pack(side="left")
            badge = ttk.Label(title_row, text="", width=11, anchor="e")
            badge.pack(side="right")
            self.quota_labels[key] = badge

            ttk.Label(item_frame, text=desc, style="CategorySub.TLabel").pack(anchor="w", pady=(1, 3))

            # Slider row
            slider_row = ttk.Frame(item_frame, style="Card.TFrame")
            slider_row.pack(fill="x", pady=(0, 2))

            init_val = self.quotas.get(key, 3)
            var = tk.IntVar(value=init_val)
            self.quota_vars[key] = var

            scale = ttk.Scale(
                slider_row,
                from_=0,
                to=10,
                value=init_val,
                command=lambda val, g=key: self._on_quota_slider_move(g, val)
            )
            scale.pack(fill="x", expand=True)
            self.quota_scales[key] = scale

        # Presets Bar
        ttk.Separator(quotas_card).pack(fill="x", pady=(8, 6))
        presets_label = ttk.Label(quotas_card, text="Quick Quota Presets:", style="CategorySub.TLabel")
        presets_label.pack(anchor="w", pady=(0, 4))

        presets_frame = ttk.Frame(quotas_card, style="Card.TFrame")
        presets_frame.pack(fill="x")

        ttk.Button(presets_frame, text="Balanced (3 ea)", style="Preset.TButton", command=self._preset_balanced).pack(side="left", padx=(0, 4))
        ttk.Button(presets_frame, text="EDM / Rhythm", style="Preset.TButton", command=self._preset_edm).pack(side="left", padx=(0, 4))
        ttk.Button(presets_frame, text="Anime / Rock", style="Preset.TButton", command=self._preset_anime_rock).pack(side="left", padx=(0, 4))
        ttk.Button(presets_frame, text="Remix Focus", style="Preset.TButton", command=self._preset_remixes).pack(side="left", padx=(0, 4))
        ttk.Button(presets_frame, text="All 5 (25)", style="Preset.TButton", command=self._preset_all_5).pack(side="left", padx=(0, 4))
        ttk.Button(presets_frame, text="Clear (0)", style="Preset.TButton", command=self._preset_clear).pack(side="left")

        # ----------------------------------------------------
        # Right Column: Search Depth & Rotation Options
        # ----------------------------------------------------
        options_card = ttk.Frame(content_frame, style="Card.TFrame", padding="14")
        options_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=4)

        ttk.Label(options_card, text="Search Depth & Options", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 4))

        # Search Depth Slider
        search_box = ttk.Frame(options_card, style="Card.TFrame")
        search_box.pack(fill="x", pady=(4, 8))

        search_head = ttk.Frame(search_box, style="Card.TFrame")
        search_head.pack(fill="x")
        ttk.Label(search_head, text="Total Candidate Search Pool:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.search_val_label = ttk.Label(search_head, text="", style="QuotaActive.TLabel")
        self.search_val_label.pack(side="right")

        self.search_var = tk.IntVar(value=self.search_depth)
        self.search_scale = ttk.Scale(
            search_box,
            from_=15,
            to=100,
            value=self.search_depth,
            command=self._on_search_slider_move
        )
        self.search_scale.pack(fill="x", pady=(4, 2))

        self.search_sub_label = ttk.Label(search_box, text="", style="CategorySub.TLabel", wraplength=270)
        self.search_sub_label.pack(anchor="w")

        # Specific Artist / Tag Focus Dropdown (Zero-typo curated picker)
        ttk.Separator(options_card).pack(fill="x", pady=6)
        focus_box = ttk.Frame(options_card, style="Card.TFrame")
        focus_box.pack(fill="x", pady=2)

        ttk.Label(focus_box, text="Specific Focus Filter (Optional):", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        mode_labels = ["All Categories (Default)", "Specific Artist", "Specific Tag / Subgenre"]
        init_mode_label = (
            "Specific Artist" if self.init_focus_mode == "artist"
            else ("Specific Tag / Subgenre" if self.init_focus_mode == "tag" else "All Categories (Default)")
        )
        self.focus_mode_var = tk.StringVar(value=init_mode_label)
        self.focus_mode_combo = ttk.Combobox(
            focus_box, textvariable=self.focus_mode_var, values=mode_labels, state="readonly"
        )
        self.focus_mode_combo.pack(fill="x", pady=(3, 4))
        self.focus_mode_combo.bind("<<ComboboxSelected>>", self._on_focus_mode_change)

        self.focus_val_var = tk.StringVar(value=self.init_focus_value)
        self.focus_val_combo = ttk.Combobox(
            focus_box, textvariable=self.focus_val_var, values=[], state="disabled"
        )
        self.focus_val_combo.pack(fill="x", pady=(0, 2))
        self._sync_focus_dropdown_values(preserve_current=True)

        # Rotation Summary Box
        ttk.Separator(options_card).pack(fill="x", pady=8)
        summary_frame = ttk.Frame(options_card, style="Card.TFrame")
        summary_frame.pack(fill="x", pady=2)

        ttk.Label(summary_frame, text="Planned Rotation:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.summary_total_label = ttk.Label(summary_frame, text="", font=("Segoe UI", 14, "bold"), foreground="#10b981")
        self.summary_total_label.pack(anchor="w", pady=(2, 2))

        self.summary_active_label = ttk.Label(summary_frame, text="", style="CategorySub.TLabel")
        self.summary_active_label.pack(anchor="w")

        # Checkboxes
        ttk.Separator(options_card).pack(fill="x", pady=8)
        self.force_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_card, text="Force Re-download (ignore today's cache)", variable=self.force_var).pack(anchor="w", pady=2)

        self.launch_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_card, text="Launch ITGmania when finished", variable=self.launch_var).pack(anchor="w", pady=2)

        # Pack Status info
        ttk.Separator(options_card).pack(fill="x", pady=8)
        self.status_label = ttk.Label(options_card, text="Loading status...", style="Status.TLabel", wraplength=270)
        self.status_label.pack(anchor="w")

        # ----------------------------------------------------
        # Action Buttons Row
        # ----------------------------------------------------
        actions_frame = ttk.Frame(self.root, padding="16 4 16 6")
        actions_frame.pack(fill="x")

        self.btn_trigger = ttk.Button(actions_frame, text="🔄 Trigger Rotation Now", style="Action.TButton", command=self._start_rotation)
        self.btn_trigger.pack(side="left", padx=(0, 8), ipadx=8, ipady=4)

        self.btn_sync = ttk.Button(actions_frame, text="⭐ Sync Favorites", style="Pink.TButton", command=self._start_fav_sync)
        self.btn_sync.pack(side="left", padx=(0, 8), ipady=4)

        self.btn_launch = ttk.Button(actions_frame, text="🎮 Launch Game", style="Blue.TButton", command=self._launch_game)
        self.btn_launch.pack(side="left", padx=(0, 8), ipady=4)

        self.btn_folder = ttk.Button(actions_frame, text="📂 Open Folder", style="Secondary.TButton", command=self._open_songs_folder)
        self.btn_folder.pack(side="right", ipady=4)

        # Progress bar (determinate 0-100%)
        self.progress_label = ttk.Label(self.root, text="Ready", style="SubHeader.TLabel")
        self.progress_label.pack(anchor="w", padx=16, pady=(2, 0))
        self.progress_bar = ttk.Progressbar(self.root, mode="determinate", maximum=100, value=0)
        self.progress_bar.pack(fill="x", padx=16, pady=(2, 4))

        # Bottom: Activity Log Terminal
        log_frame = ttk.Frame(self.root, padding="16 0 16 12")
        log_frame.pack(fill="both", expand=True)

        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            bg="#09090b",
            fg="#e4e4e7",
            insertbackground="#ffffff",
            font=("Consolas", 9),
            relief="flat",
            wrap="word",
            height=9
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_config("success", foreground="#10b981")
        self.log_text.tag_config("info", foreground="#38bdf8")
        self.log_text.tag_config("warn", foreground="#f59e0b")
        self.log_text.tag_config("error", foreground="#ef4444")
        self.log_text.tag_config("bold", font=("Consolas", 9, "bold"))

        self._log("Ready. Adjust category sliders and candidate search pool, then click 'Trigger Rotation Now'.", "info")

    # ----------------------------------------------------
    # Slider & Preset Handlers
    # ----------------------------------------------------
    def _on_focus_mode_change(self, _event=None):
        self._sync_focus_dropdown_values(preserve_current=False)
        self._update_totals()

    def _sync_focus_dropdown_values(self, preserve_current=False):
        mode_str = self.focus_mode_var.get()
        if mode_str == "Specific Artist":
            vals = self.focus_artists
            self.focus_val_combo.config(values=vals, state="readonly")
            if not preserve_current or self.focus_val_var.get() not in vals:
                self.focus_val_var.set(vals[0] if vals else "")
        elif mode_str == "Specific Tag / Subgenre":
            vals = self.focus_tags
            self.focus_val_combo.config(values=vals, state="readonly")
            if not preserve_current or self.focus_val_var.get() not in vals:
                self.focus_val_var.set(vals[0] if vals else "")
        else:
            self.focus_val_combo.config(values=[], state="disabled")
            self.focus_val_var.set("")

    def _get_focus_params(self):
        mode_str = self.focus_mode_var.get()
        if mode_str == "Specific Artist":
            return "artist", self.focus_val_var.get().strip()
        elif mode_str == "Specific Tag / Subgenre":
            return "tag", self.focus_val_var.get().strip()
        return "none", ""

    def _on_quota_slider_move(self, genre, val):
        ival = int(round(float(val)))
        self.quota_vars[genre].set(ival)
        self._update_genre_badge(genre, ival)
        self._update_totals()

    def _on_search_slider_move(self, val):
        ival = int(round(float(val)))
        self.search_var.set(ival)
        self._update_search_display(ival)

    def _update_genre_badge(self, genre, count):
        badge = self.quota_labels.get(genre)
        if not badge:
            return
        if count > 0:
            badge.config(text=f"{count} {'song' if count == 1 else 'songs'}", style="QuotaActive.TLabel")
        else:
            badge.config(text="0 (OFF)", style="QuotaZero.TLabel")

    def _update_search_display(self, search_count):
        self.search_val_label.config(text=f"{search_count} candidates")
        active_count = sum(1 for v in self.quota_vars.values() if v.get() > 0)
        if active_count > 0:
            per_cat = round(search_count / active_count)
            self.search_sub_label.config(
                text=f"~{per_cat} candidates scraped per active category ({active_count} active) before multi-difficulty verification."
            )
        else:
            self.search_sub_label.config(text="Select at least 1 category to search.")

    def _update_totals(self):
        total_songs = sum(v.get() for v in self.quota_vars.values())
        active_categories = sum(1 for v in self.quota_vars.values() if v.get() > 0)
        self.summary_total_label.config(text=f"{total_songs} Total Songs")
        self.summary_active_label.config(text=f"Across {active_categories} active categories (Search Pool: {self.search_var.get()})")
        self._update_search_display(self.search_var.get())

    def _update_all_displays(self):
        for g, var in self.quota_vars.items():
            self._update_genre_badge(g, var.get())
        self._update_search_display(self.search_var.get())
        self._update_totals()

    def _apply_preset(self, quotas_map):
        for g, count in quotas_map.items():
            if g in self.quota_vars:
                self.quota_vars[g].set(count)
                self.quota_scales[g].set(count)
                self._update_genre_badge(g, count)
        self._update_totals()

    def _preset_balanced(self):
        self._apply_preset({"Rhythm Game": 3, "Electronic": 3, "Subject & Anime Themes": 3, "Rock & Alternative": 3, "Remixes": 3})

    def _preset_edm(self):
        self._apply_preset({"Rhythm Game": 5, "Electronic": 5, "Subject & Anime Themes": 1, "Rock & Alternative": 1, "Remixes": 3})

    def _preset_anime_rock(self):
        self._apply_preset({"Rhythm Game": 1, "Electronic": 1, "Subject & Anime Themes": 6, "Rock & Alternative": 5, "Remixes": 2})

    def _preset_remixes(self):
        self._apply_preset({"Rhythm Game": 2, "Electronic": 2, "Subject & Anime Themes": 2, "Rock & Alternative": 2, "Remixes": 7})

    def _preset_all_5(self):
        self._apply_preset({"Rhythm Game": 5, "Electronic": 5, "Subject & Anime Themes": 5, "Rock & Alternative": 5, "Remixes": 5})

    def _preset_clear(self):
        self._apply_preset({"Rhythm Game": 0, "Electronic": 0, "Subject & Anime Themes": 0, "Rock & Alternative": 0, "Remixes": 0})

    # ----------------------------------------------------
    # Rotation & Sync Operations
    # ----------------------------------------------------
    def _refresh_pack_status(self):
        rot_count = 0
        if engine.ROTATION_PACK.exists():
            rot_count = sum(1 for d in engine.ROTATION_PACK.iterdir() if d.is_dir())

        fav_count = 0
        if engine.FAVORITES_PACK.exists():
            fav_count = sum(1 for d in engine.FAVORITES_PACK.iterdir() if d.is_dir())

        self.status_label.config(text=f"Rotation Pack: {rot_count} songs\nFavorites Pack: {fav_count} songs protected")

    def _log(self, text, tag=None):
        self.log_text.configure(state="normal")
        if tag:
            self.log_text.insert("end", text + "\n", tag)
        else:
            if "✓" in text or "Successfully" in text:
                self.log_text.insert("end", text + "\n", "success")
            elif "Error" in text or "Exception" in text or "failed" in text:
                self.log_text.insert("end", text + "\n", "error")
            elif "[" in text and "]" in text:
                self.log_text.insert("end", text + "\n", "info")
            else:
                self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _process_queue(self):
        try:
            while True:
                item = self.msg_queue.get_nowait()
                if item[0] == "log":
                    self._log(item[1], item[2] if len(item) > 2 else None)
                elif item[0] == "progress":
                    self.progress_bar["value"] = item[1]
                    self.progress_label.config(text=f"{item[1]}% — {item[2]}")
                elif item[0] == "done":
                    self._on_rotation_complete(item[1])
                elif item[0] == "fav_done":
                    self._on_fav_complete()
        except queue.Empty:
            pass
        self.root.after(100, self._process_queue)

    def _set_ui_busy(self, busy):
        self.is_running = busy
        state = "disabled" if busy else "normal"
        self.btn_trigger.config(state=state)
        self.btn_sync.config(state=state)
        for s in self.quota_scales.values():
            s.config(state=state)
        self.search_scale.config(state=state)
        if busy:
            self.progress_bar["value"] = 2
        else:
            self.progress_bar["value"] = 0
            self.progress_label.config(text="Ready")

    def _start_rotation(self):
        if self.is_running:
            return

        quotas = {g: var.get() for g, var in self.quota_vars.items()}
        focus_mode, focus_value = self._get_focus_params()
        total_songs = sum(quotas.values())
        if total_songs <= 0 and focus_mode == "none":
            messagebox.showwarning("No Songs Selected", "Please select at least 1 song in at least one category (or choose a Focus Artist/Tag).")
            return
        if total_songs <= 0 and focus_mode != "none":
            total_songs = 15

        search_pool = self.search_var.get()
        force = self.force_var.get()
        launch_after = self.launch_var.get()

        focus_desc = f"{focus_mode.upper()}: {focus_value}" if focus_mode != "none" and focus_value else "All Categories"
        self._set_ui_busy(True)
        self._log(
            f"\n{'='*60}\n[Trigger] Starting rotation: {total_songs} songs | Focus: {focus_desc}\n"
            f"[Config] Search pool: {search_pool} candidates | Force re-download: {force}\n{'='*60}",
            "bold"
        )

        threading.Thread(
            target=self._worker_rotation,
            args=(quotas, search_pool, force, launch_after, focus_mode, focus_value),
            daemon=True
        ).start()

    def _worker_rotation(self, quotas, search_pool, force, launch_after, focus_mode, focus_value):
        def log_cb(msg):
            self.msg_queue.put(("log", msg))
        def progress_cb(pct, label):
            self.msg_queue.put(("progress", pct, label))

        try:
            state = engine.load_state()
            fav_paths, fav_names = engine.get_favorited_song_names()
            success = engine.update_daily_rotation(
                state=state,
                fav_names=fav_names,
                force=force,
                category_quotas=quotas,
                total_search_candidates=search_pool,
                log_cb=log_cb,
                progress_cb=progress_cb,
                focus_mode=focus_mode,
                focus_value=focus_value
            )
            # Sync favorites
            engine.sync_favorites(fav_paths, fav_names, log_cb=log_cb)
            self.msg_queue.put(("done", (success, launch_after)))
        except Exception as e:
            self.msg_queue.put(("log", f"Error during rotation: {e}", "error"))
            self.msg_queue.put(("done", (False, False)))

    def _on_rotation_complete(self, result):
        success, launch_after = result
        self._set_ui_busy(False)
        self._refresh_pack_status()
        self._log("[Complete] Daily Rotation updated successfully!", "success")

        if launch_after and success:
            self._launch_game()

    def _start_fav_sync(self):
        if self.is_running:
            return
        self._set_ui_busy(True)
        self._log("\n[Favorites] Syncing favorited songs from your profile...", "info")
        threading.Thread(target=self._worker_fav_sync, daemon=True).start()

    def _worker_fav_sync(self):
        def log_cb(msg):
            self.msg_queue.put(("log", msg))

        try:
            fav_paths, fav_names = engine.get_favorited_song_names()
            engine.sync_favorites(fav_paths, fav_names, log_cb=log_cb)
            self.msg_queue.put(("log", f"[Favorites] Sync complete ({len(fav_names)} active favorites).", "success"))
        except Exception as e:
            self.msg_queue.put(("log", f"[Favorites] Error syncing: {e}", "error"))
        self.msg_queue.put(("fav_done",))

    def _on_fav_complete(self):
        self._set_ui_busy(False)
        self._refresh_pack_status()

    def _launch_game(self):
        if engine.EXE_PATH.exists():
            self._log(f"[Game] Starting ITGmania: {engine.EXE_PATH}", "info")
            proc = subprocess.Popen([str(engine.EXE_PATH)], cwd=str(engine.PROGRAM_DIR))
            threading.Thread(target=self._watch_favorites, args=(proc,), daemon=True).start()
        else:
            messagebox.showerror("Error", f"ITGmania executable not found at:\n{engine.EXE_PATH}")

    def _watch_favorites(self, proc):
        engine.watch_favorites_while_running(proc=proc)
        self.msg_queue.put(("fav_done",))

    def _open_songs_folder(self):
        if engine.ROTATION_PACK.exists():
            os.startfile(str(engine.ROTATION_PACK))
        else:
            os.startfile(str(engine.SONGS_DIR))

def main():
    root = tk.Tk()
    app = RotationManagerApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
