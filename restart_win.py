import json
import math
import os
import re
import socket
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

# ============================================================
# KONFIGURASI KITA
# ============================================================

DB_DEFAULTS = {
    "host": "",
    "port": 3306,
    "user": "",
    "password": "",
    "database": "",
}

TIPE_OPTIONS = {
    "DPD": "STANDARD",
    "DCP": "P_MAP",
    "REOPEN DPD": "REOPEN",
}
TIPE_LABELS = {v: k for k, v in TIPE_OPTIONS.items()}

DB_TIMEOUT = 5
CLIENT_PORT = 5005
SOCKET_TIMEOUT = 2
CONFIRM_BEFORE_SEND = False

# ============================================================
# DESIGN SYSTEM (Windows 11 Fluent Dark Slate)
# ============================================================
BG = "#0B111A"
SURFACE = "#131C2B"
CARD_BG = "#1B283C"
CARD_HOVER = "#243550"
BORDER = "#2B3F5E"
WHITE = "#F3F7FC"
MUTED = "#94A8C0"
BLUE = "#2B88D8"
BLUE_HOVER = "#206FB3"
GREEN = "#10A37F"
GREEN_HOVER = "#0D8768"
ORANGE = "#E67E22"
ORANGE_HOVER = "#C96A17"
RED = "#E04F5F"
RED_HOVER = "#C43B4B"
WARN_BG = "#33290A"
WARN_BORDER = "#F5C542"
WARN_FG = "#FFE58F"

SECTIONS = [
    ("RESTART", "STANDARD", lambda z: "RUN_MACRO", lambda z: "Zona " + z, BLUE, BLUE_HOVER),
    ("DCP", "P_MAP", lambda z: "RESTART_DCP_" + z, lambda z: "DCP " + z, GREEN, GREEN_HOVER),
    ("REOPEN DPD", "REOPEN", lambda z: "RESTART_PROGRAM", lambda z: "Zona " + z, ORANGE, ORANGE_HOVER),
]


def get_app_dir():
    """Mendapatkan direktori tempat script atau .exe berada (Portabel)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(relative_path):
    """Mendapatkan path asset (seperti icon2.ico) baik saat mode script maupun PyInstaller."""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(get_app_dir(), relative_path)


# ============================================================
# FUNGSI DATABASE & FORMAT DATA
# ============================================================

def zona_sort_key(z):
    return (0, int(z)) if str(z).isdigit() else (1, str(z))


def group_and_sort_rows(rows):
    data = {}
    for zona, tipe, ip in rows:
        if ip and zona and tipe:
            data.setdefault(tipe, []).append((str(zona).strip(), str(ip).strip()))

    for tipe in data:
        data[tipe].sort(key=lambda r: zona_sort_key(r[0]))

    return data


def fetch_zones_from_db(cfg):
    import pymysql

    conn = pymysql.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        connect_timeout=DB_TIMEOUT,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT zona, tipe, ip_target FROM tbl_restart")
            rows = cur.fetchall()
    finally:
        conn.close()

    return group_and_sort_rows(rows)


# ============================================================
# SOCKET CLIENT
# ============================================================

def send_command(ip, command):
    try:
        with socket.create_connection((ip, CLIENT_PORT), timeout=SOCKET_TIMEOUT) as s:
            s.sendall(command.encode("utf-8"))
            s.settimeout(SOCKET_TIMEOUT)
            try:
                resp = s.recv(1024).decode(errors="ignore").strip()
            except socket.timeout:
                resp = ""

        if "OK" in resp:
            return True, "Perintah berhasil dijalankan."
        if "BUSY" in resp:
            return False, "BENTROK: Target sedang menjalankan perintah user lain. Tunggu beberapa detik."
        return False, "Respons client: " + (resp or "Tidak ada respons")

    except Exception as e:
        return False, "Gagal koneksi ke {}: {}".format(ip, e)


# ============================================================
# APLIKASI WINDOWS (TKINTER)
# ============================================================

class RestartWinApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Restart DPD & DCP Control Center")
        self.root.geometry("640x700")
        self.root.minsize(480, 480)
        self.root.configure(bg=BG)

        self.set_window_icon(self.root)

        self.data = {}
        self.current_tab = 0
        self.busy = False
        self.settings_win = None
        self._resize_job = None

        app_dir = get_app_dir()
        self.cache_file = os.path.join(app_dir, "zones_cache.json")
        self.config_file = os.path.join(app_dir, "db_config.json")
        self.manual_file = os.path.join(app_dir, "manual_zones.json")
        self.mode_file = os.path.join(app_dir, "source_mode.json")

        self.source_mode = self.read_source_mode()
        self.db_config = self.read_db_config()
        self.manual_zones = self.read_manual_zones()

        self.setup_styles()
        self.build_ui()

        self.root.update_idletasks()
        self.root.after(200, self.load_zones)

    def set_window_icon(self, win):
        ico_path = get_resource_path("icon2.ico")
        if os.path.exists(ico_path):
            try:
                win.iconbitmap(ico_path)
            except Exception:
                pass

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=CARD_BG, background=BLUE, foreground=WHITE)

    # --------------------------------------------------------
    # KOMPONEN UI
    # --------------------------------------------------------

    def make_button(self, parent, text, bg, hover, command, padx=12, pady=6, font_size=8):
        btn = tk.Button(
            parent, text=text, font=("Segoe UI", font_size, "bold"),
            bg=bg, fg=WHITE, activebackground=hover, activeforeground=WHITE,
            bd=0, relief="flat", padx=padx, pady=pady, cursor="hand2",
            takefocus=0, command=command
        )
        btn.bind("<Enter>", lambda e: btn.config(bg=hover))
        btn.bind("<Leave>", lambda e: btn.config(bg=bg))
        return btn

    def build_ui(self):
        # 1. HEADER RINGKAS (MODERN BAR)
        header = tk.Frame(self.root, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        header.pack(fill="x", padx=10, pady=(10, 4))

        tk.Frame(header, bg=BLUE, width=4).pack(side="left", fill="y")
        h_inner = tk.Frame(header, bg=SURFACE, padx=10, pady=7)
        h_inner.pack(side="left", fill="both", expand=True)

        title_box = tk.Frame(h_inner, bg=SURFACE)
        title_box.pack(side="left")
        tk.Label(
            title_box, text="RESTART DPD & DCP", font=("Segoe UI", 13, "bold"),
            bg=SURFACE, fg=WHITE, anchor="w"
        ).pack(anchor="w")

        self.conn_badge = tk.Label(
            h_inner, text="READY", font=("Segoe UI", 8, "bold"),
            bg=CARD_BG, fg=GREEN, padx=8, pady=3
        )
        self.conn_badge.pack(side="left", padx=(10, 0))

        self.make_button(h_inner, "REFRESH", BLUE, BLUE_HOVER, self.load_zones, padx=12, pady=5).pack(side="right", padx=(6, 0))
        self.make_button(h_inner, "SETTING", CARD_BG, CARD_HOVER, self.open_settings, padx=12, pady=5).pack(side="right")

        # 2. QUICK COMMAND COMPACT
        quick_card = tk.Frame(self.root, bg=SURFACE, padx=10, pady=8, highlightbackground=BORDER, highlightthickness=1)
        quick_card.pack(fill="x", padx=10, pady=4)

        q_row = tk.Frame(quick_card, bg=SURFACE)
        q_row.pack(fill="x")

        tk.Label(
            q_row, text="QUICK CMD", font=("Segoe UI", 8, "bold"),
            bg=SURFACE, fg=MUTED
        ).pack(side="left", padx=(0, 8))

        self.quick_var = tk.StringVar()
        self.quick_entry = tk.Entry(
            q_row, textvariable=self.quick_var, font=("Consolas", 12, "bold"),
            bg=CARD_BG, fg=WHITE, insertbackground=WHITE, bd=0, relief="flat",
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=GREEN
        )
        self.quick_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.quick_entry.bind("<Return>", lambda e: self.process_quick_input())
        self.quick_entry.bind("<KP_Enter>", lambda e: self.process_quick_input())

        tk.Label(
            q_row, text="ENTER \u21b5", font=("Consolas", 8, "bold"),
            bg=BORDER, fg=WHITE, padx=8, pady=6
        ).pack(side="left", padx=(6, 0))

        legend = tk.Frame(quick_card, bg=SURFACE)
        legend.pack(fill="x", pady=(6, 0))
        for text, color in (
            ("1 / zona 1 = RESTART", BLUE),
            ("C1 / czona 1 = REOPEN", ORANGE),
            ("P1 / pzona 1 = DCP", GREEN),
        ):
            tk.Label(
                legend, text=text, font=("Segoe UI", 7, "bold"),
                bg=color, fg=WHITE, padx=7, pady=2
            ).pack(side="left", padx=(0, 5))

        # 3. PERINGATAN RINGKAS
        warn = tk.Frame(self.root, bg=WARN_BG, highlightbackground=WARN_BORDER, highlightthickness=1)
        warn.pack(fill="x", padx=10, pady=4)
        tk.Frame(warn, bg=WARN_BORDER, width=4).pack(side="left", fill="y")
        warn_lbl = tk.Label(
            warn,
            text="\u26a0 JIKA GAGAL: sedang Restart, jangan restart lagi atau ketik C1 (cukup sekali).",
            font=("Segoe UI", 8, "bold"), bg=WARN_BG, fg=WARN_FG,
            justify="left", anchor="w", wraplength=540, padx=8, pady=4
        )
        warn_lbl.pack(side="left", fill="x", expand=True)
        warn.bind("<Configure>", lambda e: warn_lbl.config(wraplength=max(200, e.width - 36)))

        # 4. TAB NAVIGASI
        tab_frame = tk.Frame(self.root, bg=BG)
        tab_frame.pack(fill="x", padx=10, pady=(4, 2))

        self.tab_buttons = []
        for idx, sec in enumerate(SECTIONS):
            btn = tk.Button(
                tab_frame, text=sec[0], font=("Segoe UI", 9, "bold"),
                bg=sec[4] if idx == 0 else SURFACE,
                fg=WHITE if idx == 0 else MUTED,
                activebackground=sec[4], activeforeground=WHITE,
                bd=0, relief="flat", pady=7, cursor="hand2", takefocus=0,
                command=lambda i=idx: self.select_tab(i)
            )
            btn.pack(side="left", fill="x", expand=True, padx=(0 if idx == 0 else 4, 0))
            btn.bind("<Enter>", lambda e, i=idx, b=btn: b.config(bg=CARD_HOVER) if i != self.current_tab else None)
            btn.bind("<Leave>", lambda e, i=idx, b=btn: b.config(bg=SURFACE) if i != self.current_tab else None)
            self.tab_buttons.append(btn)

        # 5. STATUS BAR BAWAH
        activity = tk.Frame(self.root, bg=SURFACE, padx=10, pady=6, highlightbackground=BORDER, highlightthickness=1)
        activity.pack(side="bottom", fill="x", padx=10, pady=(4, 10))

        self.status_label = tk.Label(
            activity, text="Menunggu data zona...", font=("Consolas", 8),
            bg=SURFACE, fg=WHITE, anchor="w"
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.conn_label = tk.Label(
            activity, text="READY", font=("Segoe UI", 8, "bold"),
            bg=SURFACE, fg=GREEN
        )
        self.conn_label.pack(side="right", padx=(8, 0))

        # 6. AREA KONTEN (NO-SCROLL FIT GRID)
        self.grid_container = tk.Frame(self.root, bg=BG)
        self.grid_container.pack(fill="both", expand=True, padx=10, pady=4)
        self.grid_container.bind("<Configure>", self._on_grid_resize)

        # 7. FOKUS OTOMATIS KE QUICK COMMAND
        self.root.bind("<FocusIn>", self._on_root_focus)
        self.root.bind_all("<ButtonRelease-1>", self._on_any_click, add="+")
        self.root.after(100, self.focus_quick)

    def _on_grid_resize(self, event):
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(120, self.render)

    # --------------------------------------------------------
    # FOKUS OTOMATIS
    # --------------------------------------------------------

    def focus_quick(self):
        try:
            if self.settings_win is not None and self.settings_win.winfo_exists():
                return
            self.quick_entry.focus_set()
            self.quick_entry.icursor(tk.END)
        except tk.TclError:
            pass

    def _on_root_focus(self, event):
        if event.widget is self.root:
            self.focus_quick()

    def _on_any_click(self, event):
        try:
            if event.widget.winfo_toplevel() is self.root and event.widget is not self.quick_entry:
                self.root.after(20, self.focus_quick)
        except Exception:
            pass

    # --------------------------------------------------------
    # LOGIKA QUICK INPUT (ZONA, CZONA, PZONA)
    # --------------------------------------------------------

    def process_quick_input(self):
        raw = self.quick_var.get().strip()
        if not raw:
            return

        match = re.match(r"^(czona|pzona|zona|c|p|z)?\s*([a-zA-Z0-9_-]+)$", raw, re.IGNORECASE)
        if not match:
            self.set_status("[ERROR] Format input tidak valid: '{}'".format(raw))
            return

        prefix = (match.group(1) or "").lower()
        zona_val = match.group(2).strip()

        if prefix in ("c", "czona"):
            target_tipe = "REOPEN"
            tab_idx = 2
        elif prefix in ("p", "pzona"):
            target_tipe = "P_MAP"
            tab_idx = 1
        else:
            target_tipe = "STANDARD"
            tab_idx = 0

        self.select_tab(tab_idx)

        items = self.data.get(target_tipe, [])
        found_ip = None
        for z, ip in items:
            if z.lower() == zona_val.lower():
                found_ip = ip
                zona_val = z
                break

        if not found_ip:
            tipe_name = TIPE_LABELS.get(target_tipe, target_tipe)
            msg = "Zona '{}' tidak ditemukan pada kategori {}.".format(zona_val, tipe_name)
            self.set_status("[GAGAL] " + msg)
            messagebox.showwarning("Zona Tidak Ditemukan", msg)
            self.focus_quick()
            return

        _, _, cmd_fn, label_fn, _, _ = SECTIONS[tab_idx]
        self.quick_var.set("")
        self.on_card(label_fn(zona_val), found_ip, cmd_fn(zona_val))

    # --------------------------------------------------------
    # PENYIMPANAN KONFIGURASI
    # --------------------------------------------------------

    def read_source_mode(self):
        try:
            with open(self.mode_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("mode") in ("db", "manual"):
                return data["mode"]
        except Exception:
            pass
        return "db"

    def save_source_mode(self, mode):
        with open(self.mode_file, "w", encoding="utf-8") as f:
            json.dump({"mode": mode}, f, indent=2)
        self.source_mode = mode

    def read_db_config(self):
        try:
            with open(self.config_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("host") and cfg.get("user") and cfg.get("database"):
                return cfg
        except Exception:
            pass
        return None

    def save_db_config(self, cfg):
        with open(self.config_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        self.db_config = cfg

    def read_manual_zones(self):
        try:
            with open(self.manual_file, "r", encoding="utf-8") as f:
                rows = json.load(f)
            if isinstance(rows, list):
                return rows
        except Exception:
            pass
        return []

    def save_manual_zones(self, rows):
        with open(self.manual_file, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        self.manual_zones = rows

    # --------------------------------------------------------
    # DIALOG PENGATURAN + EXPORT / IMPORT
    # --------------------------------------------------------

    def open_settings(self, first_time=False):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.withdraw()

        win.title("Pengaturan Sumber Zona")
        win.minsize(460, 540)
        win.configure(bg=BG)
        win.transient(self.root)
        self.set_window_icon(win)

        def on_close():
            if first_time:
                return
            try:
                win.grab_release()
            except Exception:
                pass
            self.settings_win = None
            win.destroy()
            self.focus_quick()

        win.protocol("WM_DELETE_WINDOW", on_close)

        mode_var = tk.StringVar(value=self.source_mode)

        mode_bar = tk.Frame(win, bg=BG, pady=10, padx=12)
        mode_bar.pack(side="top", fill="x")

        act_bar = tk.Frame(win, bg=BG, pady=10, padx=12)
        act_bar.pack(side="bottom", fill="x")

        io_bar = tk.Frame(win, bg=BG, padx=12)
        io_bar.pack(side="bottom", fill="x", pady=(8, 0))

        container = tk.Frame(win, bg=SURFACE, padx=14, pady=14, highlightbackground=BORDER, highlightthickness=1)
        container.pack(side="top", fill="both", expand=True, padx=12)

        # --- FORM DATABASE ---
        db_frame = tk.Frame(container, bg=SURFACE)
        cfg = self.db_config or DB_DEFAULTS
        db_entries = {}
        for key, label, secret in [
            ("host", "Host / IP", False),
            ("port", "Port", False),
            ("user", "User", False),
            ("password", "Password", True),
            ("database", "Nama Database", False),
        ]:
            tk.Label(
                db_frame, text=label, bg=SURFACE, fg=MUTED,
                font=("Segoe UI", 9), anchor="w"
            ).pack(fill="x", pady=(4, 1))
            ent = tk.Entry(
                db_frame, bg=CARD_BG, fg=WHITE, insertbackground=WHITE,
                bd=0, font=("Segoe UI", 10), show="*" if secret else "",
                highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE
            )
            ent.insert(0, str(cfg.get(key, "")))
            ent.pack(fill="x", ipady=5)
            db_entries[key] = ent

        # --- FORM MANUAL ---
        manual_frame = tk.Frame(container, bg=SURFACE)
        temp_manual = [list(r) for r in self.manual_zones]

        in_row = tk.Frame(manual_frame, bg=SURFACE)
        in_row.pack(fill="x", pady=(0, 8))

        tk.Label(in_row, text="Zona", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w")
        tk.Label(in_row, text="Tipe", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=1, sticky="w", padx=6)
        tk.Label(in_row, text="IP Target", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=2, sticky="w")

        ent_zona = tk.Entry(in_row, bg=CARD_BG, fg=WHITE, insertbackground=WHITE, bd=0, width=9, font=("Segoe UI", 10))
        ent_zona.grid(row=1, column=0, ipady=4)

        cmb_tipe = ttk.Combobox(in_row, values=list(TIPE_OPTIONS.keys()), state="readonly", width=12)
        cmb_tipe.set("DPD")
        cmb_tipe.grid(row=1, column=1, padx=6, ipady=2)

        ent_ip = tk.Entry(in_row, bg=CARD_BG, fg=WHITE, insertbackground=WHITE, bd=0, width=17, font=("Segoe UI", 10))
        ent_ip.grid(row=1, column=2, ipady=4)

        listbox = tk.Listbox(manual_frame, bg=CARD_BG, fg=WHITE, bd=0, font=("Consolas", 9), selectbackground=BLUE)
        listbox.pack(fill="both", expand=True, pady=6)

        def refresh_listbox():
            listbox.delete(0, tk.END)
            for z, t_val, ip_addr in temp_manual:
                t_lbl = TIPE_LABELS.get(t_val, t_val)
                listbox.insert(tk.END, "Zona {:<4} | {:<10} | {}".format(z, t_lbl, ip_addr))

        def upsert_manual_entry(zona, tipe_val, ip_addr):
            for row in temp_manual:
                if row[0].lower() == zona.lower() and row[1] == tipe_val:
                    row[0] = zona
                    row[2] = ip_addr
                    return
            temp_manual.append([zona, tipe_val, ip_addr])

        def add_manual():
            z = ent_zona.get().strip()
            ip_addr = ent_ip.get().strip()
            t_val = TIPE_OPTIONS[cmb_tipe.get()]
            if not z or not ip_addr:
                messagebox.showwarning("Input Kosong", "Zona dan IP Target wajib diisi.", parent=win)
                return

            upsert_manual_entry(z, t_val, ip_addr)
            if t_val == "STANDARD":
                upsert_manual_entry(z, "REOPEN", ip_addr)

            ent_zona.delete(0, tk.END)
            refresh_listbox()

        def del_manual():
            sel = listbox.curselection()
            if sel:
                temp_manual.pop(sel[0])
                refresh_listbox()

        btn_m_row = tk.Frame(manual_frame, bg=SURFACE)
        btn_m_row.pack(fill="x", pady=(0, 6))
        tk.Button(
            btn_m_row, text="+ Tambah Zona", bg=BLUE, fg=WHITE,
            bd=0, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 8, "bold"), command=add_manual
        ).pack(side="left")
        tk.Button(
            btn_m_row, text="Hapus Terpilih", bg=RED, fg=WHITE,
            bd=0, padx=10, pady=5, cursor="hand2", font=("Segoe UI", 8, "bold"), command=del_manual
        ).pack(side="right")

        refresh_listbox()

        def switch_mode(m):
            mode_var.set(m)
            db_frame.pack_forget()
            manual_frame.pack_forget()
            if m == "db":
                btn_db.config(bg=BLUE, fg=WHITE)
                btn_man.config(bg=CARD_BG, fg=MUTED)
                db_frame.pack(fill="both", expand=True)
            else:
                btn_man.config(bg=BLUE, fg=WHITE)
                btn_db.config(bg=CARD_BG, fg=MUTED)
                manual_frame.pack(fill="both", expand=True)
            win.update_idletasks()

        btn_db = tk.Button(
            mode_bar, text="MODE DATABASE", font=("Segoe UI", 9, "bold"),
            fg=WHITE, bd=0, pady=7, cursor="hand2", command=lambda: switch_mode("db")
        )
        btn_db.pack(side="left", fill="x", expand=True, padx=(0, 4))

        btn_man = tk.Button(
            mode_bar, text="MODE MANUAL", font=("Segoe UI", 9, "bold"),
            fg=WHITE, bd=0, pady=7, cursor="hand2", command=lambda: switch_mode("manual")
        )
        btn_man.pack(side="left", fill="x", expand=True, padx=(4, 0))

        switch_mode(self.source_mode)

        def export_settings():
            file_path = filedialog.asksaveasfilename(
                parent=win,
                title="Export Pengaturan ke JSON",
                defaultextension=".json",
                initialfile="restart_dpd_settings.json",
                filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
            )
            if not file_path:
                return
            try:
                current_db = {k: v.get().strip() for k, v in db_entries.items()}
                try:
                    current_db["port"] = int(current_db["port"] or 3306)
                except ValueError:
                    current_db["port"] = 3306

                payload = {
                    "app": "RestartDPD",
                    "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "source_mode": mode_var.get(),
                    "db_config": current_db,
                    "manual_zones": temp_manual,
                }
                with open(file_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2)
                messagebox.showinfo("Export Berhasil", "Pengaturan berhasil diekspor ke:\n{}".format(file_path), parent=win)
            except Exception as e:
                messagebox.showerror("Export Gagal", "Gagal menyimpan file:\n{}".format(e), parent=win)

        def import_settings():
            file_path = filedialog.askopenfilename(
                parent=win,
                title="Import Pengaturan dari JSON",
                filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
            )
            if not file_path:
                return
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                if not isinstance(payload, dict):
                    raise ValueError("Format file JSON tidak valid.")
                imp_mode = payload.get("source_mode")
                imp_db = payload.get("db_config")
                imp_manual = payload.get("manual_zones")
                if imp_mode not in ("db", "manual") and not imp_db and not imp_manual:
                    raise ValueError("File JSON tidak berisi konfigurasi RestartDPD.")
                if isinstance(imp_db, dict):
                    for key, ent in db_entries.items():
                        ent.delete(0, tk.END)
                        ent.insert(0, str(imp_db.get(key, DB_DEFAULTS.get(key, ""))))
                if isinstance(imp_manual, list):
                    temp_manual.clear()
                    for item in imp_manual:
                        if isinstance(item, (list, tuple)) and len(item) == 3:
                            temp_manual.append([str(item[0]), str(item[1]), str(item[2])])
                    refresh_listbox()
                if imp_mode in ("db", "manual"):
                    switch_mode(imp_mode)
                messagebox.showinfo(
                    "Import Berhasil",
                    "Data konfigurasi berhasil dimuat ke form.\nKlik 'SIMPAN & TERAPKAN' untuk mengaktifkan.",
                    parent=win
                )
            except Exception as e:
                messagebox.showerror("Import Gagal", "Gagal membaca file pengaturan:\n{}".format(e), parent=win)

        tk.Button(
            io_bar, text="EXPORT SETTING (.JSON)", bg=CARD_BG, fg=WHITE,
            font=("Segoe UI", 8, "bold"), bd=0, pady=6, cursor="hand2", command=export_settings
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            io_bar, text="IMPORT SETTING (.JSON)", bg=CARD_BG, fg=WHITE,
            font=("Segoe UI", 8, "bold"), bd=0, pady=6, cursor="hand2", command=import_settings
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        def save_all():
            if mode_var.get() == "db":
                new_db = {k: v.get().strip() for k, v in db_entries.items()}
                if not (new_db["host"] and new_db["user"] and new_db["database"]):
                    messagebox.showerror("Error", "Host, User, dan Database wajib diisi.", parent=win)
                    return
                try:
                    new_db["port"] = int(new_db["port"] or 3306)
                except ValueError:
                    messagebox.showerror("Error", "Port harus berupa angka.", parent=win)
                    return
                self.save_db_config(new_db)
                self.save_source_mode("db")
            else:
                if not temp_manual:
                    messagebox.showerror("Error", "Tambahkan minimal 1 zona.", parent=win)
                    return
                self.save_manual_zones(temp_manual)
                self.save_source_mode("manual")

            try:
                win.grab_release()
            except Exception:
                pass
            self.settings_win = None
            win.destroy()
            self.load_zones()

        tk.Button(
            act_bar, text="SIMPAN & TERAPKAN", bg=GREEN, fg=WHITE,
            font=("Segoe UI", 9, "bold"), bd=0, pady=8, cursor="hand2", command=save_all
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        if not first_time:
            tk.Button(
                act_bar, text="BATAL", bg=RED, fg=WHITE,
                font=("Segoe UI", 9, "bold"), bd=0, pady=8, cursor="hand2", command=on_close
            ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.root.update_idletasks()
        win.update_idletasks()
        w, h = 480, 560
        x = self.root.winfo_rootx() + (self.root.winfo_width() // 2) - (w // 2)
        y = self.root.winfo_rooty() + (self.root.winfo_height() // 2) - (h // 2)
        win.geometry("{}x{}+{}+{}".format(w, h, max(0, x), max(0, y)))

        win.deiconify()
        win.update()
        win.lift()
        win.focus_force()
        win.grab_set()

    # --------------------------------------------------------
    # LOAD DATA ZONA
    # --------------------------------------------------------

    def load_zones(self):
        if self.busy:
            return

        if self.source_mode == "manual":
            if not self.manual_zones:
                self._set_conn_state("MANUAL KOSONG", ORANGE)
                self.set_status("Daftar zona manual kosong. Silakan isi di Setting.")
                self.open_settings(first_time=True)
                return

            self.data = group_and_sort_rows(self.manual_zones)
            self._set_conn_state("MANUAL MODE", BLUE)
            self.set_status("Konfigurasi manual dimuat ({} item).".format(len(self.manual_zones)))
            self.render()
            return

        if not self.db_config:
            self._set_conn_state("BELUM DISETTING", ORANGE)
            self.set_status("Pilih konfigurasi Database atau Manual.")
            self.open_settings(first_time=True)
            return

        self.set_status("Mengambil data dari database...")
        self._set_conn_state("LOADING", ORANGE)
        threading.Thread(target=self._load_thread, daemon=True).start()

    def _load_thread(self):
        try:
            data = fetch_zones_from_db(self.db_config)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f)
            msg = "Database berhasil dimuat."
            connected = True
        except Exception as e:
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                msg = "Database gagal. Menggunakan cache terakhir."
                connected = False
            except Exception:
                data = {}
                msg = "Database gagal: {}".format(e)
                connected = False

        self.root.after(0, lambda: self._apply_data(data, msg, connected))

    def _apply_data(self, data, msg, connected):
        self.data = data
        if connected:
            self._set_conn_state("DB CONNECTED", GREEN)
        else:
            self._set_conn_state("CACHE MODE", ORANGE)
        self.set_status(msg)
        self.render()

    def _set_conn_state(self, text, color):
        self.conn_label.config(text=text, fg=color)
        self.conn_badge.config(text=text, fg=color)

    # --------------------------------------------------------
    # RENDER AUTO-FIT GRID (SEMUA ZONA TAMPIL TANPA SCROLLING)
    # --------------------------------------------------------

    def select_tab(self, idx):
        self.current_tab = idx
        for i, btn in enumerate(self.tab_buttons):
            if i == idx:
                btn.config(bg=SECTIONS[i][4], fg=WHITE)
            else:
                btn.config(bg=SURFACE, fg=MUTED)
        self.render()
        self.focus_quick()

    def _compute_best_cols(self, count, width, height, min_w=96, min_h=44):
        """Menghitung jumlah kolom terbaik agar seluruh tombol zona muat dalam 1 layar."""
        if count <= 1:
            return 1
        max_cols_by_width = max(2, width // min_w)
        best_cols = max_cols_by_width
        for c in range(2, max_cols_by_width + 1):
            r = math.ceil(count / c)
            if r * min_h <= height:
                best_cols = c
                if c >= 3:
                    break
        # Jika masih melebihi tinggi, paksa kolom lebih banyak agar tetap tanpa scroll
        rows_needed = math.ceil(count / best_cols)
        if rows_needed * min_h > height:
            target_rows = max(1, height // min_h)
            best_cols = max(best_cols, math.ceil(count / target_rows))
        return min(count, max(2, best_cols))

    def render(self):
        for w in self.grid_container.winfo_children():
            w.destroy()

        _, tipe, cmd_fn, label_fn, color, hover_color = SECTIONS[self.current_tab]
        items = self.data.get(tipe, [])

        if not items:
            tk.Label(
                self.grid_container,
                text="DATA TIDAK DITEMUKAN\nTidak ada zona untuk kategori ini.",
                font=("Segoe UI", 10, "bold"), bg=BG, fg=MUTED, justify="center"
            ).pack(fill="both", expand=True, pady=30)
            return

        cw = max(320, self.grid_container.winfo_width())
        ch = max(220, self.grid_container.winfo_height())

        if tipe == "P_MAP":
            groups = {}
            for zona, ip in items:
                groups.setdefault(ip, []).append(zona)

            sorted_groups = sorted(groups.items())
            group_count = len(sorted_groups)

            for g_idx, (ip, zonas) in enumerate(sorted_groups):
                self.grid_container.rowconfigure(g_idx, weight=1)
                self.grid_container.columnconfigure(0, weight=1)

                card = tk.Frame(
                    self.grid_container, bg=SURFACE, padx=8, pady=5,
                    highlightbackground=BORDER, highlightthickness=1
                )
                card.grid(row=g_idx, column=0, sticky="nsew", pady=2)

                hdr = tk.Frame(card, bg=SURFACE)
                hdr.pack(fill="x", pady=(0, 3))
                tk.Label(hdr, text="IP TARGET", font=("Segoe UI", 7, "bold"), bg=SURFACE, fg=color).pack(side="left")
                tk.Label(hdr, text=ip, font=("Consolas", 8, "bold"), bg=SURFACE, fg=MUTED).pack(side="right")

                grid = tk.Frame(card, bg=SURFACE)
                grid.pack(fill="both", expand=True)

                per_group_h = max(40, (ch // max(1, group_count)) - 28)
                cols = self._compute_best_cols(len(zonas), cw - 20, per_group_h, min_w=78, min_h=30)
                rows = math.ceil(len(zonas) / cols)

                for c in range(cols):
                    grid.columnconfigure(c, weight=1, uniform="pmap_col")
                for r in range(rows):
                    grid.rowconfigure(r, weight=1)

                for idx, z in enumerate(zonas):
                    r, c = divmod(idx, cols)
                    b = tk.Button(
                        grid, text="Z " + z, font=("Segoe UI", 8, "bold"),
                        bg=color, fg=WHITE, activebackground=hover_color, activeforeground=WHITE,
                        bd=0, relief="flat", cursor="hand2", takefocus=0,
                        command=lambda zz=z, i=ip: self.on_card(label_fn(zz), i, cmd_fn(zz))
                    )
                    b.grid(row=r, column=c, sticky="nsew", padx=2, pady=2)
                    b.bind("<Enter>", lambda e, btn=b, hc=hover_color: btn.config(bg=hc))
                    b.bind("<Leave>", lambda e, btn=b, bc=color: btn.config(bg=bc))
            return

        # STANDARD & REOPEN (ALL ZONES FIT IN 1 VIEW, NO SCROLLING)
        cols = self._compute_best_cols(len(items), cw, ch, min_w=105, min_h=46)
        rows = math.ceil(len(items) / cols)
        compact = rows >= 6 or cols >= 5

        for c in range(cols):
            self.grid_container.columnconfigure(c, weight=1, uniform="zone_col")
        for r in range(rows):
            self.grid_container.rowconfigure(r, weight=1, uniform="zone_row")

        title_font = ("Segoe UI", 9 if compact else 11, "bold")
        sub_font = ("Consolas", 7 if compact else 8)
        pad_y = 2 if compact else 4

        for idx, (zona, ip) in enumerate(items):
            r, c = divmod(idx, cols)
            card = tk.Frame(
                self.grid_container, bg=CARD_BG, cursor="hand2",
                highlightbackground=BORDER, highlightthickness=1
            )
            card.grid(row=r, column=c, sticky="nsew", padx=3, pady=3)

            accent = tk.Frame(card, bg=color, width=4)
            accent.pack(side="left", fill="y")

            body = tk.Frame(card, bg=CARD_BG, padx=6, pady=pad_y)
            body.pack(side="left", fill="both", expand=True)

            lbl_t = tk.Label(body, text=label_fn(zona), font=title_font, bg=CARD_BG, fg=WHITE, anchor="w")
            lbl_t.pack(fill="x", expand=True)

            lbl_s = tk.Label(body, text=ip, font=sub_font, bg=CARD_BG, fg=MUTED, anchor="w")
            lbl_s.pack(fill="x")

            hover_widgets = (card, body, lbl_t, lbl_s)
            for widget in hover_widgets:
                widget.bind("<Button-1>", lambda e, z=zona, i=ip: self.on_card(label_fn(z), i, cmd_fn(z)))
                widget.bind("<Enter>", lambda e, ws=hover_widgets, cd=card, ac=color: (
                    [w.config(bg=CARD_HOVER) for w in ws],
                    cd.config(highlightbackground=ac)
                ))
                widget.bind("<Leave>", lambda e, ws=hover_widgets, cd=card: (
                    [w.config(bg=CARD_BG) for w in ws],
                    cd.config(highlightbackground=BORDER)
                ))

    # --------------------------------------------------------
    # EKSEKUSI PERINTAH
    # --------------------------------------------------------

    def on_card(self, name, ip, command):
        if self.busy:
            self.set_status("Sedang memproses perintah sebelumnya...")
            return

        if CONFIRM_BEFORE_SEND:
            ok = messagebox.askyesno(
                "Konfirmasi Perintah",
                "Kirim perintah berikut?\n\nPerintah: {}\nTarget: {}\nIP: {}".format(command, name, ip)
            )
            if not ok:
                return

        self.execute(name, ip, command)

    def execute(self, name, ip, command):
        if self.busy:
            return

        self.busy = True
        self.set_status("Mengirim {} ke {} ({})...".format(command, name, ip))
        self._set_conn_state("PROCESSING", ORANGE)

        def work():
            ok, msg = send_command(ip, command)
            if ok:
                result = "[SUKSES] {} - Perintah {} berhasil.".format(name, command)
                color = GREEN
            else:
                result = "[GAGAL] {} - {}".format(name, msg)
                color = RED

            self.root.after(0, lambda: self.finish_execute(result, color, ok))

        threading.Thread(target=work, daemon=True).start()

    def finish_execute(self, result, color, ok):
        self.busy = False
        self.set_status(result)
        self._set_conn_state("COMMAND OK" if ok else "COMMAND FAILED", color)
        self.show_toast_popup(ok, result)
        self.focus_quick()

    def show_toast_popup(self, ok, detail):
        if detail.startswith("["):
            detail = detail.split("]", 1)[-1].strip()

        accent = GREEN if ok else RED
        title = "BERHASIL" if ok else "GAGAL"

        pop = tk.Toplevel(self.root)
        pop.overrideredirect(True)
        pop.configure(bg=SURFACE, highlightbackground=accent, highlightthickness=2)
        self.set_window_icon(pop)

        self.root.update_idletasks()
        w, h = 320, 118
        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - (w // 2)
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - (h // 2)
        pop.geometry("{}x{}+{}+{}".format(w, h, x, y))

        tk.Label(pop, text=title, font=("Segoe UI", 13, "bold"), bg=SURFACE, fg=accent).pack(pady=(14, 4))
        tk.Label(pop, text=detail, font=("Segoe UI", 8), bg=SURFACE, fg=WHITE, wraplength=280, justify="center").pack(padx=12)

        pop.after(1400 if ok else 3000, lambda: (pop.destroy(), self.focus_quick()))

    def set_status(self, text):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.status_label.config(text="[{}] {}".format(timestamp, text))


if __name__ == "__main__":
    root = tk.Tk()
    app = RestartWinApp(root)
    root.mainloop()
