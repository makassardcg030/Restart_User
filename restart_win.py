import ctypes
import json
import math
import os
import re
import socket
import subprocess
import sys
import threading
import time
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

VNC_DEFAULTS = {
    "exe_path": "",
    "password_dpd": "",
    "password_dcp": "",
    "port": 5900,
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
VNC_DEBUG = False  # True: tulis kandidat jendela VNC ke vnc_debug.log

# ============================================================
# MODERN FLUENT DESIGN TOKENS (OBSIDIAN & GLASS SLATE)
# ============================================================
BG_ROOT = "#090D14"         # Deep obsidian canvas
BG_SURFACE = "#111824"      # Elevated panel
BG_SURFACE_2 = "#162030"    # Nested container / input
BG_TILE = "#182234"         # Zone card normal
BG_TILE_HOVER = "#213049"   # Zone card hover
BORDER_SUBTLE = "#223047"   # Hairline border
BORDER_ACTIVE = "#3B557E"

TEXT_PRIMARY = "#F4F7FB"
TEXT_SECONDARY = "#8FA3BF"
TEXT_MUTED = "#5D7290"

ACCENT_BLUE = "#3B82F6"
ACCENT_BLUE_DARK = "#1D3557"
ACCENT_EMERALD = "#10B981"
ACCENT_EMERALD_DARK = "#12382E"
ACCENT_AMBER = "#F59E0B"
ACCENT_AMBER_DARK = "#3B2B12"
ACCENT_ROSE = "#EF4444"
ACCENT_ROSE_DARK = "#3B181E"

WARN_BG = "#261E0B"
WARN_BORDER = "#D97706"
WARN_TEXT = "#FCD34D"

SECTIONS = [
    ("RESTART", "STANDARD", lambda z: "RUN_MACRO", lambda z: z, "ZONA", ACCENT_BLUE, ACCENT_BLUE_DARK),
    ("DCP", "P_MAP", lambda z: "RESTART_DCP_" + z, lambda z: z, "DCP", ACCENT_EMERALD, ACCENT_EMERALD_DARK),
    ("REOPEN DPD", "REOPEN", lambda z: "RESTART_PROGRAM", lambda z: z, "REOPEN", ACCENT_AMBER, ACCENT_AMBER_DARK),
]

# Win32 Constants untuk Embed Window (SetParent)
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_BORDER = 0x00800000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020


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


def detect_ultravnc_path():
    """Mencari otomatis lokasi vncviewer.exe / UltraVNC.exe di Windows."""
    app_dir = get_app_dir()
    candidates = [
        os.path.join(app_dir, "vncviewer.exe"),
        os.path.join(app_dir, "UltraVNC.exe"),
        os.path.join(app_dir, "UltraVNC", "vncviewer.exe"),
        r"C:\Program Files\uvnc bvba\UltraVNC\vncviewer.exe",
        r"C:\Program Files (x86)\uvnc bvba\UltraVNC\vncviewer.exe",
        r"C:\Program Files\UltraVNC\vncviewer.exe",
        r"C:\Program Files (x86)\UltraVNC\vncviewer.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


# ============================================================
# WIN32 HELPER UNTUK EMBED ULTRAVNC KE DALAM TKINTER
# ============================================================

def _win_text(hwnd):
    user32 = ctypes.windll.user32
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _win_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def is_window(hwnd):
    if os.name != "nt" or not hwnd:
        return False
    return bool(ctypes.windll.user32.IsWindow(hwnd))


def list_vnc_windows(pid, host_hint=""):
    """Mengumpulkan semua jendela top-level yang tampak milik proses viewer,
    atau yang judulnya memuat IP target."""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    found = []
    host_l = (host_hint or "").lower()
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        proc_id = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        title = _win_text(hwnd)
        host_match = bool(host_l) and host_l in title.lower()
        if proc_id.value != pid and not host_match:
            return True
        rect = (ctypes.c_long * 4)()
        user32.GetWindowRect(hwnd, rect)
        found.append({
            "hwnd": hwnd,
            "title": title,
            "cls": _win_class(hwnd),
            "w": rect[2] - rect[0],
            "h": rect[3] - rect[1],
            "host_match": host_match,
            # Dialog "Connecting..." UltraVNC bukan jendela sesi, jangan ditempel
            "connecting": "connect" in title.lower(),
        })
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found


def pick_session_window(cands):
    """Memilih jendela sesi VNC: bukan dialog Connecting, ukuran wajar,
    judul memuat IP target lebih diutamakan, lalu yang paling besar."""
    good = [c for c in cands if not c["connecting"] and c["w"] > 120 and c["h"] > 100]
    if not good:
        return None
    good.sort(key=lambda c: (c["host_match"], c["w"] * c["h"]), reverse=True)
    top = good[0]
    return top["hwnd"], (top["host_match"], top["w"] * top["h"])


def log_vnc_candidates(cands):
    """Menulis daftar jendela kandidat ke vnc_debug.log (untuk diagnosa)."""
    try:
        path = os.path.join(get_app_dir(), "vnc_debug.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n[{}]\n".format(datetime.now().strftime("%H:%M:%S")))
            for c in cands:
                f.write("  hwnd={} {}x{} cls={!r} title={!r}\n".format(
                    c["hwnd"], c["w"], c["h"], c["cls"], c["title"]))
    except Exception:
        pass


def embed_window(child_hwnd, parent_hwnd, width, height):
    """Menempelkan jendela UltraVNC ke dalam frame Tkinter tanpa border & title bar."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        w = max(10, int(width))
        h = max(10, int(height))

        # Lepas dari top-level terlebih dahulu, lalu ubah ke WS_CHILD
        style = user32.GetWindowLongW(child_hwnd, GWL_STYLE)
        style &= ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
        style |= WS_CHILD | WS_VISIBLE
        user32.SetWindowLongW(child_hwnd, GWL_STYLE, style)

        res = user32.SetParent(child_hwnd, parent_hwnd)
        user32.SetWindowPos(
            child_hwnd, 0, 0, 0, w, h,
            SWP_NOZORDER | SWP_FRAMECHANGED
        )
        user32.MoveWindow(child_hwnd, 0, 0, w, h, True)
        user32.ShowWindow(child_hwnd, 5)  # SW_SHOW
        return res != 0
    except Exception:
        return False


def resize_embedded_window(child_hwnd, width, height):
    if os.name != "nt" or not child_hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if user32.IsWindow(child_hwnd):
            user32.MoveWindow(child_hwnd, 0, 0, max(10, int(width)), max(10, int(height)), True)
    except Exception:
        pass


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
# CUSTOM CANVAS VECTOR HELPERS (ROUNDED UI UNTUK TKINTER)
# ============================================================

def draw_rounded_rect(canvas, x1, y1, x2, y2, r, **kwargs):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class PillButton(tk.Canvas):
    def __init__(self, parent, text, bg_color, hover_color, fg_color=TEXT_PRIMARY,
                 border_color=None, width=92, height=30, radius=8, font_size=8, command=None):
        parent_bg = parent.cget("bg")
        super().__init__(
            parent, width=width, height=height, bg=parent_bg,
            highlightthickness=0, bd=0, cursor="hand2"
        )
        self.text = text
        self.bg_color = bg_color
        self.hover_color = hover_color
        self.fg_color = fg_color
        self.border_color = border_color or bg_color
        self.radius = radius
        self.font_size = font_size
        self.command = command
        self._hovered = False

        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = max(10, self.winfo_width())
        h = max(10, self.winfo_height())
        fill = self.hover_color if self._hovered else self.bg_color
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, self.radius, fill=fill, outline=self.border_color, width=1)
        self.create_text(
            w / 2, h / 2, text=self.text, fill=self.fg_color,
            font=("Segoe UI", self.font_size, "bold")
        )

    def _on_enter(self, _):
        self._hovered = True
        self._redraw()

    def _on_leave(self, _):
        self._hovered = False
        self._redraw()

    def _on_click(self, _):
        if callable(self.command):
            self.command()


# ============================================================
# APLIKASI WINDOWS (TKINTER)
# ============================================================

class RestartWinApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Restart DPD & DCP Control Center")
        self.root.geometry("680x700")
        self.root.minsize(480, 480)
        self.root.configure(bg=BG_ROOT)

        self.set_window_icon(self.root)

        self.data = {}
        self.current_tab = 0
        self.busy = False
        self.settings_win = None
        self._resize_job = None

        # State Embedded UltraVNC
        self.vnc_proc = None
        self.vnc_hwnd = None
        self.vnc_panel_visible = False
        self.vnc_active_target = ("", "")  # (name, ip)
        self._vnc_session_id = 0

        app_dir = get_app_dir()
        self.cache_file = os.path.join(app_dir, "zones_cache.json")
        self.config_file = os.path.join(app_dir, "db_config.json")
        self.manual_file = os.path.join(app_dir, "manual_zones.json")
        self.mode_file = os.path.join(app_dir, "source_mode.json")
        self.vnc_file = os.path.join(app_dir, "vnc_config.json")

        self.source_mode = self.read_source_mode()
        self.db_config = self.read_db_config()
        self.manual_zones = self.read_manual_zones()
        self.vnc_config = self.read_vnc_config()

        self.setup_styles()
        self.build_ui()

        self.root.protocol("WM_DELETE_WINDOW", self.on_app_close)
        self.root.update_idletasks()
        self.root.after(200, self.load_zones)

    def on_app_close(self):
        self.close_embedded_vnc(hide_panel=False)
        self.root.destroy()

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
        style.configure("TCombobox", fieldbackground=BG_SURFACE_2, background=ACCENT_BLUE, foreground=TEXT_PRIMARY)

    # --------------------------------------------------------
    # BANGUN ANTARMUKA MODERN + SPLIT 30% CONTROL / 70% VNC
    # --------------------------------------------------------

    def build_ui(self):
        # Root Split Container (Horizontal: Left=30%, Right=70% saat VNC aktif)
        self.split_root = tk.Frame(self.root, bg=BG_ROOT)
        self.split_root.pack(fill="both", expand=True)

        # Panel Kiri: Restart Control
        self.left_pane = tk.Frame(self.split_root, bg=BG_ROOT)
        self.left_pane.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)

        # Panel Kanan: Embedded UltraVNC View Only (tersembunyi saat awal)
        self.right_pane = tk.Frame(
            self.split_root, bg=BG_SURFACE,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )

        # --- BANGUN ISI PANEL KANAN (VNC HEADER + HOST FRAME) ---
        vnc_hdr = tk.Frame(self.right_pane, bg=BG_SURFACE, padx=10, pady=6)
        vnc_hdr.pack(fill="x")

        tk.Label(
            vnc_hdr, text="\u25cf", font=("Segoe UI", 9, "bold"),
            bg=BG_SURFACE, fg=ACCENT_EMERALD
        ).pack(side="left", padx=(0, 6))

        self.vnc_title_lbl = tk.Label(
            vnc_hdr, text="ULTRAVNC VIEW ONLY", font=("Segoe UI", 9, "bold"),
            bg=BG_SURFACE, fg=TEXT_PRIMARY, anchor="w"
        )
        self.vnc_title_lbl.pack(side="left")

        tk.Label(
            vnc_hdr, text="VIEW ONLY", font=("Segoe UI", 7, "bold"),
            bg=ACCENT_AMBER_DARK, fg=ACCENT_AMBER, padx=6, pady=2
        ).pack(side="left", padx=(8, 0))

        PillButton(
            vnc_hdr, text="\u2715 Tutup", bg_color=ACCENT_ROSE_DARK, hover_color=ACCENT_ROSE,
            fg_color=TEXT_PRIMARY, border_color=ACCENT_ROSE, width=66, height=24, radius=6, font_size=7,
            command=lambda: self.close_embedded_vnc(hide_panel=True)
        ).pack(side="right", padx=(4, 0))

        PillButton(
            vnc_hdr, text="\u2197 Full Control", bg_color=BG_SURFACE_2, hover_color=BG_TILE_HOVER,
            fg_color=TEXT_PRIMARY, border_color=BORDER_SUBTLE, width=88, height=24, radius=6, font_size=7,
            command=self._open_active_vnc_external
        ).pack(side="right")

        self.vnc_status_lbl = tk.Label(
            self.right_pane, text="Menunggu koneksi UltraVNC...",
            font=("Consolas", 8), bg=BG_SURFACE_2, fg=TEXT_SECONDARY, anchor="w", padx=10, pady=3
        )
        self.vnc_status_lbl.pack(fill="x")

        # Frame tempat jendela vncviewer.exe ditempelkan via Win32 SetParent
        self.vnc_host_frame = tk.Frame(self.right_pane, bg="#000000")
        self.vnc_host_frame.pack(fill="both", expand=True)
        self.vnc_host_frame.bind("<Configure>", self._on_vnc_host_resize)

        # --- BANGUN ISI PANEL KIRI (RESTART CONTROL) ---
        # 1. TOP COMMAND HEADER
        top_bar = tk.Frame(self.left_pane, bg=BG_ROOT)
        top_bar.pack(fill="x", padx=10, pady=(10, 4))

        brand_wrap = tk.Frame(top_bar, bg=BG_ROOT)
        brand_wrap.pack(side="left")

        icon_badge = tk.Canvas(brand_wrap, width=26, height=26, bg=BG_ROOT, highlightthickness=0)
        icon_badge.pack(side="left", padx=(0, 7))
        draw_rounded_rect(icon_badge, 1, 1, 25, 25, 7, fill=ACCENT_BLUE_DARK, outline=ACCENT_BLUE, width=1)
        icon_badge.create_text(13, 13, text="\u27f3", fill=ACCENT_BLUE, font=("Segoe UI", 11, "bold"))

        title_stack = tk.Frame(brand_wrap, bg=BG_ROOT)
        title_stack.pack(side="left")
        tk.Label(
            title_stack, text="RESTART CONTROL", font=("Segoe UI", 11, "bold"),
            bg=BG_ROOT, fg=TEXT_PRIMARY, anchor="w"
        ).pack(anchor="w")
        tk.Label(
            title_stack, text="DPD & DCP Console", font=("Segoe UI", 7),
            bg=BG_ROOT, fg=TEXT_SECONDARY, anchor="w"
        ).pack(anchor="w")

        right_tools = tk.Frame(top_bar, bg=BG_ROOT)
        right_tools.pack(side="right")

        self.conn_pill = tk.Label(
            right_tools, text="\u25cf READY", font=("Segoe UI", 7, "bold"),
            bg=BG_SURFACE_2, fg=ACCENT_EMERALD, padx=7, pady=3
        )
        self.conn_pill.pack(side="left", padx=(0, 5))

        PillButton(
            right_tools, text="\u2699", bg_color=BG_SURFACE_2, hover_color=BG_TILE_HOVER,
            fg_color=TEXT_PRIMARY, border_color=BORDER_SUBTLE, width=30, height=26, radius=7, font_size=9,
            command=self.open_settings
        ).pack(side="left", padx=(0, 4))

        PillButton(
            right_tools, text="\u21bb Refresh", bg_color=ACCENT_BLUE, hover_color="#2563EB",
            fg_color=TEXT_PRIMARY, border_color=ACCENT_BLUE, width=72, height=26, radius=7, font_size=7,
            command=self.load_zones
        ).pack(side="left")

        # 2. SPOTLIGHT QUICK COMMAND BAR + INLINE LEGEND
        cmd_shell = tk.Frame(
            self.left_pane, bg=BG_SURFACE, padx=8, pady=7,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        cmd_shell.pack(fill="x", padx=10, pady=4)

        cmd_top = tk.Frame(cmd_shell, bg=BG_SURFACE)
        cmd_top.pack(fill="x")

        tk.Label(
            cmd_top, text="\u26a1", font=("Segoe UI", 10),
            bg=BG_SURFACE, fg=ACCENT_AMBER
        ).pack(side="left", padx=(0, 5))

        self.quick_var = tk.StringVar()
        self.quick_entry = tk.Entry(
            cmd_top, textvariable=self.quick_var, font=("Consolas", 11, "bold"),
            bg=BG_SURFACE_2, fg=TEXT_PRIMARY, insertbackground=ACCENT_EMERALD,
            bd=0, relief="flat", highlightthickness=1,
            highlightbackground=BORDER_SUBTLE, highlightcolor=ACCENT_BLUE
        )
        self.quick_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.quick_entry.bind("<Return>", lambda e: self.process_quick_input())
        self.quick_entry.bind("<KP_Enter>", lambda e: self.process_quick_input())

        legend = tk.Frame(cmd_shell, bg=BG_SURFACE)
        legend.pack(fill="x", pady=(5, 0))
        for code, desc, fg_c, bg_c in (
            ("1", "Restart", ACCENT_BLUE, ACCENT_BLUE_DARK),
            ("C1", "Reopen", ACCENT_AMBER, ACCENT_AMBER_DARK),
            ("P1", "DCP", ACCENT_EMERALD, ACCENT_EMERALD_DARK),
        ):
            chip = tk.Frame(legend, bg=bg_c, padx=5, pady=2)
            chip.pack(side="left", padx=(0, 4))
            tk.Label(chip, text=code, font=("Consolas", 7, "bold"), bg=bg_c, fg=fg_c).pack(side="left")
            tk.Label(chip, text=" " + desc, font=("Segoe UI", 7), bg=bg_c, fg=TEXT_PRIMARY).pack(side="left")

        # 3. COMPACT WARNING BANNER
        warn_bar = tk.Frame(
            self.left_pane, bg=WARN_BG, padx=7, pady=4,
            highlightbackground=WARN_BORDER, highlightthickness=1
        )
        warn_bar.pack(fill="x", padx=10, pady=3)
        warn_lbl = tk.Label(
            warn_bar,
            text="\u26a0 JIKA GAGAL: Sedang Restart. Jangan klik ulang.  |  Klik kanan = Full VNC",
            font=("Segoe UI", 7, "bold"), bg=WARN_BG, fg=WARN_TEXT,
            anchor="w", justify="left"
        )
        warn_lbl.pack(fill="x")
        warn_bar.bind("<Configure>", lambda e: warn_lbl.config(wraplength=max(180, e.width - 16)))

        # 4. SEGMENTED PILL TAB SWITCHER
        seg_outer = tk.Frame(
            self.left_pane, bg=BG_SURFACE, padx=3, pady=3,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        seg_outer.pack(fill="x", padx=10, pady=(4, 2))

        self.tab_buttons = []
        for idx, sec in enumerate(SECTIONS):
            seg_outer.columnconfigure(idx, weight=1, uniform="seg_tab")
            is_active = (idx == 0)
            btn = tk.Button(
                seg_outer, text=sec[0], font=("Segoe UI", 8, "bold"),
                bg=sec[5] if is_active else BG_SURFACE,
                fg=TEXT_PRIMARY if is_active else TEXT_SECONDARY,
                activebackground=sec[5], activeforeground=TEXT_PRIMARY,
                bd=0, relief="flat", pady=5, cursor="hand2", takefocus=0,
                command=lambda i=idx: self.select_tab(i)
            )
            btn.grid(row=0, column=idx, sticky="ew", padx=2)
            btn.bind("<Enter>", lambda e, i=idx, b=btn: b.config(bg=BG_TILE_HOVER) if i != self.current_tab else None)
            btn.bind("<Leave>", lambda e, i=idx, b=btn: b.config(bg=BG_SURFACE) if i != self.current_tab else None)
            self.tab_buttons.append(btn)

        # 5. BOTTOM TELEMETRY / STATUS BAR
        status_bar = tk.Frame(
            self.left_pane, bg=BG_SURFACE, padx=8, pady=5,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        status_bar.pack(side="bottom", fill="x", padx=10, pady=(3, 10))

        self.status_label = tk.Label(
            status_bar, text="Menunggu data zona...", font=("Consolas", 7),
            bg=BG_SURFACE, fg=TEXT_PRIMARY, anchor="w"
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.count_label = tk.Label(
            status_bar, text="0 ZONA", font=("Segoe UI", 7, "bold"),
            bg=BG_SURFACE_2, fg=TEXT_SECONDARY, padx=6, pady=1
        )
        self.count_label.pack(side="right", padx=(4, 0))

        # 6. MAIN ZONE GRID CANVAS (100% FIT DALAM 1 LAYAR, TANPA SCROLL)
        self.grid_canvas = tk.Canvas(
            self.left_pane, bg=BG_ROOT, highlightthickness=0, bd=0
        )
        self.grid_canvas.pack(fill="both", expand=True, padx=8, pady=3)
        self.grid_canvas.bind("<Configure>", self._on_grid_resize)

        # 7. AUTO-FOCUS KE QUICK COMMAND
        self.root.bind("<FocusIn>", self._on_root_focus)
        self.root.bind_all("<ButtonRelease-1>", self._on_any_click, add="+")
        self.root.after(100, self.focus_quick)

    def _apply_split_layout(self, show_vnc):
        """Mengatur proporsi 30% Restart Control (kiri) dan 70% VNC View (kanan)."""
        self.vnc_panel_visible = show_vnc
        if show_vnc:
            self.left_pane.place(relx=0.0, rely=0.0, relwidth=0.30, relheight=1.0)
            self.right_pane.place(relx=0.30, rely=0.0, relwidth=0.70, relheight=1.0)
            # Jika jendela terlalu sempit, otomatis maximize agar proporsi 30/70 nyaman
            if self.root.winfo_width() < 900:
                try:
                    self.root.state("zoomed")
                except Exception:
                    pass
        else:
            self.right_pane.place_forget()
            self.left_pane.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)
        self.root.update_idletasks()
        self.render()

    def _on_vnc_host_resize(self, event):
        if self.vnc_hwnd:
            resize_embedded_window(self.vnc_hwnd, event.width, event.height)

    def _on_grid_resize(self, _event):
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(80, self.render)

    # --------------------------------------------------------
    # FOKUS OTOMATIS (WIN32 LEVEL)
    # --------------------------------------------------------

    def focus_quick(self):
        try:
            if self.settings_win is not None and self.settings_win.winfo_exists():
                return
            if os.name == "nt":
                user32 = ctypes.windll.user32
                root_hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                user32.ShowWindow(root_hwnd, 5)  # SW_SHOW
                user32.SetForegroundWindow(root_hwnd)
            self.root.lift()
            self.quick_entry.focus_force()
            self.quick_entry.icursor(tk.END)
        except Exception:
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
    # LOGIKA QUICK INPUT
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

        _, _, cmd_fn, label_fn, tag_prefix, _, _ = SECTIONS[tab_idx]
        display_name = ("DCP " if tag_prefix == "DCP" else "Zona ") + label_fn(zona_val)
        self.quick_var.set("")
        self.on_card(display_name, found_ip, cmd_fn(zona_val))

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

    def _active_tipe(self):
        return SECTIONS[self.current_tab][1]

    def _vnc_password_for(self, tipe):
        key = "password_dcp" if tipe == "P_MAP" else "password_dpd"
        return self.vnc_config.get(key, "")

    def read_vnc_config(self):
        try:
            with open(self.vnc_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                return {
                    "exe_path": str(cfg.get("exe_path", "")).strip(),
                    "password_dpd": str(cfg.get("password_dpd", cfg.get("password", ""))),
                    "password_dcp": str(cfg.get("password_dcp", cfg.get("password", ""))),
                    "port": int(cfg.get("port", 5900) or 5900),
                }
        except Exception:
            pass
        return dict(VNC_DEFAULTS)

    def save_vnc_config(self, cfg):
        with open(self.vnc_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        self.vnc_config = cfg

    # --------------------------------------------------------
    # ULTRAVNC (EMBEDDED VIEW ONLY + EXTERNAL FULL CONTROL)
    # --------------------------------------------------------

    def _resolve_vnc_exe(self):
        exe_path = (self.vnc_config.get("exe_path") or "").strip()
        if exe_path and os.path.isfile(exe_path):
            return exe_path
        auto_path = detect_ultravnc_path()
        return auto_path if auto_path else ""

    def _format_vnc_target(self, ip):
        try:
            vnc_port = int(self.vnc_config.get("port", 5900) or 5900)
        except ValueError:
            vnc_port = 5900
        return ip if ":" in ip or vnc_port == 5900 else "{}:{}".format(ip, vnc_port)

    def close_embedded_vnc(self, hide_panel=True):
        self._vnc_session_id += 1
        self.vnc_hwnd = None
        if self.vnc_proc is not None:
            try:
                if self.vnc_proc.poll() is None:
                    self.vnc_proc.terminate()
            except Exception:
                pass
            self.vnc_proc = None
        if hide_panel and self.vnc_panel_visible:
            self._apply_split_layout(False)

    def open_embedded_vnc_viewonly(self, name, ip):
        """Membuka UltraVNC di dalam aplikasi (SetParent) mode View Only. Tidak melempar error agar socket tetap jalan."""
        try:
            exe_path = self._resolve_vnc_exe()
            if not exe_path:
                self.vnc_status_lbl.config(text="UltraVNC belum ditemukan. Atur di Setting → UltraVNC.", fg=ACCENT_AMBER)
                self.set_status("[VNC INFO] Path UltraVNC belum diatur, perintah socket tetap dikirim.")
                return False

            # Tutup sesi embedded sebelumnya
            self.close_embedded_vnc(hide_panel=False)
            self._vnc_session_id += 1
            session_id = self._vnc_session_id

            self.vnc_active_target = (name, ip)
            target = self._format_vnc_target(ip)
            self.vnc_title_lbl.config(text="{}  ({})".format(name, target))
            self.vnc_status_lbl.config(text="Menghubungkan View Only ke {}...".format(target), fg=ACCENT_AMBER)

            # Tampilkan layout split 30% Restart Control / 70% VNC
            self._apply_split_layout(True)

            cmd = [
                exe_path,
                "-connect", target,
                "-viewonly",
                "-notoolbar",
                "-autoscaling",
            ]
            pw_tipe = self._active_tipe()
            self.vnc_active_pw_tipe = pw_tipe
            vnc_pass = self._vnc_password_for(pw_tipe)
            if vnc_pass:
                cmd.extend(["-password", vnc_pass])

            self.vnc_proc = subprocess.Popen(cmd, cwd=os.path.dirname(exe_path) or None)
            pid = self.vnc_proc.pid
            host_ip = ip

            def attach_worker():
                last_hwnd = None
                last_score = None
                last_sig = None
                deadline = time.time() + 15  # batas tunggu jendela sesi (bukan dialog "Connecting")
                while session_id == self._vnc_session_id:
                    if self.vnc_proc is None or self.vnc_proc.poll() is not None:
                        break

                    cands = list_vnc_windows(pid, host_ip)
                    if VNC_DEBUG:
                        sig = tuple((c["hwnd"], c["title"], c["w"], c["h"]) for c in cands)
                        if sig != last_sig:
                            last_sig = sig
                            log_vnc_candidates(cands)

                    picked = pick_session_window(cands)
                    if picked:
                        hwnd, score = picked
                        stale = not is_window(last_hwnd)
                        if hwnd != last_hwnd and (stale or last_score is None or score > last_score):
                            last_hwnd, last_score = hwnd, score
                            self.root.after(0, lambda h=hwnd, s=session_id: self._embed_vnc_session(s, h))
                    elif last_hwnd is None and time.time() > deadline:
                        self.root.after(0, lambda s=session_id: self._vnc_embed_failed(s))
                        break

                    time.sleep(0.4)

            threading.Thread(target=attach_worker, daemon=True).start()
            return True
        except Exception as e:
            self.set_status("[VNC INFO] Gagal membuka VNC ({}), perintah socket tetap dikirim.".format(e))
            return False

    def _embed_vnc_session(self, session_id, hwnd):
        if session_id != self._vnc_session_id:
            return
        parent_hwnd = self.vnc_host_frame.winfo_id()
        w = self.vnc_host_frame.winfo_width()
        h = self.vnc_host_frame.winfo_height()
        ok = embed_window(hwnd, parent_hwnd, w, h)
        self.vnc_hwnd = hwnd
        target = self._format_vnc_target(self.vnc_active_target[1]) if self.vnc_active_target else ""
        if ok:
            self.root.after(300, lambda: resize_embedded_window(
                hwnd, self.vnc_host_frame.winfo_width(), self.vnc_host_frame.winfo_height()
            ))
            self.vnc_status_lbl.config(text="Terhubung (Embedded View Only): {}".format(target), fg=ACCENT_EMERALD)
        else:
            self.vnc_status_lbl.config(text="Gagal menempelkan jendela VNC ke panel.", fg=ACCENT_ROSE)
        self.root.after(150, self.focus_quick)

    def _vnc_embed_failed(self, session_id):
        if session_id != self._vnc_session_id:
            return
        self.vnc_status_lbl.config(
            text="Jendela sesi VNC tidak ditemukan (cek host / password).", fg=ACCENT_ROSE
        )

    def _open_active_vnc_external(self):
        name, ip = self.vnc_active_target
        if ip:
            self.open_ultravnc_external(name, ip, getattr(self, "vnc_active_pw_tipe", None))

    def open_ultravnc_external(self, name, ip, pw_tipe=None):
        """Klik kanan: membuka UltraVNC interaktif (Full Control) di jendela terpisah."""
        pw_tipe = pw_tipe or self._active_tipe()
        exe_path = self._resolve_vnc_exe()
        if not exe_path:
            msg = (
                "File UltraVNC (vncviewer.exe) tidak ditemukan.\n\n"
                "Silakan atur lokasi UltraVNC.exe di menu Setting → tab UltraVNC."
            )
            self.set_status("[VNC GAGAL] Path UltraVNC belum diatur.")
            messagebox.showwarning("UltraVNC Tidak Ditemukan", msg)
            self.open_settings(initial_tab="vnc")
            return

        target = self._format_vnc_target(ip)
        cmd = [exe_path, "-connect", target]
        vnc_pass = self._vnc_password_for(pw_tipe)
        if vnc_pass:
            cmd.extend(["-password", vnc_pass])

        try:
            subprocess.Popen(cmd, cwd=os.path.dirname(exe_path) or None)
            self.set_status("[VNC] Membuka Full Control UltraVNC ke {} ({})...".format(name, target))
            self.show_toast_popup(True, "Membuka UltraVNC Full Control ke {}".format(target), title_override="ULTRAVNC")
        except Exception as e:
            err = "Gagal menjalankan UltraVNC: {}".format(e)
            self.set_status("[VNC GAGAL] " + err)
            messagebox.showerror("Gagal Membuka UltraVNC", err)

    # --------------------------------------------------------
    # DIALOG PENGATURAN (REDESIGN + TAB ULTRAVNC)
    # --------------------------------------------------------

    def open_settings(self, first_time=False, initial_tab=None):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.withdraw()

        win.title("Pengaturan Control Center")
        win.minsize(520, 610)
        win.configure(bg=BG_ROOT)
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
        active_tab = tk.StringVar(value=initial_tab or self.source_mode)

        hdr = tk.Frame(win, bg=BG_ROOT, padx=16, pady=12)
        hdr.pack(side="top", fill="x")
        tk.Label(
            hdr, text="PENGATURAN APLIKASI", font=("Segoe UI", 13, "bold"),
            bg=BG_ROOT, fg=TEXT_PRIMARY, anchor="w"
        ).pack(anchor="w")
        tk.Label(
            hdr, text="Atur sumber data zona (Database / Manual) dan koneksi UltraVNC.",
            font=("Segoe UI", 8), bg=BG_ROOT, fg=TEXT_SECONDARY, anchor="w"
        ).pack(anchor="w", pady=(2, 0))

        tab_bar = tk.Frame(
            win, bg=BG_SURFACE, padx=4, pady=4,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        tab_bar.pack(side="top", fill="x", padx=16)

        act_bar = tk.Frame(win, bg=BG_ROOT, padx=16, pady=12)
        act_bar.pack(side="bottom", fill="x")

        io_bar = tk.Frame(win, bg=BG_ROOT, padx=16)
        io_bar.pack(side="bottom", fill="x", pady=(6, 0))

        container = tk.Frame(
            win, bg=BG_SURFACE, padx=16, pady=14,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        container.pack(side="top", fill="both", expand=True, padx=16, pady=(10, 0))

        def make_field(parent, label, default_val="", secret=False, hint=""):
            tk.Label(
                parent, text=label, bg=BG_SURFACE, fg=TEXT_SECONDARY,
                font=("Segoe UI", 8, "bold"), anchor="w"
            ).pack(fill="x", pady=(6, 2))
            ent = tk.Entry(
                parent, bg=BG_SURFACE_2, fg=TEXT_PRIMARY, insertbackground=ACCENT_EMERALD,
                bd=0, font=("Segoe UI", 10), show="*" if secret else "",
                highlightthickness=1, highlightbackground=BORDER_SUBTLE, highlightcolor=ACCENT_BLUE
            )
            ent.insert(0, str(default_val))
            ent.pack(fill="x", ipady=5)
            if hint:
                tk.Label(
                    parent, text=hint, bg=BG_SURFACE, fg=TEXT_MUTED,
                    font=("Segoe UI", 7), anchor="w"
                ).pack(fill="x", pady=(2, 0))
            return ent

        # --- TAB DATABASE ---
        db_frame = tk.Frame(container, bg=BG_SURFACE)
        cfg = self.db_config or DB_DEFAULTS
        db_entries = {
            "host": make_field(db_frame, "Host / IP Database", cfg.get("host", "")),
            "port": make_field(db_frame, "Port MySQL", cfg.get("port", 3306)),
            "user": make_field(db_frame, "Username", cfg.get("user", "")),
            "password": make_field(db_frame, "Password", cfg.get("password", ""), secret=True),
            "database": make_field(db_frame, "Nama Database", cfg.get("database", "")),
        }

        # --- TAB MANUAL ---
        manual_frame = tk.Frame(container, bg=BG_SURFACE)
        temp_manual = [list(r) for r in self.manual_zones]

        in_row = tk.Frame(manual_frame, bg=BG_SURFACE)
        in_row.pack(fill="x", pady=(0, 8))

        tk.Label(in_row, text="Zona", bg=BG_SURFACE, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(in_row, text="Tipe", bg=BG_SURFACE, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).grid(row=0, column=1, sticky="w", padx=6)
        tk.Label(in_row, text="IP Target", bg=BG_SURFACE, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky="w")

        ent_zona = tk.Entry(
            in_row, bg=BG_SURFACE_2, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY,
            bd=0, width=9, font=("Segoe UI", 10),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, highlightcolor=ACCENT_BLUE
        )
        ent_zona.grid(row=1, column=0, ipady=4)

        cmb_tipe = ttk.Combobox(in_row, values=list(TIPE_OPTIONS.keys()), state="readonly", width=13)
        cmb_tipe.set("DPD")
        cmb_tipe.grid(row=1, column=1, padx=6, ipady=2)

        ent_ip = tk.Entry(
            in_row, bg=BG_SURFACE_2, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY,
            bd=0, width=20, font=("Segoe UI", 10),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, highlightcolor=ACCENT_BLUE
        )
        ent_ip.grid(row=1, column=2, ipady=4)

        listbox = tk.Listbox(
            manual_frame, bg=BG_SURFACE_2, fg=TEXT_PRIMARY, bd=0,
            font=("Consolas", 9), selectbackground=ACCENT_BLUE,
            highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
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

        btn_m_row = tk.Frame(manual_frame, bg=BG_SURFACE)
        btn_m_row.pack(fill="x", pady=(0, 4))
        tk.Button(
            btn_m_row, text="+ Tambah Zona", bg=ACCENT_BLUE, fg=TEXT_PRIMARY,
            bd=0, padx=12, pady=5, cursor="hand2", font=("Segoe UI", 8, "bold"), command=add_manual
        ).pack(side="left")
        tk.Button(
            btn_m_row, text="Hapus Terpilih", bg=ACCENT_ROSE, fg=TEXT_PRIMARY,
            bd=0, padx=12, pady=5, cursor="hand2", font=("Segoe UI", 8, "bold"), command=del_manual
        ).pack(side="right")

        refresh_listbox()

        # --- TAB ULTRAVNC ---
        vnc_frame = tk.Frame(container, bg=BG_SURFACE)
        vnc_cur = self.vnc_config or VNC_DEFAULTS

        tk.Label(
            vnc_frame, text="Lokasi File UltraVNC (vncviewer.exe)",
            bg=BG_SURFACE, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold"), anchor="w"
        ).pack(fill="x", pady=(6, 2))

        path_row = tk.Frame(vnc_frame, bg=BG_SURFACE)
        path_row.pack(fill="x")

        ent_vnc_path = tk.Entry(
            path_row, bg=BG_SURFACE_2, fg=TEXT_PRIMARY, insertbackground=ACCENT_EMERALD,
            bd=0, font=("Consolas", 9),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, highlightcolor=ACCENT_BLUE
        )
        ent_vnc_path.insert(0, str(vnc_cur.get("exe_path", "")))
        ent_vnc_path.pack(side="left", fill="x", expand=True, ipady=5)

        def browse_vnc():
            fp = filedialog.askopenfilename(
                parent=win,
                title="Pilih File vncviewer.exe / UltraVNC.exe",
                filetypes=[("Executable Files", "*.exe"), ("All Files", "*.*")],
            )
            if fp:
                ent_vnc_path.delete(0, tk.END)
                ent_vnc_path.insert(0, fp)
                update_vnc_status()

        def auto_detect_vnc():
            found = detect_ultravnc_path()
            if found:
                ent_vnc_path.delete(0, tk.END)
                ent_vnc_path.insert(0, found)
                update_vnc_status()
            else:
                messagebox.showinfo(
                    "Tidak Ditemukan",
                    "UltraVNC tidak ditemukan di folder standar.\nSilakan pilih file .exe secara manual lewat tombol Browse.",
                    parent=win
                )

        tk.Button(
            path_row, text="Browse", bg=ACCENT_BLUE, fg=TEXT_PRIMARY,
            font=("Segoe UI", 8, "bold"), bd=0, padx=10, pady=5, cursor="hand2", command=browse_vnc
        ).pack(side="left", padx=(6, 0))

        tk.Button(
            path_row, text="Auto", bg=BG_SURFACE_2, fg=TEXT_PRIMARY,
            font=("Segoe UI", 8, "bold"), bd=0, padx=10, pady=5, cursor="hand2", command=auto_detect_vnc
        ).pack(side="left", padx=(4, 0))

        vnc_path_status = tk.Label(
            vnc_frame, text="", bg=BG_SURFACE, fg=TEXT_MUTED, font=("Segoe UI", 7), anchor="w"
        )
        vnc_path_status.pack(fill="x", pady=(3, 4))

        def update_vnc_status():
            p = ent_vnc_path.get().strip()
            if p and os.path.isfile(p):
                vnc_path_status.config(text="\u2713 File ditemukan dan siap digunakan.", fg=ACCENT_EMERALD)
            elif not p:
                auto_p = detect_ultravnc_path()
                if auto_p:
                    vnc_path_status.config(text="\u25cf Kosong — otomatis memakai: " + auto_p, fg=ACCENT_BLUE)
                else:
                    vnc_path_status.config(text="\u26a0 Belum diatur. Klik Browse untuk memilih vncviewer.exe.", fg=ACCENT_AMBER)
            else:
                vnc_path_status.config(text="\u2715 File tidak ditemukan pada path tersebut.", fg=ACCENT_ROSE)

        ent_vnc_path.bind("<KeyRelease>", lambda e: update_vnc_status())
        update_vnc_status()

        ent_vnc_pass_dpd = make_field(
            vnc_frame, "Password UltraVNC — DPD", vnc_cur.get("password_dpd", ""),
            secret=True, hint="Dipakai untuk tab RESTART dan REOPEN DPD."
        )
        ent_vnc_pass_dcp = make_field(
            vnc_frame, "Password UltraVNC — DCP", vnc_cur.get("password_dcp", ""),
            secret=True, hint="Dipakai untuk tab DCP."
        )

        show_pass_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            vnc_frame, text="Tampilkan password VNC", variable=show_pass_var,
            bg=BG_SURFACE, fg=TEXT_SECONDARY, selectcolor=BG_SURFACE_2,
            activebackground=BG_SURFACE, activeforeground=TEXT_PRIMARY,
            font=("Segoe UI", 8),
            command=lambda: [w.config(show="" if show_pass_var.get() else "*") for w in (ent_vnc_pass_dpd, ent_vnc_pass_dcp)]
        ).pack(anchor="w", pady=(2, 4))

        ent_vnc_port = make_field(
            vnc_frame, "Port VNC", vnc_cur.get("port", 5900),
            hint="Default UltraVNC adalah 5900."
        )

        tab_btns = {}

        def switch_tab(name):
            active_tab.set(name)
            if name in ("db", "manual"):
                mode_var.set(name)
            db_frame.pack_forget()
            manual_frame.pack_forget()
            vnc_frame.pack_forget()

            for k, b in tab_btns.items():
                if k == name:
                    color = ACCENT_EMERALD if k == "vnc" else ACCENT_BLUE
                    b.config(bg=color, fg=TEXT_PRIMARY)
                else:
                    b.config(bg=BG_SURFACE, fg=TEXT_SECONDARY)

            if name == "db":
                db_frame.pack(fill="both", expand=True)
            elif name == "manual":
                manual_frame.pack(fill="both", expand=True)
            else:
                vnc_frame.pack(fill="both", expand=True)
            win.update_idletasks()

        for col_idx, (t_key, t_label) in enumerate([
            ("db", "DATABASE"),
            ("manual", "MANUAL"),
            ("vnc", "ULTRAVNC"),
        ]):
            tab_bar.columnconfigure(col_idx, weight=1, uniform="set_tab")
            b = tk.Button(
                tab_bar, text=t_label, font=("Segoe UI", 8, "bold"),
                bd=0, pady=6, cursor="hand2", takefocus=0,
                command=lambda k=t_key: switch_tab(k)
            )
            b.grid(row=0, column=col_idx, sticky="ew", padx=2)
            tab_btns[t_key] = b

        switch_tab(active_tab.get())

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
                try:
                    v_port = int(ent_vnc_port.get().strip() or 5900)
                except ValueError:
                    v_port = 5900
                payload = {
                    "app": "RestartDPD",
                    "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "source_mode": mode_var.get(),
                    "db_config": current_db,
                    "manual_zones": temp_manual,
                    "vnc_config": {
                        "exe_path": ent_vnc_path.get().strip(),
                        "password_dpd": ent_vnc_pass_dpd.get(),
                        "password_dcp": ent_vnc_pass_dcp.get(),
                        "port": v_port,
                    },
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
                imp_vnc = payload.get("vnc_config")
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
                if isinstance(imp_vnc, dict):
                    ent_vnc_path.delete(0, tk.END)
                    ent_vnc_path.insert(0, str(imp_vnc.get("exe_path", "")))
                    legacy_pw = str(imp_vnc.get("password", ""))
                    ent_vnc_pass_dpd.delete(0, tk.END)
                    ent_vnc_pass_dpd.insert(0, str(imp_vnc.get("password_dpd", legacy_pw)))
                    ent_vnc_pass_dcp.delete(0, tk.END)
                    ent_vnc_pass_dcp.insert(0, str(imp_vnc.get("password_dcp", legacy_pw)))
                    ent_vnc_port.delete(0, tk.END)
                    ent_vnc_port.insert(0, str(imp_vnc.get("port", 5900)))
                    update_vnc_status()
                if imp_mode in ("db", "manual"):
                    switch_tab(imp_mode)
                messagebox.showinfo(
                    "Import Berhasil",
                    "Data konfigurasi berhasil dimuat.\nKlik 'SIMPAN & TERAPKAN' untuk mengaktifkan.",
                    parent=win
                )
            except Exception as e:
                messagebox.showerror("Import Gagal", "Gagal membaca file pengaturan:\n{}".format(e), parent=win)

        tk.Button(
            io_bar, text="EXPORT (.JSON)", bg=BG_SURFACE_2, fg=TEXT_PRIMARY,
            font=("Segoe UI", 8, "bold"), bd=0, pady=6, cursor="hand2", command=export_settings
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            io_bar, text="IMPORT (.JSON)", bg=BG_SURFACE_2, fg=TEXT_PRIMARY,
            font=("Segoe UI", 8, "bold"), bd=0, pady=6, cursor="hand2", command=import_settings
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        def save_all():
            try:
                v_port = int(ent_vnc_port.get().strip() or 5900)
            except ValueError:
                messagebox.showerror("Error", "Port UltraVNC harus berupa angka.", parent=win)
                switch_tab("vnc")
                return
            self.save_vnc_config({
                "exe_path": ent_vnc_path.get().strip(),
                "password_dpd": ent_vnc_pass_dpd.get(),
                "password_dcp": ent_vnc_pass_dcp.get(),
                "port": v_port,
            })
            if mode_var.get() == "db":
                new_db = {k: v.get().strip() for k, v in db_entries.items()}
                if not (new_db["host"] and new_db["user"] and new_db["database"]):
                    messagebox.showerror("Error", "Host, User, dan Database wajib diisi.", parent=win)
                    switch_tab("db")
                    return
                try:
                    new_db["port"] = int(new_db["port"] or 3306)
                except ValueError:
                    messagebox.showerror("Error", "Port Database harus berupa angka.", parent=win)
                    switch_tab("db")
                    return
                self.save_db_config(new_db)
                self.save_source_mode("db")
            else:
                if not temp_manual:
                    messagebox.showerror("Error", "Tambahkan minimal 1 zona.", parent=win)
                    switch_tab("manual")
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
            act_bar, text="SIMPAN & TERAPKAN", bg=ACCENT_EMERALD, fg=TEXT_PRIMARY,
            font=("Segoe UI", 9, "bold"), bd=0, pady=8, cursor="hand2", command=save_all
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        if not first_time:
            tk.Button(
                act_bar, text="BATAL", bg=ACCENT_ROSE, fg=TEXT_PRIMARY,
                font=("Segoe UI", 9, "bold"), bd=0, pady=8, cursor="hand2", command=on_close
            ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.root.update_idletasks()
        win.update_idletasks()
        w, h = 540, 620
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
                self._set_conn_state("MANUAL KOSONG", ACCENT_AMBER, ACCENT_AMBER_DARK)
                self.set_status("Daftar zona manual kosong. Silakan isi di Setting.")
                self.open_settings(first_time=True)
                return
            self.data = group_and_sort_rows(self.manual_zones)
            self._set_conn_state("MANUAL MODE", ACCENT_BLUE, ACCENT_BLUE_DARK)
            self.set_status("Konfigurasi manual dimuat ({} item).".format(len(self.manual_zones)))
            self.render()
            return

        if not self.db_config:
            self._set_conn_state("BELUM DISETTING", ACCENT_AMBER, ACCENT_AMBER_DARK)
            self.set_status("Pilih konfigurasi Database atau Manual.")
            self.open_settings(first_time=True)
            return

        self.set_status("Mengambil data dari database...")
        self._set_conn_state("LOADING...", ACCENT_AMBER, ACCENT_AMBER_DARK)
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
            self._set_conn_state("DB CONNECTED", ACCENT_EMERALD, ACCENT_EMERALD_DARK)
        else:
            self._set_conn_state("CACHE MODE", ACCENT_AMBER, ACCENT_AMBER_DARK)
        self.set_status(msg)
        self.render()

    def _set_conn_state(self, text, fg_color, bg_color):
        self.conn_pill.config(text="\u25cf " + text, fg=fg_color, bg=bg_color)

    # --------------------------------------------------------
    # RENDER VECTOR ROUNDED TILES (100% MUAT 1 LAYAR, TANPA SCROLL)
    # --------------------------------------------------------

    def select_tab(self, idx):
        self.current_tab = idx
        for i, btn in enumerate(self.tab_buttons):
            if i == idx:
                btn.config(bg=SECTIONS[i][5], fg=TEXT_PRIMARY)
            else:
                btn.config(bg=BG_SURFACE, fg=TEXT_SECONDARY)
        self.render()
        self.focus_quick()

    def _compute_best_cols(self, count, width, height, min_w=86, min_h=44):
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
        rows_needed = math.ceil(count / best_cols)
        if rows_needed * min_h > height:
            target_rows = max(1, height // min_h)
            best_cols = max(best_cols, math.ceil(count / target_rows))
        return min(count, max(2, best_cols))

    def _draw_zone_tile(self, x1, y1, x2, y2, tag_prefix, zona_num, ip, accent, accent_dark, display_name, command, compact=False):
        tag = "tile_{}_{}".format(zona_num, id((x1, y1)))
        pad = 2
        bx1, by1, bx2, by2 = x1 + pad, y1 + pad, x2 - pad, y2 - pad
        if bx2 - bx1 < 16 or by2 - by1 < 16:
            return

        bg_id = draw_rounded_rect(
            self.grid_canvas, bx1, by1, bx2, by2, 8,
            fill=BG_TILE, outline=BORDER_SUBTLE, width=1, tags=(tag, "clickable")
        )

        draw_rounded_rect(
            self.grid_canvas, bx1 + 4, by1 + 6, bx1 + 8, by2 - 6, 2,
            fill=accent, outline="", tags=(tag, "clickable")
        )

        cx = bx1 + 13
        tile_h = by2 - by1
        tile_w = bx2 - bx1

        if compact or tile_h < 46:
            self.grid_canvas.create_text(
                cx, (by1 + by2) / 2, text="{} {}".format(tag_prefix, zona_num),
                fill=TEXT_PRIMARY, font=("Segoe UI", 8, "bold"),
                anchor="w", tags=(tag, "clickable")
            )
            if tile_w >= 130:
                self.grid_canvas.create_text(
                    bx2 - 6, (by1 + by2) / 2, text=ip.split(".")[-1],
                    fill=TEXT_MUTED, font=("Consolas", 7),
                    anchor="e", tags=(tag, "clickable")
                )
        else:
            self.grid_canvas.create_text(
                cx, by1 + 11, text=tag_prefix,
                fill=accent, font=("Segoe UI", 7, "bold"),
                anchor="w", tags=(tag, "clickable")
            )
            self.grid_canvas.create_text(
                cx, (by1 + by2) / 2 + 1, text=str(zona_num),
                fill=TEXT_PRIMARY, font=("Segoe UI", 12 if tile_h >= 60 else 10, "bold"),
                anchor="w", tags=(tag, "clickable")
            )
            if tile_h >= 54:
                self.grid_canvas.create_text(
                    cx, by2 - 10, text=ip,
                    fill=TEXT_SECONDARY, font=("Consolas", 7),
                    anchor="w", tags=(tag, "clickable")
                )
            self.grid_canvas.create_oval(
                bx2 - 12, by1 + 8, bx2 - 6, by1 + 14,
                fill=accent, outline="", tags=(tag, "clickable")
            )

        self.grid_canvas.tag_bind(
            tag, "<Enter>",
            lambda _e, b=bg_id, ac=accent: (
                self.grid_canvas.itemconfig(b, fill=BG_TILE_HOVER, outline=ac),
                self.grid_canvas.config(cursor="hand2")
            )
        )
        self.grid_canvas.tag_bind(
            tag, "<Leave>",
            lambda _e, b=bg_id: (
                self.grid_canvas.itemconfig(b, fill=BG_TILE, outline=BORDER_SUBTLE),
                self.grid_canvas.config(cursor="")
            )
        )
        # KLIK KIRI: Buka VNC View Only (embedded) LALU kirim perintah socket
        self.grid_canvas.tag_bind(
            tag, "<Button-1>",
            lambda _e, nm=display_name, target_ip=ip, cmd=command: self.on_card(nm, target_ip, cmd)
        )
        # KLIK KANAN: Buka UltraVNC Full Control (jendela terpisah)
        self.grid_canvas.tag_bind(
            tag, "<Button-3>",
            lambda _e, nm=display_name, target_ip=ip: self.open_ultravnc_external(nm, target_ip)
        )

    def render(self):
        self.grid_canvas.delete("all")

        _, tipe, cmd_fn, label_fn, tag_prefix, accent, accent_dark = SECTIONS[self.current_tab]
        items = self.data.get(tipe, [])
        self.count_label.config(text="{} ZONA".format(len(items)))

        cw = max(240, self.grid_canvas.winfo_width())
        ch = max(180, self.grid_canvas.winfo_height())

        if not items:
            draw_rounded_rect(
                self.grid_canvas, 6, 6, cw - 6, ch - 6, 10,
                fill=BG_SURFACE, outline=BORDER_SUBTLE, width=1
            )
            self.grid_canvas.create_text(
                cw / 2, ch / 2 - 8, text="DATA ZONA TIDAK DITEMUKAN",
                fill=TEXT_PRIMARY, font=("Segoe UI", 10, "bold")
            )
            self.grid_canvas.create_text(
                cw / 2, ch / 2 + 12, text="Periksa koneksi database atau Setting.",
                fill=TEXT_SECONDARY, font=("Segoe UI", 8)
            )
            return

        if tipe == "P_MAP":
            groups = {}
            for zona, ip in items:
                groups.setdefault(ip, []).append(zona)

            sorted_groups = sorted(groups.items())
            g_count = len(sorted_groups)
            g_h = ch / max(1, g_count)

            for g_idx, (ip, zonas) in enumerate(sorted_groups):
                gy1 = g_idx * g_h + 2
                gy2 = (g_idx + 1) * g_h - 2
                draw_rounded_rect(
                    self.grid_canvas, 2, gy1, cw - 2, gy2, 8,
                    fill=BG_SURFACE, outline=BORDER_SUBTLE, width=1
                )
                self.grid_canvas.create_text(
                    10, gy1 + 12, text="IP", fill=accent,
                    font=("Segoe UI", 7, "bold"), anchor="w"
                )
                self.grid_canvas.create_text(
                    cw - 10, gy1 + 12, text=ip, fill=TEXT_PRIMARY,
                    font=("Consolas", 7, "bold"), anchor="e"
                )

                inner_y1 = gy1 + 22
                inner_y2 = gy2 - 3
                inner_h = max(24, inner_y2 - inner_y1)
                inner_w = cw - 10

                cols = self._compute_best_cols(len(zonas), inner_w, inner_h, min_w=70, min_h=28)
                rows = math.ceil(len(zonas) / cols)
                cell_w = inner_w / cols
                cell_h = inner_h / rows

                for idx, z in enumerate(zonas):
                    r, c = divmod(idx, cols)
                    tx1 = 5 + c * cell_w
                    ty1 = inner_y1 + r * cell_h
                    self._draw_zone_tile(
                        tx1, ty1, tx1 + cell_w, ty1 + cell_h,
                        "DCP", label_fn(z), ip, accent, accent_dark,
                        "DCP " + label_fn(z), cmd_fn(z), compact=True
                    )
            return

        cols = self._compute_best_cols(len(items), cw, ch, min_w=88, min_h=44)
        rows = math.ceil(len(items) / cols)
        cell_w = cw / cols
        cell_h = ch / rows
        compact = cell_h < 50 or cell_w < 100

        for idx, (zona, ip) in enumerate(items):
            r, c = divmod(idx, cols)
            x1 = c * cell_w
            y1 = r * cell_h
            z_lbl = label_fn(zona)
            self._draw_zone_tile(
                x1, y1, x1 + cell_w, y1 + cell_h,
                tag_prefix, z_lbl, ip, accent, accent_dark,
                "Zona " + z_lbl, cmd_fn(zona), compact=compact
            )

    # --------------------------------------------------------
    # EKSEKUSI: BUKA VNC DULU, LALU KIRIM PERINTAH SOCKET
    # (GAGAL BUKA VNC TIDAK MENGGANGGU PENGIRIMAN PERINTAH)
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

        # 1. Buka UltraVNC View Only terlebih dahulu (non-blocking & fault-tolerant)
        try:
            self.open_embedded_vnc_viewonly(name, ip)
        except Exception:
            pass

        # 2. Langsung kirim perintah ke socket tanpa terpengaruh status VNC
        self.execute(name, ip, command)

    def execute(self, name, ip, command):
        if self.busy:
            return

        self.busy = True
        self.set_status("Mengirim {} ke {} ({})...".format(command, name, ip))
        self._set_conn_state("PROCESSING", ACCENT_AMBER, ACCENT_AMBER_DARK)

        def work():
            ok, msg = send_command(ip, command)
            if ok:
                result = "[SUKSES] {} - Perintah {} berhasil.".format(name, command)
                color = ACCENT_EMERALD
                bg_c = ACCENT_EMERALD_DARK
            else:
                result = "[GAGAL] {} - {}".format(name, msg)
                color = ACCENT_ROSE
                bg_c = ACCENT_ROSE_DARK
            self.root.after(0, lambda: self.finish_execute(result, color, bg_c, ok))

        threading.Thread(target=work, daemon=True).start()

    def finish_execute(self, result, color, bg_c, ok):
        self.busy = False
        self.set_status(result)
        self._set_conn_state("COMMAND OK" if ok else "COMMAND FAILED", color, bg_c)
        self.show_toast_popup(ok, result)
        self.focus_quick()

    def show_toast_popup(self, ok, detail, title_override=None):
        if detail.startswith("["):
            detail = detail.split("]", 1)[-1].strip()

        accent = ACCENT_EMERALD if ok else ACCENT_ROSE
        badge_bg = ACCENT_EMERALD_DARK if ok else ACCENT_ROSE_DARK
        title = title_override or ("PERINTAH TERKIRIM" if ok else "EKSEKUSI GAGAL")
        icon_char = "\u2713" if ok else "\u2715"

        pop = tk.Toplevel(self.root)
        pop.overrideredirect(True)
        pop.configure(bg=BG_SURFACE, highlightbackground=accent, highlightthickness=2)
        self.set_window_icon(pop)

        self.root.update_idletasks()
        w, h = 320, 108
        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - (w // 2)
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - (h // 2)
        pop.geometry("{}x{}+{}+{}".format(w, h, x, y))

        top = tk.Frame(pop, bg=BG_SURFACE)
        top.pack(fill="x", padx=14, pady=(12, 4))

        tk.Label(
            top, text=icon_char, font=("Segoe UI", 10, "bold"),
            bg=badge_bg, fg=accent, width=3, pady=2
        ).pack(side="left", padx=(0, 8))

        tk.Label(
            top, text=title, font=("Segoe UI", 11, "bold"),
            bg=BG_SURFACE, fg=accent
        ).pack(side="left")

        tk.Label(
            pop, text=detail, font=("Segoe UI", 8),
            bg=BG_SURFACE, fg=TEXT_PRIMARY, wraplength=286, justify="left", anchor="w"
        ).pack(fill="x", padx=14, pady=(2, 10))

        pop.after(1400 if ok else 3000, lambda: (pop.destroy(), self.focus_quick()))

    def set_status(self, text):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.status_label.config(text="[{}] {}".format(timestamp, text))


if __name__ == "__main__":
    root = tk.Tk()
    app = RestartWinApp(root)
    root.mainloop()
