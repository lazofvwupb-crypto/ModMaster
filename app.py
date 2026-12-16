"""ModMaster · 原神 Mod 智能修复大师（tkinter 桌面应用）。

功能：拖拽/选择 mod → 自动解压、定位、智能修复（哈希 / 撕裂 / INI / ORFix 变绿 / 冲突）、
安装到 GIMI Mods、一键扫描修复全部、启用/禁用、回滚、INI 智能编辑、启动游戏与 F10 重载。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# 高 DPI 清晰渲染（必须在创建 Tk 之前）
try:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from modmaster import chars, config, effective, gimipatch, keybinds, pipeline, scanner
from modmaster.models import ImportResult

APP_TITLE = "ModMaster · 原神 Mod 智能修复大师"
VERSION = "1.1.12"

# ---- 配色 ----
BG = "#0d1117"
PANEL = "#131a23"
CARD = "#18212c"
CARD2 = "#202b38"
ACCENT = "#4f9cf9"
ACCENT_D = "#3b82d6"
GREEN = "#3fb950"
GREEN_T = "#7ee787"
YELLOW = "#d29922"
YELLOW_T = "#e3b341"
RED = "#f85149"
TEXT = "#e6edf3"
MUTED = "#8b949e"
BORDER = "#263243"
DROP_BG = "#142437"
DROP_BORDER = "#2f5d8f"

FONT = "Microsoft YaHei UI"
MONO = "Consolas"


class ConflictRequest:
    def __init__(self, paths: list[str]):
        self.paths = paths
        self.answer: str | None = None
        self.event = threading.Event()


class DuplicateRequest:
    def __init__(self, info: dict, source_name: str = ""):
        self.info = info
        self.source_name = source_name
        self.answer: dict | None = None
        self.event = threading.Event()


class ModMasterApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.busy = False
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.mods: list[dict] = []
        self.mods_by_name: dict[str, dict] = {}
        self.issue_counts: dict[str, str] = {}
        self.last_fix: dict[str, str] = {}
        self.scan_cache: dict[str, list[dict]] = {}
        self.last_results: dict[str, dict] = {}
        self.selected: str | None = None
        self.dnd_ok = False
        self.last_summary = "就绪"
        self.t_start = time.time()
        self.action_buttons: list[tk.Button] = []
        self.game_status = {"game_running": False, "loader_running": False, "game_pid": None}
        self.dup_info: dict = {}
        self.dup_conflicts: set[str] = set()
        self.eff_info: dict = {}
        self._health_gen = 0

        self._setup_window()
        self._setup_styles()
        self._build_ui()
        self._setup_dnd()
        self.root.after(80, self._poll)
        self._refresh_game_status()
        self.refresh_mods()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ 窗口/样式
    def _setup_window(self) -> None:
        r = self.root
        r.title(APP_TITLE)
        r.configure(bg=BG)
        # 窗口 / 任务栏图标（assets/icon.ico + icon.png）
        try:
            ico = APP_DIR / "assets" / "icon.ico"
            if ico.exists():
                r.iconbitmap(default=str(ico))
        except Exception:
            pass
        try:
            png = APP_DIR / "assets" / "icon-64.png"
            if png.exists():
                self._icon_photo = tk.PhotoImage(file=str(png))
                r.iconphoto(True, self._icon_photo)
        except Exception:
            self._icon_photo = None
        try:
            dpi = r.winfo_fpixels("1i")
            r.tk.call("tk", "scaling", max(1.0, dpi / 72.0))
        except Exception:
            pass
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        w = min(1460, int(sw * 0.86))
        h = min(930, int(sh * 0.88))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 18)
        r.geometry(f"{w}x{h}+{x}+{y}")
        r.minsize(1080, 700)
        self.f_title = (FONT, 19, "bold")
        self.f_sub = (FONT, 10)
        self.f_h1 = (FONT, 11, "bold")
        self.f_h2 = (FONT, 10, "bold")
        self.f_small = (FONT, 9)
        self.f_body = (FONT, 10)
        self.f_btn = (FONT, 10, "bold")
        self.f_mono = (MONO, 10)
        self.f_mono_s = (MONO, 9)

    def _setup_styles(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("MM.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                     rowheight=30, borderwidth=0, font=self.f_body)
        st.configure("MM.Treeview.Heading", background=CARD2, foreground=MUTED, relief="flat",
                     font=self.f_small, padding=(8, 6))
        st.map("MM.Treeview", background=[("selected", "#1f3b5c")], foreground=[("selected", "#ffffff")])
        st.map("MM.Treeview.Heading", background=[("active", "#2a3746")])
        st.configure("MM.TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0))
        st.configure("MM.TNotebook.Tab", background=CARD, foreground=MUTED, padding=(16, 6),
                     font=self.f_small, borderwidth=0)
        st.map("MM.TNotebook.Tab", background=[("selected", CARD2)], foreground=[("selected", TEXT)])
        st.configure("MM.Horizontal.TProgressbar", troughcolor=CARD2, background=ACCENT, borderwidth=0,
                     lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
        st.configure("MM.TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT,
                     arrowcolor=TEXT, bordercolor=BORDER, selectbackground=CARD2, selectforeground=TEXT)
        st.configure("MM.Vertical.TScrollbar", background=CARD2, troughcolor=CARD, borderwidth=0,
                     arrowcolor=MUTED, grobcolor=CARD2)
        st.configure("MM.Horizontal.TScrollbar", background=CARD2, troughcolor=CARD, borderwidth=0,
                     arrowcolor=MUTED, grobcolor=CARD2)

    def _bind_hover(self, btn: tk.Button, normal: str, hover: str) -> None:
        btn.bind("<Enter>", lambda e: btn.configure(bg=hover) if btn.cget("state") != "disabled" else None)
        btn.bind("<Leave>", lambda e: btn.configure(bg=normal))

    def _btn(self, parent, text, command, kind="secondary", font=None, pady=6, padx=12, track=True) -> tk.Button:
        palette = {
            "primary": (ACCENT, "#ffffff", ACCENT_D),
            "secondary": (CARD2, TEXT, "#2b3949"),
            "ghost": (PANEL, TEXT, CARD2),
            "green": ("#1f6f3d", "#ffffff", "#28854b"),
            "danger": ("#5c2323", "#ffd7d7", "#743030"),
            "link": (CARD, ACCENT, CARD),
        }
        bg, fg, hv = palette.get(kind, palette["secondary"])
        b = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=hv,
                      activeforeground=fg, relief="flat", bd=0, highlightthickness=0,
                      cursor="hand2", padx=padx, pady=pady, font=font or self.f_small)
        self._bind_hover(b, bg, hv)
        if track and kind not in ("link",):
            self.action_buttons.append(b)
        return b

    def _card(self, parent, title: str | None = None) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        body = tk.Frame(outer, bg=CARD)
        if title:
            tk.Label(outer, text=title, bg=CARD, fg=MUTED, font=self.f_small,
                     anchor="w").pack(fill="x", padx=14, pady=(10, 2))
            body.pack(fill="both", expand=True, padx=14, pady=(2, 12))
        else:
            body.pack(fill="both", expand=True, padx=14, pady=12)
        return outer, body

    # ------------------------------------------------------------------ 界面
    def _build_ui(self) -> None:
        r = self.root
        # 顶栏
        top = tk.Frame(r, bg=BG, height=64)
        top.pack(fill="x", padx=18, pady=(14, 6))
        top.pack_propagate(False)
        logo = tk.Frame(top, bg=BG)
        logo.pack(side="left", fill="y")
        try:
            small = APP_DIR / "assets" / "icon-64.png"
            if small.exists():
                self._logo_photo = tk.PhotoImage(file=str(small))
                tk.Label(logo, image=self._logo_photo, bg=BG).pack(side="left", padx=(0, 8))
        except Exception:
            self._logo_photo = None
        tk.Label(logo, text="ModMaster", bg=BG, fg=ACCENT, font=self.f_title).pack(side="left")
        tk.Label(logo, text="  原神 Mod 智能修复大师", bg=BG, fg=TEXT, font=(FONT, 13, "bold")).pack(side="left", padx=(4, 0))
        tk.Label(logo, text=f"  v{VERSION}", bg=BG, fg=MUTED, font=self.f_small).pack(side="left", padx=(2, 0), pady=(8, 0))
        right = tk.Frame(top, bg=BG)
        right.pack(side="right")
        self.game_pill = tk.Label(right, text="● 检测游戏…", bg=CARD, fg=MUTED, font=self.f_small,
                                  padx=10, pady=5)
        self.game_pill.pack(side="left", padx=(0, 10))
        self._btn(right, "🚀 启动游戏", self.on_launch_game, kind="secondary").pack(side="left", padx=4)
        self._btn(right, "🔄 F10 重载", self.on_reload, kind="secondary").pack(side="left", padx=4)

        # 主区域
        main = tk.Frame(r, bg=BG)
        main.pack(fill="both", expand=True, padx=18, pady=(4, 8))
        main.grid_columnconfigure(0, weight=0, minsize=330)
        main.grid_columnconfigure(1, weight=1)
        main.grid_rowconfigure(0, weight=1)

        # ---------- 左栏 ----------
        left = tk.Frame(main, bg=BG, width=330)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_propagate(False)
        left.grid_columnconfigure(0, weight=1)

        # 一键操作
        c1, b1 = self._card(left, "一 键 操 作")
        c1.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.btn_all = self._btn(b1, "⚡ 一键扫描并修复全部", self.on_repair_all, kind="primary",
                                 font=(FONT, 11, "bold"), pady=10)
        self.btn_all.pack(fill="x")
        self.btn_scan = self._btn(b1, "🔍 一键扫描全部（只检查）", self.on_scan_all, kind="secondary", pady=7)
        self.btn_scan.pack(fill="x", pady=(8, 0))
        tk.Label(b1, text="顺序：哈希 → 撕裂结构 → INI 智能编辑 → ORFix\n自动备份 · 自动报告 · 可一键回滚",
                 bg=CARD, fg=MUTED, font=self.f_small, justify="left").pack(fill="x", pady=(8, 0))

        # 一键导入
        c2, b2 = self._card(left, "一 键 导 入")
        c2.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        row = tk.Frame(b2, bg=CARD)
        row.pack(fill="x")
        self.btn_imp_file = self._btn(row, "📦 选择 mod 文件", self.on_choose_files, kind="green", pady=8)
        self.btn_imp_file.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_imp_dir = self._btn(row, "📁 选择文件夹", self.on_choose_folder, kind="secondary", pady=8)
        self.btn_imp_dir.pack(side="left", fill="x", expand=True, padx=(4, 0))
        tk.Label(b2, text="支持 zip / 7z(需 7-Zip) / 文件夹 / .ini\n单模、多模自动识别；导入即修复并安装",
                 bg=CARD, fg=MUTED, font=self.f_small, justify="left").pack(fill="x", pady=(8, 0))

        # 状态
        c3, b3 = self._card(left, "当 前 状 态")
        c3.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.stat_labels: dict[str, tk.Label] = {}
        for i, (key, label) in enumerate([("total", "已安装 Mod"), ("enabled", "启用中"), ("disabled", "已禁用"),
                                           ("issues", "扫描问题"), ("last", "上次操作")]):
            rr = tk.Frame(b3, bg=CARD)
            rr.pack(fill="x", pady=2)
            tk.Label(rr, text=label, bg=CARD, fg=MUTED, font=self.f_small, width=10, anchor="w").pack(side="left")
            val = tk.Label(rr, text="—", bg=CARD, fg=TEXT, font=self.f_small, anchor="w")
            val.pack(side="left", fill="x", expand=True)
            self.stat_labels[key] = val

        # 更多工具
        c4, b4 = self._card(left, "更 多 工 具")
        c4.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        g = tk.Frame(b4, bg=CARD)
        g.pack(fill="x")
        for i, (txt, cmd) in enumerate([
            ("📝 INI 智能编辑器", self.on_open_ini_editor),
            ("↩ 备份与回滚", self.on_show_backups),
            ("🩹 顶点上限扩容", self.on_vertex_limit),
            ("📂 打开 Mods 目录", self.on_open_mods_dir),
            ("🧾 打开报告目录", self.on_open_report_dir),
            ("❓ 使用说明", self.on_help),
            ("⚙ 路径设置", self.on_settings),
        ]):
            b = self._btn(g, txt, cmd, kind="ghost", pady=6, padx=8)
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
        g.grid_columnconfigure(0, weight=1)
        g.grid_columnconfigure(1, weight=1)

        foot = tk.Label(left, text="本机离线运行 · 修复前自动备份 · 删除只移入 _backups 回收站",
                        bg=BG, fg="#5b6675", font=(FONT, 8))
        foot.grid(row=4, column=0, sticky="sw", pady=(4, 0))
        left.grid_rowconfigure(4, weight=1)

        # ---------- 右栏 ----------
        rightc = tk.Frame(main, bg=BG)
        rightc.grid(row=0, column=1, sticky="nsew")
        rightc.grid_columnconfigure(0, weight=1)
        rightc.grid_rowconfigure(1, weight=1)
        rightc.grid_rowconfigure(3, weight=1)

        # 拖拽导入区
        drop = tk.Frame(rightc, bg=DROP_BG, highlightbackground=DROP_BORDER, highlightthickness=2,
                        cursor="hand2")
        drop.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.drop_frame = drop
        self.drop_title = tk.Label(drop, text="📦  把 mod 压缩包 / 文件夹 / .ini 拖到这里", bg=DROP_BG,
                                   fg=TEXT, font=(FONT, 13, "bold"), cursor="hand2")
        self.drop_title.pack(pady=(14, 2))
        self.drop_sub = tk.Label(drop, text="自动解压 → 定位 mod → 智能修复（哈希 / 撕裂 / 变绿 / 冲突）→ 安装到 Mods → 报告",
                                 bg=DROP_BG, fg="#9db8d6", font=self.f_small, cursor="hand2")
        self.drop_sub.pack()
        self.drop_hint = tk.Label(drop, text="", bg=DROP_BG, fg="#6f8aa8", font=(FONT, 8), cursor="hand2")
        self.drop_hint.pack(pady=(2, 10))
        for w in (drop, self.drop_title, self.drop_sub, self.drop_hint):
            w.bind("<Button-1>", lambda e: self.on_choose_files())

        # Mod 列表
        cl, bl = self._card(rightc, "已 安 装 的 Mod")
        cl.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        hdr = tk.Frame(bl, bg=CARD)
        hdr.pack(fill="x", pady=(0, 6))
        self.list_title = tk.Label(hdr, text="Mod 列表", bg=CARD, fg=TEXT, font=self.f_h2)
        self.list_title.pack(side="left")
        self.search_var = tk.StringVar()
        ent = tk.Entry(hdr, textvariable=self.search_var, bg=CARD2, fg=TEXT, insertbackground=TEXT,
                       relief="flat", font=self.f_small, width=18)
        ent.pack(side="right", padx=(6, 0))
        tk.Label(hdr, text="🔎", bg=CARD, fg=MUTED, font=self.f_small).pack(side="right")
        self.search_var.trace_add("write", lambda *a: self._fill_tree())
        self._btn(hdr, "⟳ 刷新", lambda: self.refresh_mods(), kind="ghost", pady=3, padx=8).pack(side="right", padx=(0, 8))

        twrap = tk.Frame(bl, bg=CARD)
        twrap.pack(fill="both", expand=True)
        cols = ("state", "name", "inis", "size", "issues", "last")
        self.tree = ttk.Treeview(twrap, columns=cols, show="headings", selectmode="browse",
                                 style="MM.Treeview", height=9)
        heads = [("state", "状态", 74, "center", False), ("name", "Mod 名称", 260, "w", True),
                 ("inis", "活动 INI", 72, "center", False), ("size", "大小", 88, "e", False),
                 ("issues", "问题", 78, "center", False), ("last", "上次修复", 138, "center", False)]
        for cid, txt, w, anchor, stretch in heads:
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, minwidth=50, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("enabled", foreground=GREEN_T)
        self.tree.tag_configure("disabled", foreground=MUTED)
        self.tree.tag_configure("hasissue", foreground=YELLOW_T)
        ys = ttk.Scrollbar(twrap, orient="vertical", command=self.tree.yview, style="MM.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda e: self.on_scan_selected())
        self.tree.bind("<Delete>", lambda e: self.on_delete_selected())

        # 选中 Mod 的操作条
        act = tk.Frame(rightc, bg=BG)
        act.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.btn_fix_sel = self._btn(act, "🔧 修复此 Mod", self.on_repair_selected, kind="primary", pady=6)
        self.btn_fix_sel.pack(side="left", padx=(0, 6))
        self.btn_scan_sel = self._btn(act, "🔍 扫描此 Mod", self.on_scan_selected, kind="secondary", pady=6)
        self.btn_scan_sel.pack(side="left", padx=(0, 6))
        self.btn_toggle = self._btn(act, "⏸ 禁用", self.on_toggle_selected, kind="secondary", pady=6)
        self.btn_toggle.pack(side="left", padx=(0, 6))
        self.btn_variant = self._btn(act, "🔀 切换版本", self.on_switch_variant, kind="secondary", pady=6)
        self.btn_variant.pack(side="left", padx=(0, 6))
        self.btn_keys = self._btn(act, "⌨ 按键说明", self.on_show_keys, kind="secondary", pady=6)
        self.btn_keys.pack(side="left", padx=(0, 6))
        self.btn_undo = self._btn(act, "↩ 回滚 / 撤销导入", self.on_rollback_selected, kind="secondary", pady=6)
        self.btn_undo.pack(side="left", padx=(0, 6))
        self.btn_ini_sel = self._btn(act, "📝 INI 编辑", self.on_open_ini_editor, kind="secondary", pady=6)
        self.btn_ini_sel.pack(side="left", padx=(0, 6))
        self.btn_open = self._btn(act, "📂 打开目录", self.on_open_selected_dir, kind="secondary", pady=6)
        self.btn_open.pack(side="left", padx=(0, 6))
        self.btn_del = self._btn(act, "🗑 删除", self.on_delete_selected, kind="danger", pady=6)
        self.btn_del.pack(side="left", padx=(0, 6))

        # 结果 / 日志
        nb = ttk.Notebook(rightc, style="MM.TNotebook")
        nb.grid(row=3, column=0, sticky="nsew")
        tab1 = tk.Frame(nb, bg=CARD)
        tab2 = tk.Frame(nb, bg=CARD)
        tab3 = tk.Frame(nb, bg=CARD)
        tab4 = tk.Frame(nb, bg=CARD)
        nb.add(tab1, text="  🧾 修复结果与明细  ")
        nb.add(tab2, text="  📜 运行日志  ")
        nb.add(tab3, text="  🧬 角色查重  ")
        nb.add(tab4, text="  ✅ 生效检测  ")
        self.nb = nb

        for tab, attr, wrap in ((tab1, "detail_text", "word"), (tab2, "log_text", "word")):
            frame = tk.Frame(tab, bg=CARD)
            frame.pack(fill="both", expand=True)
            txt = tk.Text(frame, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
                          wrap=wrap, font=self.f_body, padx=12, pady=10, state="disabled", height=9,
                          highlightthickness=0, selectbackground="#1f3b5c", selectforeground="#ffffff")
            ys2 = ttk.Scrollbar(frame, orient="vertical", command=txt.yview, style="MM.Vertical.TScrollbar")
            txt.configure(yscrollcommand=ys2.set)
            txt.pack(side="left", fill="both", expand=True)
            ys2.pack(side="right", fill="y")
            setattr(self, attr, txt)
        self._setup_text_tags(self.detail_text)
        self._setup_text_tags(self.log_text)

        # ---- 角色查重页签 ----
        d3 = tk.Frame(tab3, bg=CARD)
        d3.pack(fill="both", expand=True)
        dbar = tk.Frame(d3, bg=CARD)
        dbar.pack(fill="x", padx=10, pady=(8, 4))
        self.dup_summary_lbl = tk.Label(dbar, text="角色查重：尚未检测", bg=CARD, fg=TEXT,
                                        font=self.f_small, anchor="w")
        self.dup_summary_lbl.pack(side="left")
        for txt, cmd, kind in [
            ("📂 打开目录", self.on_dup_open, "ghost"),
            ("🗑 删除所选", self.on_dup_delete, "danger"),
            ("⏸ 禁用 / 启用", self.on_dup_toggle, "secondary"),
            ("🏷 标记角色", self.on_dup_mark, "secondary"),
            ("⟳ 重新查重", self.on_refresh_dup, "secondary"),
            ("🔁 切换到此", self.on_dup_switch, "primary"),
        ]:
            self._btn(dbar, txt, cmd, kind=kind, pady=4, padx=8).pack(side="right", padx=2)
        dframe = tk.Frame(d3, bg=CARD)
        dframe.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        dcols = ("state", "size", "note")
        self.dup_tree = ttk.Treeview(dframe, columns=dcols, show="tree headings",
                                     selectmode="browse", style="MM.Treeview", height=6)
        self.dup_tree.heading("#0", text="角色 / Mod（同一角色只建议保留一份）")
        self.dup_tree.column("#0", width=270, minwidth=150, anchor="w", stretch=False)
        for cid, txt, ww, anchor, stretch in [
            ("state", "状态", 80, "center", False), ("size", "大小", 84, "e", False),
            ("note", "判定 / 建议", 360, "w", True),
        ]:
            self.dup_tree.heading(cid, text=txt)
            self.dup_tree.column(cid, width=ww, minwidth=50, anchor=anchor, stretch=stretch)
        self.dup_tree.tag_configure("grp", foreground=TEXT, font=(FONT, 10, "bold"))
        self.dup_tree.tag_configure("grpconflict", foreground=YELLOW_T, font=(FONT, 10, "bold"))
        self.dup_tree.tag_configure("enabled", foreground=GREEN_T)
        self.dup_tree.tag_configure("disabled", foreground=MUTED)
        self.dup_tree.tag_configure("conflict", foreground=YELLOW_T)
        dys = ttk.Scrollbar(dframe, orient="vertical", command=self.dup_tree.yview,
                            style="MM.Vertical.TScrollbar")
        self.dup_tree.configure(yscrollcommand=dys.set)
        self.dup_tree.pack(side="left", fill="both", expand=True)
        dys.pack(side="right", fill="y")

        # ---- 生效检测页签 ----
        d4 = tk.Frame(tab4, bg=CARD)
        d4.pack(fill="both", expand=True)
        ebar = tk.Frame(d4, bg=CARD)
        ebar.pack(fill="x", padx=10, pady=(8, 4))
        self.eff_summary_lbl = tk.Label(ebar, text="生效检测：尚未检测", bg=CARD, fg=TEXT,
                                        font=self.f_small, anchor="w")
        self.eff_summary_lbl.pack(side="left")
        for txt, cmd, kind in [
            ("📂 打开日志目录", self.on_open_gimi_dir, "ghost"),
            ("🚀 启动游戏", self.on_launch_game, "ghost"),
            ("🔄 F10 重载", self.on_reload, "secondary"),
            ("⟳ 重新检测", self.on_refresh_eff, "secondary"),
        ]:
            self._btn(ebar, txt, cmd, kind=kind, pady=4, padx=8).pack(side="right", padx=2)
        eframe = tk.Frame(d4, bg=CARD)
        eframe.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        ecols = ("state", "name", "char", "note")
        self.eff_tree = ttk.Treeview(eframe, columns=ecols, show="headings",
                                     selectmode="browse", style="MM.Treeview", height=6)
        for cid, txt, ww, anchor, stretch in [
            ("state", "生效状态", 150, "w", False), ("name", "Mod 名称", 190, "w", False),
            ("char", "角色", 150, "w", False), ("note", "依据 / 说明", 360, "w", True),
        ]:
            self.eff_tree.heading(cid, text=txt)
            self.eff_tree.column(cid, width=ww, minwidth=50, anchor=anchor, stretch=stretch)
        self.eff_tree.tag_configure("effective", foreground=GREEN_T)
        self.eff_tree.tag_configure("not_loaded", foreground=RED)
        self.eff_tree.tag_configure("inactive", foreground=MUTED)
        self.eff_tree.tag_configure("stale", foreground=YELLOW_T)
        self.eff_tree.tag_configure("unclear", foreground=YELLOW_T)
        self.eff_tree.tag_configure("no_log", foreground=MUTED)
        eys = ttk.Scrollbar(eframe, orient="vertical", command=self.eff_tree.yview,
                            style="MM.Vertical.TScrollbar")
        self.eff_tree.configure(yscrollcommand=eys.set)
        self.eff_tree.pack(side="left", fill="both", expand=True)
        eys.pack(side="right", fill="y")

        # 底栏
        bottom = tk.Frame(r, bg=BG, height=30)
        bottom.pack(fill="x", padx=18, pady=(0, 10))
        self.progress = ttk.Progressbar(bottom, style="MM.Horizontal.TProgressbar", mode="determinate",
                                        maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.status_lbl = tk.Label(bottom, text="就绪", bg=BG, fg=MUTED, font=self.f_small, anchor="e")
        self.status_lbl.pack(side="right")
        self._render_welcome()

    def _setup_text_tags(self, t: tk.Text) -> None:
        t.tag_configure("h", foreground=TEXT, font=(FONT, 12, "bold"), spacing1=6, spacing3=6)
        t.tag_configure("sub", foreground=MUTED, font=self.f_small, spacing3=2)
        t.tag_configure("ok", foreground=GREEN_T, font=(FONT, 10, "bold"))
        t.tag_configure("warn", foreground=YELLOW_T, font=(FONT, 10, "bold"))
        t.tag_configure("info", foreground="#79c0ff", font=(FONT, 10, "bold"))
        t.tag_configure("err", foreground=RED, font=(FONT, 10, "bold"))
        t.tag_configure("body", foreground=TEXT, font=self.f_body, lmargin1=18, lmargin2=18)
        t.tag_configure("file", foreground=MUTED, font=self.f_mono_s, lmargin1=18, lmargin2=18)
        t.tag_configure("mono", foreground=MUTED, font=self.f_mono_s)

    def _setup_dnd(self) -> None:
        try:
            from modmaster import dnd as dnd_mod
            self.dnd_ok = bool(dnd_mod.enable_dnd(self.root, self.on_drop))
        except Exception:
            self.dnd_ok = False
        if self.dnd_ok:
            self.drop_hint.configure(text="✔ 已启用拖拽：直接把文件/文件夹拖进本窗口任意位置")
        else:
            self.drop_hint.configure(text="拖拽组件不可用：点击本区域或左侧按钮选择文件（同样一键导入）")

    # ------------------------------------------------------------------ 文本/日志
    def _log(self, msg: str) -> None:
        t = self.log_text
        t.configure(state="normal")
        ts = time.strftime("%H:%M:%S")
        t.insert("end", f"[{ts}] {msg}\n")
        t.see("end")
        t.configure(state="disabled")

    def _welcome_text(self) -> None:
        t = self.detail_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", "欢迎使用 ModMaster 👋\n", "h")
        t.insert("end", "只需一个软件：拖入 mod 或点「一键扫描并修复全部」，其余交给它。\n\n", "body")
        steps = [
            ("① 智能恢复（防撕裂 / 防变绿）", "旧哈希自动映射到 7.2；补全 VertexLimitRaise 顶点数 / 步长；识别并禁用重复冲突 INI；重排贴图槽位并按分支补全 ORFix 材质修复，缺少法线时生成平法线。"),
            ("② 一键导入", "把 zip / 文件夹 / .ini 拖进窗口：自动解压 → 识别单模/多模 → 修复 → 安装到 GIMI\\Mods；重名时询问覆盖 / 保留两个 / 跳过；同角色 Mod 已存在时会弹窗让你选择：禁用旧 Mod 并导入新的（不删文件、可随时切回）/ 删除旧 Mod 并导入新的 / 暂不导入 / 仍然导入。"),
            ("③ 修复全部", "「一键扫描并修复全部」会依次处理已安装的所有 mod；每个 mod 修复前自动备份，可单独回滚。"),
            ("④ 进入游戏", "修复后切回游戏按 F10 重载；或用右上角「F10 重载」/「启动游戏」。个别仍异常的旧模型可回滚后按报告排查。"),
            ("⑤ 报告与回滚 / 删除", "每次修复/导入都会生成 Markdown 报告（reports 目录）和专属备份（backups 目录），可一键还原；不用的 Mod 在列表选中后点「🗑 删除」（或按 Delete 键）移入 Mods\\_backups\\deleted_<名字>_<时间>\\，文件保留可手动恢复。"),
            ("⑥ 角色查重与生效检测", "「🧬 角色查重」列出同角色 / 同模型重复的 Mod，冲突组会标 ⚠，可选中想用的那份点「🔁 切换到此」一键切换（旧 Mod 只禁用不删除，可随时切回），也可禁用或删除多余的那份（删除只是移入 Mods\\_backups，可恢复）；「✅ 生效检测」读取游戏日志 d3d11_log.txt，告诉你每个 Mod 是否真的被加载生效、还是需要重启验证。识别不准时可选中 Mod 点「🏷 标记角色」手动指定角色（写入 .modmaster_state.json，不改 Mod 文件）。"),
            ("⑦ 多版本包（一个文件夹多个版本）", "同一个 Mod 的多个版本（如「ImmersiveTartaglia (v1) / (v2) / (v3) / (v4 - manual)」）导入时会自动合并为一个文件夹，各版本放进子文件夹，只启用其中一个（默认优先启用带 manual / 手动 的版本），不会同时启用导致游戏内撕裂；选中它点「🔀 切换版本」可随时换一版（只停用其它版本，不删除文件；弹窗里每个版本下方会列出它的游戏内按键）；如果该版本本身支持游戏内按键切换形态，启用它后进游戏按键即可。"),
            ("⑧ 游戏内按键说明", "支持在游戏里按键切换形态 / 样式的 Mod，选中它后点「⌨ 按键说明」，可以看到切换按键和每个按键的功能（比如「→ / ← 切换形态：Tartaglia → …」「5 切换 Shader 常亮」「Q 触发爆发」）；详情区也会直接列出当前启用版本的按键。"),
        ]
        for title, body in steps:
            t.insert("end", title + "\n", "info")
            t.insert("end", body + "\n\n", "body")
        t.insert("end", "提示：初次使用建议先点「一键扫描全部」看看问题清单，再点「一键扫描并修复全部」，然后到「🧬 角色查重」清理重复、到「✅ 生效检测」确认生效。\n", "sub")
        t.configure(state="disabled")

    def _render_welcome(self) -> None:
        self._welcome_text()
        self._log("ModMaster 已启动。")
        self._log(f"Mods 目录：{config.MODS_DIR}")
        self._log(f"备份目录：{config.BACKUP_ROOT}")
        self._log(f"报告目录：{config.REPORT_DIR}")

    def _render_actions(self, actions: list[dict], header: str = "", footer: str = "") -> None:
        t = self.detail_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if header:
            t.insert("end", header + "\n", "h")
        if not actions:
            t.insert("end", "✅ 未发现需要处理的问题。\n", "ok")
        for a in actions:
            applied = a.get("applied")
            sev = a.get("severity", "info")
            if applied:
                icon, tag = "✅", "ok"
            elif sev == "warn":
                icon, tag = "⚠️", "warn"
            elif sev == "fix":
                icon, tag = "🔧", "info"
            else:
                icon, tag = "ℹ️", "info"
            t.insert("end", f"{icon} [{a.get('rule', '')}] {a.get('title', '')}\n", tag)
            detail = str(a.get("detail", "") or "")
            if detail:
                t.insert("end", "   " + detail.replace("\n", "\n   ") + "\n", "body")
            files = a.get("files") or []
            if files:
                shown = ", ".join(files[:6]) + (f" 等 {len(files)} 个" if len(files) > 6 else "")
                t.insert("end", f"   文件：{shown}\n", "file")
            if a.get("error"):
                t.insert("end", f"   错误：{a['error']}\n", "err")
            t.insert("end", "\n")
        if footer:
            t.insert("end", footer + "\n", "sub")
        t.configure(state="disabled")

    def _render_mod_info(self, m: dict) -> None:
        st = m.get("stats", {})
        header = f"{'● 启用中' if m.get('enabled') else '○ 已禁用'} · {m['name']}"
        body = [
            f"位置：{m['path']}",
            f"活动 INI：{st.get('active_inis', 0)} 个 · 被禁 INI：{st.get('disabled_inis', 0)} 个 · 文件 {st.get('files', 0)} 个（{st.get('size_text', '?')}，贴图 {st.get('dds', 0)} 张）",
            f"上次修复：{m.get('last_fix') or '无记录'}",
        ]
        try:
            vs = pipeline.list_variants(m["path"], stats=False)
        except Exception:
            vs = []
        if vs:
            active_v = next((v["name"] for v in vs if v.get("enabled")), "")
            vtxt = "  /  ".join(f"{v['name']}{'（● 启用）' if v.get('enabled') else '（禁用）'}" for v in vs)
            body.append(f"版本（多版本包，共 {len(vs)} 个）：{vtxt}")
            body.append(f"当前启用版本：{active_v or '无（全部禁用）'} · 同一时间只启用一个版本；换一版用下方「🔀 切换版本」")
        try:
            keys = keybinds.scan_mod(m["path"])
        except Exception:
            keys = []
        if keys:
            body.append("")
            if vs:
                body.append("⌨ 游戏内按键（对当前启用版本生效，切回游戏后直接按键即可）：")
            else:
                body.append("⌨ 游戏内按键（切回游戏后直接按键即可）：")
            for e in keys:
                cond = f"（{e['condition_text']}）" if e.get("condition_text") else ""
                body.append(f"   【{e['key_text']}】  {e['text']}{cond}")
        t = self.detail_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", header + "\n", "h")
        t.insert("end", "\n".join(body) + "\n\n", "body")
        t.insert("end", "操作提示：\n", "info")
        t.insert("end", "· 「修复此 Mod」：执行哈希 / 撕裂结构 / INI 智能编辑 / ORFix 并生成报告\n", "body")
        t.insert("end", "· 「扫描此 Mod」：只读检查，列出所有待修与需注意项（不修改文件）\n", "body")
        t.insert("end", "· 「回滚 / 撤销导入」：修复过的 Mod 还原到修复前；导入的 Mod 则撤销导入（移入 Mods\\_backups，可恢复旧版本）\n", "body")
        t.insert("end", "· 「INI 编辑」：可视化修改该 Mod 的 INI，保存前自动备份\n", "body")
        t.insert("end", "· 「🔀 切换版本」：多版本包（一个文件夹内含多个版本）专用——启用所选的版本、禁用其余版本（不删除文件；只对多版本包可用）\n", "body")
        t.insert("end", "· 「⌨ 按键说明」：查看该 Mod 在游戏内的切换按键与功能（读取 INI 的 [Key...] 配置；支持游戏内按键切换形态的 Mod 才有）\n", "body")
        t.insert("end", "· 「🗑 删除」：不用的 Mod 整个移入 Mods\\_backups\\deleted_<名字>_<时间>\\（文件保留可手动恢复）；也可选中后按 Delete 键\n", "body")
        t.configure(state="disabled")

    # ------------------------------------------------------------------ 列表
    def refresh_mods(self, select: str | None = None) -> None:
        if self.busy:
            return
        def work():
            try:
                mods = pipeline.list_mods()
            except Exception as exc:
                self.q.put(("log", f"读取 Mod 列表失败：{exc}"))
                mods = []
            self.q.put(("mods", mods, select))
        threading.Thread(target=work, daemon=True).start()

    def _fill_tree(self) -> None:
        sel = self.tree.selection()
        keep = sel[0] if sel else self.selected
        query = self.search_var.get().strip().lower()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        enabled = disabled = 0
        issues_n = 0
        for m in self.mods:
            if query and query not in m["name"].lower():
                continue
            name = m["name"]
            st = m["stats"]
            if m.get("enabled"):
                enabled += 1
                state_txt = "● 启用"
            else:
                disabled += 1
                state_txt = "○ 禁用"
            issues = self.issue_counts.get(name, "—")
            if isinstance(issues, int) and issues > 0:
                issues_n += issues
            last = self.last_fix.get(name) or m.get("last_fix") or "—"
            tags = ["enabled" if m.get("enabled") else "disabled"]
            if str(issues).isdigit() and int(issues) > 0:
                tags.append("hasissue")
            if name in self.dup_conflicts:
                issues = "⚠同角色" if issues in ("—", 0) else f"{issues} · ⚠同角色"
                tags.append("hasissue")
            self.tree.insert("", "end", iid=name, values=(state_txt, name, st.get("active_inis", 0),
                                                           st.get("size_text", "?"), issues, last), tags=tuple(tags))
        self.list_title.configure(text=f"Mod 列表（{len(self.mods)} 个 · 启用 {enabled} · 禁用 {disabled}）")
        for k, v in (("total", f"{len(self.mods)} 个"), ("enabled", f"{enabled} 个"), ("disabled", f"{disabled} 个")):
            self.stat_labels[k].configure(text=v)
        try:
            self.stat_labels["issues"].configure(text=f"{issues_n} 项" if issues_n else "—")
            self.stat_labels["last"].configure(text=self.last_summary[:26])
        except Exception:
            pass
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
            self.tree.see(keep)
        elif self.mods:
            first = self.mods[0]["name"]
            if self.tree.exists(first):
                self.tree.selection_set(first)

    def _on_select(self, _event=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        name = sel[0]
        self.selected = name
        m = self.mods_by_name.get(name)
        self._update_toggle_btn()
        self._update_variant_btn()
        self._update_key_btn()
        if name in self.last_results:
            raw = self.last_results[name]
            self._render_actions(raw.get("actions", []), header=f"上次修复结果 · {name}",
                                 footer=f"备份：{raw.get('backup_dir') or '无（无需修改）'}\n报告：{raw.get('report_md', '—')}")
        elif name in self.scan_cache:
            acts = self.scan_cache[name]
            self._render_actions(acts, header=f"扫描结果 · {name}（尚未修复）",
                                 footer="点击上方「修复此 Mod」或左侧「一键扫描并修复全部」执行修复。")
        elif m:
            self._render_mod_info(m)

    def _update_toggle_btn(self) -> None:
        m = self.mods_by_name.get(self.selected or "")
        if m and m.get("enabled"):
            self.btn_toggle.configure(text="⏸ 禁用")
        else:
            self.btn_toggle.configure(text="▶ 启用")

    def _update_variant_btn(self) -> None:
        """多版本包才启用「🔀 切换版本」按钮。"""
        m = self.mods_by_name.get(self.selected or "")
        has = False
        if m:
            try:
                has = len(pipeline.list_variants(m["path"], stats=False)) >= 2
            except Exception:
                has = False
        try:
            self.btn_variant.configure(state="normal" if has else "disabled")
        except Exception:
            pass

    def _update_key_btn(self) -> None:
        """有游戏内 [Key...] 按键配置的 Mod 才启用「⌨ 按键说明」按钮。"""
        m = self.mods_by_name.get(self.selected or "")
        has = False
        if m:
            try:
                has = bool(keybinds.scan_mod(m["path"]))
            except Exception:
                has = False
        try:
            self.btn_keys.configure(state="normal" if has else "disabled")
        except Exception:
            pass

    # ------------------------------------------------------------------ 忙闲/进度
    def _set_busy(self, busy: bool, status: str = "") -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in self.action_buttons:
            try:
                b.configure(state=state)
            except Exception:
                pass
        if busy:
            self.progress.configure(value=0)
        if status:
            self.status_lbl.configure(text=status)

    def _set_progress(self, ratio: float | None, msg: str = "") -> None:
        if ratio is not None:
            self.progress.configure(value=max(0, min(100, ratio * 100)))
        if msg:
            self.status_lbl.configure(text=msg[:80])

    # ------------------------------------------------------------------ 队列处理
    def _poll(self) -> None:
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                try:
                    self._handle_event(item)
                except Exception:
                    self._log("事件处理异常：" + traceback.format_exc(limit=2))
        except queue.Empty:
            pass
        self.root.after(90, self._poll)

    def _handle_event(self, item: tuple) -> None:
        kind = item[0]
        if kind == "log":
            self._log(item[1])
        elif kind == "progress":
            _, stage, message, mod, ratio = item
            self._set_progress(ratio, message)
            if message:
                self._log(f"[{mod}] {message}" if mod else message)
        elif kind == "mods":
            self.mods = item[1]
            self.mods_by_name = {m["name"]: m for m in self.mods}
            self._fill_tree()
            if item[2] and self.tree.exists(item[2]):
                self.tree.selection_set(item[2])
                self.tree.see(item[2])
            self.refresh_health()
        elif kind == "health":
            if item[1] == self._health_gen:
                if item[2]:
                    self._on_dup_ready(item[2])
                if item[3]:
                    self._on_eff_ready(item[3])
        elif kind == "dup_delete_done":
            self._on_dup_delete_done(item[1], item[2])
        elif kind == "dup_switch_done":
            self._on_dup_switch_done(item[1], item[2], item[3])
        elif kind == "variant_done":
            self._on_variant_done(item[1], item[2], item[3])
        elif kind == "delete_done":
            self._on_delete_done(item[1], item[2])
        elif kind == "game_status":
            self.game_status = item[1]
            self._render_game_status()
        elif kind == "scan_done":
            self._on_scan_done(item[1])
        elif kind == "scan_one_done":
            self._on_scan_one_done(item[1], item[2])
        elif kind == "repair_all_done":
            self._on_repair_all_done(item[1])
        elif kind == "repair_one_done":
            self._on_repair_one_done(item[1])
        elif kind == "rollback_done":
            self._on_rollback_done(item[1], item[2])
        elif kind == "toggle_done":
            self._on_toggle_done(item[1], item[2])
        elif kind == "import_progress":
            pass
        elif kind == "ask_conflict":
            self._handle_conflict(item[1])
        elif kind == "ask_duplicate":
            self._handle_duplicate(item[1])
        elif kind == "imports_done":
            self._on_imports_done(item[1])
        elif kind == "toast":
            self.status_lbl.configure(text=str(item[1])[:80])
        elif kind == "game_done":
            ok, msg = item[1], item[2]
            self._log(msg)
            self.status_lbl.configure(text=msg[:80])
            if not ok:
                messagebox.showinfo("提示", msg, parent=self.root)
            self._refresh_game_status()
        elif kind == "reload_done":
            self._log(item[1])

    # ================================================================== 一键扫描 / 修复
    def _progress_cb(self, stage, message, mod="", ratio=None):
        self.q.put(("progress", stage, message, mod, ratio))

    def on_scan_all(self) -> None:
        if self.busy:
            return
        self._set_busy(True, "正在扫描全部 Mod…")
        self._log("—— 一键扫描全部 ——")
        if self.nb.index("current") != 1:
            pass
        def work():
            try:
                res = pipeline.scan_mods(progress=self._progress_cb)
            except Exception as exc:
                self.q.put(("log", f"扫描失败：{exc}"))
                res = {}
            self.q.put(("scan_done", res))
        threading.Thread(target=work, daemon=True).start()

    def _on_scan_done(self, res: dict[str, list[dict]]) -> None:
        self._set_busy(False, "扫描完成")
        self.scan_cache = res
        self.issue_counts = {}
        total_actions = 0
        lines = []
        summary_actions = []
        for name, acts in res.items():
            fixes = [a for a in acts if a.get("severity") == "fix"]
            warns = [a for a in acts if a.get("severity") == "warn" and not a.get("applied")]
            if acts:
                self.issue_counts[name] = len(fixes) + len(warns)
                total_actions += len(fixes) + len(warns)
                lines.append(f"{name}：待修 {len(fixes)} 项，需注意 {len(warns)} 项")
                summary_actions.extend([{**a, "title": f"{name} · {a.get('title', '')}"} for a in acts])
            else:
                self.issue_counts[name] = 0
        self.last_summary = f"扫描 {len(res)} 个 Mod，发现 {total_actions} 项"
        self._fill_tree()
        self._log(f"扫描完成：{len(res)} 个 Mod，发现 {total_actions} 项待处理。")
        for ln in lines:
            self._log("  " + ln)
        header = f"一键扫描完成 · {len(res)} 个 Mod · 发现 {total_actions} 项"
        footer = "扫描只读、未修改任何文件。点击左下「⚡ 一键扫描并修复全部」或先选中某个 Mod 点「🔧 修复此 Mod」。"
        if summary_actions:
            self._render_actions(summary_actions[:200], header=header, footer=footer)
        else:
            self._render_actions([], header=header, footer="所有 Mod 看起来都很健康 ✅")
        self.nb.select(0)

    def on_repair_all(self) -> None:
        if self.busy:
            return
        if not self.mods:
            messagebox.showinfo("提示", "Mods 目录里还没有 mod。请先导入一个 mod。", parent=self.root)
            return
        self._set_busy(True, "正在一键修复全部 Mod…")
        self._log("—— 一键扫描并修复全部 ——")
        self.q.put(("toast", "正在修复，请稍候…"))

        def work():
            try:
                results = pipeline.repair_all(progress=self._progress_cb)
            except Exception as exc:
                self.q.put(("log", f"修复失败：{traceback.format_exc(limit=3)}"))
                results = []
            self.q.put(("repair_all_done", results))
        threading.Thread(target=work, daemon=True).start()

    def _on_repair_all_done(self, results: list[dict]) -> None:
        self._set_busy(False, "全部修复完成")
        self.last_results = {}
        total_fixed = total_warn = total_err = changed_mods = 0
        all_actions = []
        for raw in results:
            name = raw.get("mod_name", "?")
            raw["mod_name"] = name
            self.last_results[name] = raw
            fixed = [a for a in raw.get("actions", []) if a.get("applied")]
            warns = [a for a in raw.get("actions", []) if a.get("severity") == "warn" and not a.get("applied")]
            total_fixed += len(fixed)
            total_warn += len(warns)
            total_err += len(raw.get("errors", []))
            if raw.get("changed_files") or raw.get("created_files"):
                changed_mods += 1
            self.issue_counts[name] = len(fixed) + len(warns)
            if fixed or warns:
                self.last_fix[name] = time.strftime("%m-%d %H:%M")
            if raw.get("actions"):
                all_actions.extend([{**a, "title": f"{name} · {a.get('title', '')}"} for a in raw.get("actions", [])])
                self._log(f"{name}：修复 {len(fixed)} 项，需注意 {len(warns)} 项，变更 {len(raw.get('changed_files', []))} 个文件")
            if raw.get("errors"):
                for e in raw["errors"]:
                    self._log(f"  ✖ {name}：{e}")
        self.last_summary = f"修复 {len(results)} 个 Mod，自动修复 {total_fixed} 项"
        self._fill_tree()
        self._log(f"一键修复完成：{changed_mods}/{len(results)} 个 Mod 有变更；自动修复 {total_fixed} 项，需注意 {total_warn} 项，错误 {total_err} 项。")
        # 汇总报告
        agg = {
            "ok": total_err == 0, "mod_name": "全部Mod", "mod_root": str(config.MODS_DIR), "backup_dir": "",
            "actions": all_actions,
            "applied": [a for a in all_actions if a.get("applied")],
            "changed_files": [], "created_files": [], "warnings": [], "errors": [],
            "before": {}, "after": {}, "duration": 0,
        }
        try:
            md_path, _js = pipeline.write_report(
                "一键修复", "全部Mod", agg,
                extra_lines=[f"- 处理 Mod：{len(results)} 个；有变更：{changed_mods} 个；自动修复：{total_fixed} 项；需注意：{total_warn} 项；错误：{total_err} 项",
                             "- 回滚：选中单个 Mod →「回滚 / 撤销导入」。"])
            self._log(f"汇总报告：{md_path}")
        except Exception as exc:
            md_path = ""
            self._log(f"写汇总报告失败：{exc}")
        header = f"一键修复完成 · {len(results)} 个 Mod · 自动修复 {total_fixed} 项 · 需注意 {total_warn} 项"
        footer = f"汇总报告：{md_path}" if md_path else ""
        if all_actions:
            self._render_actions(all_actions[:300], header=header, footer=footer)
        else:
            self._render_actions([], header=header, footer=footer or "所有 Mod 都无需修改 ✅")
        self.nb.select(0)
        self.refresh_mods()

    # ================================================================== 单个 Mod 操作
    def _require_selected(self) -> str | None:
        if not self.selected or self.selected not in self.mods_by_name:
            messagebox.showinfo("提示", "请先在列表里选中一个 Mod。", parent=self.root)
            return None
        return self.selected

    def on_scan_selected(self) -> None:
        name = self._require_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name[name]
        self._set_busy(True, f"正在扫描 {name}…")
        self._log(f"扫描 {name} …")
        def work():
            try:
                acts = pipeline.plan_mod(m["path"], progress=self._progress_cb)
            except Exception as exc:
                acts = [{"kind": "info", "rule": "SCAN-ERR", "title": "扫描失败", "detail": str(exc),
                         "files": [], "severity": "warn", "applied": False, "error": str(exc)}]
            self.q.put(("scan_one_done", name, acts))
        threading.Thread(target=work, daemon=True).start()

    def _on_scan_one_done(self, name: str, acts: list[dict]) -> None:
        self._set_busy(False, f"{name} 扫描完成")
        self.scan_cache[name] = acts
        fixes = [a for a in acts if a.get("severity") == "fix"]
        warns = [a for a in acts if a.get("severity") == "warn" and not a.get("applied")]
        self.issue_counts[name] = len(fixes) + len(warns)
        self._fill_tree()
        self._log(f"{name}：待修 {len(fixes)} 项，需注意 {len(warns)} 项")
        self._render_actions(acts, header=f"扫描结果 · {name}（只读，未修改）",
                             footer="点击「🔧 修复此 Mod」执行修复。")
        try:
            self.tree.selection_set(name)
        except Exception:
            pass
        self.nb.select(0)

    def on_repair_selected(self) -> None:
        name = self._require_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name[name]
        self._set_busy(True, f"正在修复 {name}…")
        self._log(f"开始修复 {name} …")
        def work():
            try:
                raw = pipeline.repair_mod(m["path"], progress=self._progress_cb)
            except Exception as exc:
                raw = {"ok": False, "mod_name": name, "mod_root": m["path"], "backup_dir": "", "actions": [],
                       "applied": [], "changed_files": [], "created_files": [], "warnings": [],
                       "errors": [f"{type(exc).__name__}: {exc}"], "before": {}, "after": {}, "duration": 0}
            self.q.put(("repair_one_done", raw))
        threading.Thread(target=work, daemon=True).start()

    def _on_repair_one_done(self, raw: dict) -> None:
        name = raw.get("mod_name", "?")
        self._set_busy(False, f"{name} 修复完成")
        self.last_results[name] = raw
        self.scan_cache.pop(name, None)
        fixed = [a for a in raw.get("actions", []) if a.get("applied")]
        warns = [a for a in raw.get("actions", []) if a.get("severity") == "warn" and not a.get("applied")]
        self.issue_counts[name] = len(fixed) + len(warns)
        if fixed or warns:
            self.last_fix[name] = time.strftime("%m-%d %H:%M")
        self.last_summary = f"{name}：修复 {len(fixed)} 项"
        self._fill_tree()
        self._log(f"{name} 修复完成：自动修复 {len(fixed)} 项，需注意 {len(warns)} 项，变更 {len(raw.get('changed_files', []))} 个文件，耗时 {raw.get('duration', 0)}s")
        if raw.get("report_md"):
            self._log(f"报告：{raw['report_md']}")
        for e in raw.get("errors", []):
            self._log(f"✖ {e}")
        footer = (f"备份：{raw.get('backup_dir') or '无（无需修改）'}\n"
                  f"报告：{raw.get('report_md', '—')}\n"
                  f"提示：切回游戏按 F10 重载；若效果异常可点「回滚 / 撤销导入」。")
        self._render_actions(raw.get("actions", []), header=f"修复结果 · {name}", footer=footer)
        try:
            self.tree.selection_set(name)
        except Exception:
            pass
        self.nb.select(0)
        self.refresh_mods(select=name)

    def on_toggle_selected(self) -> None:
        name = self._require_selected()
        if name and not self.busy:
            self._toggle_mod(name)

    def _toggle_mod(self, name: str) -> None:
        m = self.mods_by_name.get(name)
        if not m or self.busy:
            return
        try:
            from modmaster import importer
        except Exception as exc:
            messagebox.showerror("错误", f"导入模块不可用：{exc}", parent=self.root)
            return
        self._set_busy(True, f"正在{'禁用' if m.get('enabled') else '启用'} {name}…")
        def work():
            try:
                res = importer.set_enabled(m["path"], not m.get("enabled"))
            except Exception as exc:
                res = {"ok": False, "message": str(exc), "changed": []}
            self.q.put(("toggle_done", name, res))
        threading.Thread(target=work, daemon=True).start()

    def _on_toggle_done(self, name: str, res: dict) -> None:
        self._set_busy(False, res.get("message", ""))
        self._log(f"{name}：{res.get('message', '')}")
        if not res.get("ok"):
            messagebox.showwarning("提示", res.get("message", "操作失败"), parent=self.root)
        self.scan_cache.pop(name, None)
        self.refresh_mods(select=name)

    # ================================================================== 角色查重 / 生效检测
    def refresh_health(self) -> None:
        """后台刷新「角色查重」与「生效检测」（同一代只采纳最新一次结果）。"""
        self._health_gen += 1
        gen = self._health_gen
        def work():
            dup = eff = None
            try:
                dup = chars.scan_duplicates(config.MODS_DIR)
            except Exception as exc:
                self.q.put(("log", f"角色查重失败：{exc}"))
            try:
                eff = effective.check_effective(config.MODS_DIR)
            except Exception as exc:
                self.q.put(("log", f"生效检测失败：{exc}"))
            self.q.put(("health", gen, dup, eff))
        threading.Thread(target=work, daemon=True).start()

    def on_refresh_dup(self) -> None:
        if self.busy:
            return
        self.dup_summary_lbl.configure(text="角色查重：正在检测…")
        self.refresh_health()

    def on_refresh_eff(self) -> None:
        if self.busy:
            return
        self.eff_summary_lbl.configure(text="生效检测：正在读取游戏日志…")
        self.refresh_health()

    def _on_dup_ready(self, info: dict) -> None:
        self.dup_info = info
        conflicts: set[str] = set()
        for g in info.get("groups", []):
            enabled = [m for m in g.get("members", []) if m.get("enabled")]
            if len(enabled) >= 2:
                conflicts.update(m.get("name", "") for m in enabled)
        self.dup_conflicts = conflicts
        self._fill_dup_tree(info)
        if self.mods:
            self._fill_tree()

    def _fill_dup_tree(self, info: dict) -> None:
        t = self.dup_tree
        for iid in t.get_children():
            t.delete(iid)
        groups = info.get("groups", [])
        s = info.get("summary", {})
        for gi, g in enumerate(groups):
            members = g.get("members", [])
            en = [m for m in members if m.get("enabled")]
            conflict = len(en) >= 2
            gid = f"g::{gi}"
            title = ("⚠ " if conflict else "· ") + str(g.get("title") or g.get("char_name") or "未识别角色")
            note = "；".join(g.get("reasons", [])[:2]) or "同角色多份"
            if conflict:
                note += " —— 同时启用 2 份以上会互相覆盖，请禁用或删除多余的那份（或用「🔁 切换到此」一键切换）"
            else:
                note += " —— 仅 1 份启用，合规"
            t.insert("", "end", iid=gid, text=title, values=("冲突" if conflict else "合规", "", note),
                     tags=("grpconflict" if conflict else "grp",), open=True)
            for m in members:
                enabled = bool(m.get("enabled"))
                name = m.get("name", "")
                if conflict and enabled:
                    advice, mtag = "建议禁用或删除（同时启用会冲突）", ("conflict",)
                elif conflict:
                    advice, mtag = "已禁用（合规）", ("disabled",)
                elif enabled:
                    advice, mtag = "当前唯一启用", ("enabled",)
                else:
                    advice, mtag = "已禁用", ("disabled",)
                t.insert(gid, "end", iid=f"m::{name}", text="   " + name,
                         values=("● 启用" if enabled else "○ 禁用", m.get("size_text", "—"), advice),
                         tags=mtag)
        if not groups:
            t.insert("", "end", iid="empty",
                     text="✅ 未发现同角色 / 同模型重复的 Mod（每个角色只有一份）",
                     values=("", "", "一个角色一份，符合“一个 Mod 原则”"), tags=("enabled",))
        self.dup_summary_lbl.configure(
            text=(f"角色查重：已识别 {s.get('identified', 0)}/{s.get('mods', 0)} 个 Mod · "
                  f"重复组 {s.get('duplicate_groups', len(groups))} · "
                  f"冲突组（同时启用≥2 份）{s.get('conflict_groups', 0)}"))

    def _on_eff_ready(self, info: dict) -> None:
        self.eff_info = info
        t = self.eff_tree
        for iid in t.get_children():
            t.delete(iid)
        for m in info.get("mods", []):
            st = m.get("status", "")
            stale = bool(m.get("stale")) and st == "effective"
            text = effective.STATUS_TEXT.get(st, st)
            if stale:
                text += " · 需重启验证"
            t.insert("", "end", iid=m.get("name", ""),
                     values=(text, m.get("name", ""), m.get("char", "—") or "—",
                             "；".join(m.get("reasons", [])[:3])), tags=("stale" if stale else st,))
        s = info.get("summary", {})
        sess = info.get("session") or {}
        if info.get("log_ok"):
            log_txt = f"日志会话 {sess.get('start', '?')}（{sess.get('lines', 0)} 行 / 共 {sess.get('sessions', 1)} 次启动）"
        else:
            log_txt = f"未找到游戏日志 {effective.log_path()}（先启动一次游戏再检测）"
        tail = f" · 待重启验证 {s['stale']} 个" if s.get("stale") else ""
        self.eff_summary_lbl.configure(
            text=(f"生效检测：{log_txt} · 启用 {s.get('enabled', 0)} · 生效 {s.get('effective', 0)} · "
                  f"未加载 {s.get('not_loaded', 0)} · 已禁用 {s.get('inactive', 0)}{tail}"))

    def _dup_selected(self) -> str | None:
        sel = self.dup_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在「角色查重」页签里选中一个 Mod 行。", parent=self.root)
            return None
        iid = sel[0]
        if not iid.startswith("m::"):
            messagebox.showinfo("提示", "请选中角色标题下面的具体 Mod 行（不要选整组标题行）。", parent=self.root)
            return None
        return iid[len("m::"):]

    def on_dup_open(self) -> None:
        name = self._dup_selected()
        if not name:
            return
        m = self.mods_by_name.get(name)
        try:
            os.startfile(m["path"] if m else str(config.MODS_DIR / name))
        except Exception as exc:
            messagebox.showwarning("提示", f"无法打开目录：{exc}", parent=self.root)

    def on_dup_toggle(self) -> None:
        name = self._dup_selected()
        if name:
            self._toggle_mod(name)

    def on_dup_mark(self) -> None:
        """手动标记 / 修正某个 Mod 的角色（写入 .modmaster_state.json 的 char_override）。"""
        name = self._dup_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name.get(name)
        if not m:
            self.refresh_mods()
            return
        try:
            cur = chars.get_character_override(m["path"])
        except Exception:
            cur = None
        try:
            res = chars.identify([name], root=m["path"])
        except Exception:
            res = {}
        auto_label = res.get("label") or "未识别角色"
        auto_conf = {"high": "高", "medium": "中", "low": "低", "none": "—"}.get(res.get("confidence", ""), "—")
        dlg = tk.Toplevel(self.root)
        dlg.title("标记角色")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        w, h = 600, 440
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.resizable(False, False)
        tk.Label(dlg, text="🏷  标记这个 Mod 的角色", bg=BG, fg=TEXT,
                 font=(FONT, 14, "bold")).pack(pady=(16, 4))
        tk.Label(dlg, text=f"Mod：{name}", bg=BG, fg=TEXT, font=self.f_body).pack(anchor="w", padx=30)
        cur_txt = "当前：自动识别（未手动标记）"
        if cur:
            cch = next((c for c in chars.CHARACTERS if c["id"] == cur), None)
            cur_txt = f"当前：手动标记为「{cch['cn']} {cch['en']}」" if cch else f"当前：手动标记为 {cur}"
        tk.Label(dlg, text=f"自动识别结果：{auto_label}（置信度 {auto_conf}）\n{cur_txt}",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left",
                 wraplength=w - 60).pack(anchor="w", padx=30, pady=(6, 3))
        tk.Label(dlg,
                 text="识别不准时在这里手动指定角色：标记后「角色查重」与「生效检测」都按这个角色计算，\n"
                      "写入 Mod 目录的 .modmaster_state.json（char_override），不改 Mod 文件本身；\n"
                      "以后想恢复自动识别，选「（清除手动标记）」保存即可。",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left",
                 wraplength=w - 60).pack(anchor="w", padx=30, pady=(2, 10))
        opts = [f"{c['cn']}  {c['en']}" for c in sorted(chars.CHARACTERS, key=lambda c: c["cn"])]
        clear_txt = "（清除手动标记）"
        cur_opt = clear_txt
        if cur:
            cch = next((c for c in chars.CHARACTERS if c["id"] == cur), None)
            if cch:
                cur_opt = f"{cch['cn']}  {cch['en']}"
        var = tk.StringVar(value=cur_opt)
        row = tk.Frame(dlg, bg=BG)
        row.pack(fill="x", padx=30)
        tk.Label(row, text="角色：", bg=BG, fg=TEXT, font=self.f_body).pack(side="left")
        ttk.Combobox(row, textvariable=var, values=[clear_txt] + opts, state="readonly",
                     width=34, style="MM.TCombobox").pack(side="left", padx=(6, 0), fill="x", expand=True)
        result: dict = {"v": None}

        def choose(val):
            result["v"] = val
            dlg.destroy()

        def do_save():
            choose(var.get())

        box2 = tk.Frame(dlg, bg=BG)
        box2.pack(fill="x", padx=30, pady=(14, 12))
        self._btn(box2, "✅ 保存标记", do_save, kind="primary", pady=9, track=False).pack(fill="x", pady=2)
        self._btn(box2, "取消", lambda: choose(None), kind="ghost", pady=7, track=False).pack(fill="x", pady=2)
        dlg.protocol("WM_DELETE_WINDOW", lambda: choose(None))
        self.root.wait_window(dlg)
        chosen = result["v"]
        if chosen is None:
            return
        cid = None
        label = chosen
        if chosen and not chosen.startswith("（"):
            cch = next((c for c in chars.CHARACTERS if f"{c['cn']}  {c['en']}" == chosen), None)
            cid = cch["id"] if cch else None
            label = f"{cch['cn']} {cch['en']}" if cch else chosen
        try:
            chars.set_character_override(m["path"], cid)
        except Exception as exc:
            messagebox.showwarning("提示", f"保存失败：{exc}", parent=self.root)
            return
        if cid:
            self._log(f"标记角色：{name} → {label}（已写入 .modmaster_state.json）")
            self.status_lbl.configure(text=f"已将「{name}」标记为 {label}"[:90])
        else:
            self._log(f"已清除角色标记：{name}（恢复自动识别）")
            self.status_lbl.configure(text=f"已清除「{name}」的角色标记"[:90])
        self.refresh_health()

    def on_dup_switch(self) -> None:
        """把同角色里选中的 Mod 切成当前启用：启用它并禁用同组其它启用项（不删除任何文件）。"""
        name = self._dup_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name.get(name)
        if not m:
            self.refresh_mods()
            return
        others: list[str] = []
        for g in (self.dup_info or {}).get("groups", []):
            members = g.get("members", [])
            if any(x.get("name") == name for x in members):
                others = [x.get("name", "") for x in members
                          if x.get("name") and x.get("name") != name and x.get("enabled")]
                break
        if not others and m.get("enabled"):
            self._log(f"「{name}」已是当前唯一启用的同角色 Mod，无需切换。")
            return
        ask = (f"切换到「{name}」吗？\n\n"
               f"· 将启用：{name}\n"
               + (f"· 将禁用同角色的旧 Mod：{'、'.join(others)}（只停用，文件保留）\n" if others else "")
               + "· 不删除任何文件，之后可随时在列表里或本页签再切回来\n"
               "· 切换后切回游戏按 F10 重载生效\n\n确定切换？")
        if not messagebox.askyesno("切换同角色 Mod", ask, parent=self.root):
            return
        self._set_busy(True, f"正在切换到 {name}…")
        self._log(f"切换同角色 Mod → {name}（禁用：{', '.join(others) or '无'}）")
        def work():
            res_list: list[tuple[str, dict]] = []
            try:
                from modmaster import importer
                for other in others:
                    om = self.mods_by_name.get(other)
                    if om:
                        res_list.append((other, importer.set_enabled(om["path"], False)))
                tm = self.mods_by_name.get(name)
                if tm and not tm.get("enabled"):
                    res_list.append((name, importer.set_enabled(tm["path"], True)))
            except Exception as exc:
                res_list.append((name, {"ok": False, "message": str(exc)}))
            self.q.put(("dup_switch_done", name, others, res_list))
        threading.Thread(target=work, daemon=True).start()

    def _on_dup_switch_done(self, name: str, others: list[str], res_list: list[tuple[str, dict]]) -> None:
        self._set_busy(False, "切换完成")
        ok = True
        for who, res in res_list:
            self._log(f"切换 · {who}：{res.get('message', '')}")
            if not res.get("ok"):
                ok = False
                messagebox.showwarning("提示", f"{who}：{res.get('message', '切换失败')}", parent=self.root)
        if ok:
            txt = f"已切换到「{name}」" + (f"（已禁用：{'、'.join(others)}，文件保留，可随时切回）" if others else "")
            self.status_lbl.configure(text=txt[:90])
            self._log(txt + "；切回游戏按 F10 重载")
        self.scan_cache.pop(name, None)
        for o in others:
            self.scan_cache.pop(o, None)
        self.refresh_mods(select=name)

    def on_show_keys(self) -> None:
        """查看该 Mod 在游戏内的切换按键与功能（读取启用 INI 的 [Key...] 节，只读）。"""
        name = self._require_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name[name]
        try:
            entries = keybinds.scan_mod(m["path"])
        except Exception:
            entries = []
        try:
            vs = pipeline.list_variants(m["path"], stats=False)
        except Exception:
            vs = []
        dlg = tk.Toplevel(self.root)
        dlg.title("游戏内切换按键")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        w = 760
        n = max(1, len(entries))
        extra = 0
        for e in entries:
            tg = next((t for t in e.get("targets", []) if t["var"] == e["var"]), None)
            if tg and tg.get("labels") and tg["labels"] != ["关", "开"]:
                extra += 24
        h = min(820, 236 + 70 * n + extra + (34 if (vs and entries) else 0))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.resizable(False, False)
        tk.Label(dlg, text="⌨  游戏内切换按键", bg=BG, fg=TEXT, font=(FONT, 14, "bold")).pack(pady=(16, 4))
        tk.Label(dlg, text=f"Mod：{name}", bg=BG, fg=TEXT, font=self.f_body).pack(anchor="w", padx=30)
        tk.Label(dlg,
                 text="下面这些按键在游戏窗口里生效（读取自 Mod 的 INI [Key...] 配置）：切到该角色后按键即可切换，屏幕会即时变化。",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left", wraplength=w - 60).pack(anchor="w", padx=30, pady=(4, 8))
        if vs and entries:
            cur = next((v["name"] for v in vs if v.get("enabled")), "")
            if cur:
                tk.Label(dlg,
                         text=f"当前启用版本：{cur} · 多版本包不同版本的按键可能不同，这里显示的是当前启用版本的按键",
                         bg=BG, fg=YELLOW_T, font=self.f_small, justify="left", wraplength=w - 60).pack(anchor="w", padx=30, pady=(0, 8))
        if not entries:
            box = tk.Frame(dlg, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            box.pack(fill="x", padx=30, pady=(0, 10))
            tk.Label(box,
                     text="这个 Mod 当前启用的 INI 里没有 [Key...] 按键配置。\n"
                          "（有些 Mod 由技能 / 形态自动切换，不需要按键；也可能是写在了其它 INI 或插件里。）",
                     bg=CARD, fg=MUTED, font=self.f_body, justify="left").pack(anchor="w", padx=14, pady=14)
        else:
            box = tk.Frame(dlg, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            box.pack(fill="x", padx=30, pady=(0, 10))
            for ei, e in enumerate(entries):
                row = tk.Frame(box, bg=CARD)
                row.pack(fill="x", padx=12, pady=(10 if ei == 0 else 8, 0))
                tk.Label(row, text=f" {e['key_text']} ", bg=CARD2, fg=ACCENT,
                         font=(FONT, 12, "bold"), padx=6, pady=2).pack(side="left", anchor="n")
                tk.Label(row, text=e["text"], bg=CARD, fg=TEXT, font=(FONT, 11, "bold"),
                         anchor="w", justify="left", wraplength=w - 180).pack(side="left", padx=(10, 0))
                details = [f"类型：{e['type_text'] or '—'}", f"变量：{e['var']}"]
                tgt = next((t for t in e.get("targets", []) if t["var"] == e["var"]), None)
                if e.get("condition_text"):
                    details.append(f"仅当：{e['condition_text']}")
                details.append(f"来源：{e['source']}")
                tk.Label(box, text="        " + "   ·   ".join(details), bg=CARD, fg=MUTED,
                         font=self.f_small, anchor="w", justify="left", wraplength=w - 90).pack(fill="x", padx=12, pady=(0, 2))
                if tgt and tgt.get("labels") and tgt["labels"] != ["关", "开"]:
                    vtxt = " · ".join(f"{v} = {lb}" for v, lb in zip(tgt["values"], tgt["labels"]))
                    tk.Label(box, text="        取值：" + vtxt, bg=CARD, fg=MUTED,
                             font=self.f_small, anchor="w", justify="left", wraplength=w - 90).pack(fill="x", padx=12, pady=(0, 2))
            tk.Label(box, text="", bg=CARD).pack(pady=2)
        tk.Label(dlg,
                 text="说明：按键只对该角色生效（条件含“该角色出战时”的，需正在使用该角色）；按键切换即时生效，不需要按 F10。",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left", wraplength=w - 60).pack(anchor="w", padx=30, pady=(0, 6))
        def close():
            dlg.destroy()
        box2 = tk.Frame(dlg, bg=BG)
        box2.pack(fill="x", padx=30, pady=(0, 12))
        self._btn(box2, "关闭", close, kind="ghost", pady=7, track=False).pack(fill="x")
        dlg.protocol("WM_DELETE_WINDOW", close)
        self.root.wait_window(dlg)

    def on_switch_variant(self) -> None:
        """多版本包：弹窗选一个版本启用，其余版本禁用（不删除任何文件）。"""
        name = self._require_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name[name]
        try:
            vs = pipeline.list_variants(m["path"])
        except Exception as exc:
            messagebox.showwarning("提示", f"读取版本列表失败：{exc}", parent=self.root)
            return
        if len(vs) < 2:
            messagebox.showinfo("提示", "这个 Mod 不是多版本包（没有可切换的子版本）。", parent=self.root)
            return
        cur = next((v["name"] for v in vs if v.get("enabled")), "")
        dlg = tk.Toplevel(self.root)
        dlg.title("切换 Mod 版本")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        w = 660
        h = min(840, 268 + 66 * len(vs))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.resizable(False, False)
        tk.Label(dlg, text="🔀  这个 Mod 是同一角色的多版本包", bg=BG, fg=TEXT,
                 font=(FONT, 14, "bold")).pack(pady=(16, 4))
        tk.Label(dlg, text=f"Mod：{name}（一个文件夹内含 {len(vs)} 个版本）", bg=BG, fg=TEXT,
                 font=self.f_body).pack(anchor="w", padx=30)
        tk.Label(dlg,
                 text="同一时间只启用一个版本：多个版本同时启用会互相覆盖，游戏里会撕裂 / 错乱。\n"
                      "切换只停用其它版本、不删除任何文件；每个版本下方的「按键」是该版本在游戏内的切换按键，"
                      "如果它本身支持游戏内按键切换形态，启用后进游戏按键即可（也可点主界面「⌨ 按键说明」看详细功能）。",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left",
                 wraplength=w - 60).pack(anchor="w", padx=30, pady=(4, 8))
        box = tk.Frame(dlg, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill="x", padx=30, pady=(0, 8))
        var = tk.StringVar(value=cur or vs[0]["name"])
        for v in vs:
            item = tk.Frame(box, bg=CARD)
            item.pack(fill="x", padx=10, pady=4)
            row = tk.Frame(item, bg=CARD)
            row.pack(fill="x")
            tk.Radiobutton(row, variable=var, value=v["name"], bg=CARD, fg=TEXT,
                           activebackground=CARD, activeforeground=TEXT, selectcolor=CARD2,
                           highlightthickness=0, bd=0, cursor="hand2").pack(side="left")
            st = "● 启用中" if v.get("enabled") else "○ 已禁用"
            tk.Label(row, text=f"{v['name']}   ·   {st}   ·   {v.get('size_text', '?')}",
                     bg=CARD, fg=TEXT, font=self.f_body, anchor="w").pack(side="left", padx=(2, 0))
            if v["name"] == cur:
                tk.Label(row, text="（当前）", bg=CARD, fg=GREEN_T, font=self.f_small).pack(side="left", padx=(6, 0))
            try:
                ksum = keybinds.variant_summary(Path(v["path"]))
            except Exception:
                ksum = ""
            if ksum:
                tk.Label(item, text="       按键：" + ksum, bg=CARD, fg=MUTED, font=self.f_small,
                         anchor="w", justify="left", wraplength=w - 110).pack(fill="x")
            else:
                tk.Label(item, text="       按键：无（这个版本没有游戏内按键切换）", bg=CARD, fg=MUTED,
                         font=self.f_small, anchor="w").pack(fill="x")
        result: dict = {"v": None}
        def choose(val):
            result["v"] = val
            dlg.destroy()
        def do_switch():
            target = var.get()
            if not target:
                return
            if target == cur and sum(1 for v in vs if v.get("enabled")) == 1:
                messagebox.showinfo("提示", f"「{target}」已经处于启用状态。", parent=dlg)
                return
            choose(target)
        box2 = tk.Frame(dlg, bg=BG)
        box2.pack(fill="x", padx=30, pady=(0, 12))
        self._btn(box2, "✅ 启用所选版本（其它版本禁用，不删除文件）", do_switch,
                  kind="primary", pady=9, track=False).pack(fill="x", pady=2)
        self._btn(box2, "取消", lambda: choose(None), kind="ghost", pady=7, track=False).pack(fill="x", pady=2)
        dlg.protocol("WM_DELETE_WINDOW", lambda: choose(None))
        self.root.wait_window(dlg)
        chosen = result["v"]
        if not chosen:
            return
        self._set_busy(True, f"正在切换 {name} 的版本…")
        self._log(f"切换版本：{name} → {chosen}")
        def work():
            try:
                res = pipeline.switch_variant(m["path"], chosen)
            except Exception as exc:
                res = {"ok": False, "message": str(exc)}
            self.q.put(("variant_done", name, chosen, res))
        threading.Thread(target=work, daemon=True).start()

    def _on_variant_done(self, name: str, chosen: str, res: dict) -> None:
        self._set_busy(False, "版本切换完成")
        self._log(f"{name}：{res.get('message', '')}")
        if not res.get("ok"):
            messagebox.showwarning("提示", res.get("message", "切换版本失败"), parent=self.root)
        else:
            txt = f"已切换版本：{name} → {chosen}（切回游戏按 F10 重载）"
            self.status_lbl.configure(text=txt[:90])
            self._log(txt)
        self.scan_cache.pop(name, None)
        self.refresh_mods(select=name)

    def on_dup_delete(self) -> None:
        name = self._dup_selected()
        if not name or self.busy:
            return
        if not (config.MODS_DIR / name).is_dir():
            self.refresh_mods()
            return
        ask = (f"确定把「{name}」从 Mods 目录删除吗？\n\n"
               f"· 文件不会真的丢失：整个 Mod 会移到 Mods\\_backups\\deleted_{name}_<时间>\\，可手动恢复\n"
               "· 同角色的其它版本不受影响；删除后请切回游戏按 F10 重载\n\n确定删除？")
        if not messagebox.askyesno("删除所选 Mod", ask, parent=self.root):
            return
        self._set_busy(True, f"正在删除 {name}…")
        def work():
            try:
                res = pipeline.delete_mod(name)
            except Exception as exc:
                res = {"ok": False, "message": str(exc)}
            self.q.put(("dup_delete_done", name, res))
        threading.Thread(target=work, daemon=True).start()

    def _on_dup_delete_done(self, name: str, res: dict) -> None:
        self._set_busy(False, res.get("message", ""))
        self._log(f"删除 Mod：{res.get('message', '')}")
        if not res.get("ok"):
            messagebox.showwarning("提示", res.get("message", "删除失败"), parent=self.root)
            return
        self.mods = [m for m in self.mods if m["name"] != name]
        self.mods_by_name.pop(name, None)
        for d in (self.issue_counts, self.last_fix, self.scan_cache, self.last_results):
            d.pop(name, None)
        self.refresh_mods()

    # ------------------------------------------------------------------ 主列表：删除 Mod
    def on_delete_selected(self) -> None:
        """主列表手动删除选中的 Mod：整个目录移到 Mods\\_backups\\deleted_<名字>_<时间>（文件保留可恢复）。"""
        name = self._require_selected()
        if not name or self.busy:
            return
        if not (config.MODS_DIR / name).is_dir():
            self.refresh_mods()
            return
        m = self.mods_by_name.get(name, {}) or {}
        st = m.get("stats", {}) or {}
        ask = (f"确定把「{name}」从 Mods 目录删除吗？\n\n"
               f"· 文件不会真的丢失：整个 Mod（{st.get('size_text', '?')}）会移到 Mods\\_backups\\deleted_{name}_<时间>\\，想找回手动移回即可\n"
               "· 只删这个 Mod 的目录，同角色其它版本和其它 Mod 都不受影响\n"
               "· 删除后切回游戏按 F10 重载（或点软件右上角「F10 重载」）\n\n"
               "确定删除？")
        if not messagebox.askyesno("删除 Mod", ask, parent=self.root):
            return
        self._set_busy(True, f"正在删除 {name}…")
        self._log(f"删除 Mod {name} …")
        def work():
            try:
                res = pipeline.delete_mod(name)
            except Exception as exc:
                res = {"ok": False, "message": str(exc)}
            self.q.put(("delete_done", name, res))
        threading.Thread(target=work, daemon=True).start()

    def _on_delete_done(self, name: str, res: dict) -> None:
        self._set_busy(False, res.get("message", ""))
        self._log(f"删除 Mod：{res.get('message', '')}")
        if not res.get("ok"):
            messagebox.showwarning("提示", res.get("message", "删除失败"), parent=self.root)
            return
        self.mods = [m for m in self.mods if m["name"] != name]
        self.mods_by_name.pop(name, None)
        for d in (self.issue_counts, self.last_fix, self.scan_cache, self.last_results):
            d.pop(name, None)
        self.dup_conflicts.discard(name)
        self._render_actions([], header=f"已删除 · {name}",
                             footer=f"{res.get('message', '')}。\n文件仍在 Mods\\_backups 里，可手动移回恢复；回游戏按 F10 重载。")
        self.nb.select(0)
        self.refresh_mods()

    def on_open_gimi_dir(self) -> None:
        try:
            os.startfile(str(config.GIMI_DIR))
        except Exception as exc:
            messagebox.showwarning("提示", f"无法打开目录：{exc}", parent=self.root)

    def on_rollback_selected(self) -> None:
        name = self._require_selected()
        if not name or self.busy:
            return
        m = self.mods_by_name[name]
        found = pipeline.latest_backup_for(m["path"])
        if not found:
            messagebox.showinfo("提示", f"{name} 没有可回滚的备份（可能尚未修复过）。", parent=self.root)
            return
        if found[1].get("type") == "import":
            ask = (f"确定撤销对 {name} 的导入吗？\n（该 Mod 会被移入 Mods\\_backups，不删除文件；"
                   "若导入时覆盖了旧版本，会同时恢复旧版本）")
        else:
            ask = f"确定把 {name} 恢复到上一次修复前的状态吗？\n（修复时新建的报告/平法线等文件会被移除）"
        if not messagebox.askyesno("确认回滚", ask, parent=self.root):
            return
        self._set_busy(True, f"正在回滚 {name}…")
        def work():
            try:
                res = pipeline.rollback_mod(m["path"])
            except Exception as exc:
                res = {"ok": False, "message": str(exc), "restored": [], "removed": []}
            self.q.put(("rollback_done", name, res))
        threading.Thread(target=work, daemon=True).start()

    def _on_rollback_done(self, name: str, res: dict) -> None:
        self._set_busy(False, res.get("message", ""))
        self._log(f"{name} 回滚：{res.get('message', '')}")
        self.last_results.pop(name, None)
        self.scan_cache.pop(name, None)
        self.issue_counts.pop(name, None)
        self.last_fix.pop(name, None)
        if res.get("ok"):
            if res.get("kind") == "import":
                footer = f"{res.get('message', '')}。\n切回游戏按 F10 重载。"
            else:
                footer = f"还原 {len(res.get('restored', []))} 个文件，移除 {len(res.get('removed', []))} 个新建文件。\n切回游戏按 F10 重载。"
            self._render_actions([], header=f"已回滚 · {name}",
                                 footer=footer)
        else:
            messagebox.showwarning("提示", res.get("message", "回滚失败"), parent=self.root)
        self.refresh_mods(select=name)

    # ================================================================== 导入
    def on_choose_files(self) -> None:
        if self.busy:
            return
        paths = filedialog.askopenfilenames(
            parent=self.root, title="选择 mod 文件（可多选）",
            filetypes=[("Mod 压缩包 / INI", "*.zip *.7z *.rar *.ini"), ("所有文件", "*.*")])
        if paths:
            self.on_drop(list(paths))

    def on_choose_folder(self) -> None:
        if self.busy:
            return
        d = filedialog.askdirectory(parent=self.root, title="选择 mod 文件夹（包含 .ini 的目录）")
        if d:
            self.on_drop([d])

    def on_drop(self, paths: list[str]) -> None:
        if self.busy:
            self.status_lbl.configure(text="正在处理中，请稍候…")
            return
        cleaned: list[str] = []
        for p in paths:
            p = str(p).strip().strip('"')
            if not p:
                continue
            pp = Path(p)
            if pp.is_file() and pp.suffix.lower() == ".ini":
                # 单拖一个 INI：按它所在的 mod 目录导入
                pp = pp.parent
            if pp.exists():
                cleaned.append(str(pp))
        if not cleaned:
            return
        self._start_import(cleaned)

    def _start_import(self, paths: list[str]) -> None:
        self._set_busy(True, "正在导入…")
        self._log(f"—— 开始导入：{', '.join(Path(p).name for p in paths)} ——")
        self.q.put(("toast", "正在导入并智能修复…"))

        def ask_conflict(paths_: list[str]) -> str | None:
            req = ConflictRequest(paths_)
            self.q.put(("ask_conflict", req))
            req.event.wait()
            return req.answer

        def ask_duplicate(info_: dict, source_name: str) -> dict | None:
            req = DuplicateRequest(info_, source_name)
            self.q.put(("ask_duplicate", req))
            req.event.wait()
            return req.answer

        def work():
            results: list[ImportResult] = []
            for p in paths:
                self.q.put(("progress", "import", f"导入 {Path(p).name}", Path(p).name, 0.05))
                try:
                    r = pipeline.import_source(p, conflict="ask", progress=self._progress_cb)
                    tries = 0
                    while tries < 4 and (r.needs_conflict or r.needs_duplicate):
                        tries += 1
                        if r.needs_conflict:
                            ans = ask_conflict(r.conflict_paths)
                            if ans is None or ans == "skip":
                                r = ImportResult(ok=False, source=p, message="已跳过（同名 mod 已存在）")
                                break
                            r = pipeline.import_source(p, conflict=ans, duplicate="ask", progress=self._progress_cb)
                        else:
                            # 同角色 / 同模型 Mod 已存在：让用户选择禁用/删除旧 Mod 或暂不导入
                            d = ask_duplicate(r.duplicate_info, Path(p).name)
                            if d is None or d.get("action") == "skip":
                                r = ImportResult(ok=False, source=p,
                                                 message="已暂不导入（同角色 Mod 已存在，保留现有 Mod）",
                                                 duplicate_info=r.duplicate_info)
                                break
                            if d.get("action") == "replace":
                                r = pipeline.import_source(p, conflict="ask", duplicate="replace",
                                                           delete_old=d.get("delete_old") or [],
                                                           disable_old=d.get("disable_old") or [],
                                                           progress=self._progress_cb)
                            else:  # allow：两份都保留（不推荐，同角色可能互相覆盖）
                                r = pipeline.import_source(p, conflict="ask", duplicate="off",
                                                           progress=self._progress_cb)
                except Exception:
                    r = ImportResult(ok=False, source=p, message="导入异常", errors=[traceback.format_exc(limit=3)])
                results.append(r)
            self.q.put(("imports_done", results))
        threading.Thread(target=work, daemon=True).start()

    def _handle_conflict(self, req: ConflictRequest) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("已存在同名 Mod")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        w, h = 560, 300
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.resizable(False, False)
        names = "\n".join("· " + Path(p).name for p in req.paths[:8])
        tk.Label(dlg, text="⚠️  Mods 目录里已经有同名 mod", bg=BG, fg=YELLOW_T, font=(FONT, 14, "bold")).pack(pady=(22, 8))
        tk.Label(dlg, text=names, bg=BG, fg=TEXT, font=self.f_body, justify="left").pack(anchor="w", padx=34)
        tk.Label(dlg, text="请选择处理方式：", bg=BG, fg=MUTED, font=self.f_small).pack(anchor="w", padx=34, pady=(12, 6))
        box = tk.Frame(dlg, bg=BG)
        box.pack(fill="x", padx=34)
        result = {"v": None}
        def choose(val):
            result["v"] = val
            dlg.destroy()
        self._btn(box, "覆盖旧版（旧版移入 _backups）", lambda: choose("replace"), kind="primary", pady=9).pack(fill="x", pady=3)
        self._btn(box, "保留两个（自动改名）", lambda: choose("rename"), kind="secondary", pady=9).pack(fill="x", pady=3)
        self._btn(box, "跳过此 mod", lambda: choose("skip"), kind="ghost", pady=7).pack(fill="x", pady=3)
        dlg.protocol("WM_DELETE_WINDOW", lambda: choose(None))
        self.root.wait_window(dlg)
        req.answer = result["v"]
        req.event.set()

    def _handle_duplicate(self, req: DuplicateRequest) -> None:
        """导入时检测到同角色 / 同模型 Mod：让用户勾选旧 Mod 并选择 禁用 / 删除 / 暂不导入 / 仍然导入。"""
        info = req.info or {}
        new_list = info.get("new", []) or []
        matches = list(info.get("matches", []) or [])
        shown = matches[:8]
        dlg = tk.Toplevel(self.root)
        dlg.title("同角色 Mod 已存在")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        w = 660
        h = min(740, 360 + 38 * max(1, len(shown)) + 158)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.resizable(False, False)
        tk.Label(dlg, text="⚠️  检测到同一角色的 Mod 已经存在", bg=BG, fg=YELLOW_T,
                 font=(FONT, 14, "bold")).pack(pady=(16, 4))
        new_txt = "、".join(f"{x.get('name', '')}（{x.get('char_label', '')}）" for x in new_list) or req.source_name or "新 Mod"
        tk.Label(dlg, text=f"正在导入：{new_txt}", bg=BG, fg=TEXT, font=self.f_body).pack(anchor="w", padx=30)
        tk.Label(dlg, text="“一个角色一份 Mod”：同角色同时启用多份会互相覆盖，可能出现人物异常。请选择处理方式：",
                 bg=BG, fg=MUTED, font=self.f_small).pack(anchor="w", padx=30, pady=(4, 6))
        box = tk.Frame(dlg, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill="x", padx=30, pady=(0, 6))
        vars_: list[tuple[tk.BooleanVar, str]] = []
        for m in shown:
            var = tk.BooleanVar(value=True)
            vars_.append((var, m.get("name", "")))
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", padx=10, pady=3)
            tk.Checkbutton(row, variable=var, bg=CARD, fg=TEXT, activebackground=CARD,
                           activeforeground=TEXT, selectcolor=CARD2, highlightthickness=0,
                           bd=0, cursor="hand2").pack(side="left")
            st = "启用中" if m.get("enabled") else "已禁用"
            tk.Label(row, text=f"{m.get('name', '')}  ·  {m.get('char_label', '')}  ·  {st}  ·  {m.get('size_text', '—')}",
                     bg=CARD, fg=TEXT, font=self.f_body, anchor="w").pack(side="left", padx=(2, 0))
            reasons = "；".join(m.get("reasons", [])[:2])
            if reasons:
                tk.Label(row, text=f"（{reasons}）", bg=CARD, fg=MUTED, font=self.f_small,
                         anchor="w").pack(side="left", padx=(4, 0))
        if not shown:
            tk.Label(box, text="（没有匹配到已安装的旧 Mod）", bg=CARD, fg=MUTED, font=self.f_small).pack(padx=10, pady=8)
        elif len(matches) > len(shown):
            tk.Label(box, text=f"…… 另有 {len(matches) - len(shown)} 个匹配未显示", bg=CARD, fg=MUTED,
                     font=self.f_small).pack(anchor="w", padx=10, pady=(0, 4))
        tk.Label(dlg, text="☑ 勾选的旧 Mod 按下面按钮处理：\n"
                           "  ·「禁用」只停用不删除（文件保留，可在列表里或「🧬 角色查重」页签随时启用切回）；\n"
                           "  ·「删除」会移入 Mods\\_backups 回收站（可恢复）。不勾选的旧 Mod 保持原样。",
                 bg=BG, fg=MUTED, font=self.f_small, justify="left").pack(anchor="w", padx=30, pady=(0, 8))
        result: dict = {"v": None}
        def choose(val):
            result["v"] = val
            dlg.destroy()
        def chosen_names() -> list[str]:
            return [nm for v, nm in vars_ if v.get()]
        def do_disable():
            chosen = chosen_names()
            if not chosen:
                messagebox.showinfo("提示", "请先勾选至少一个要禁用的旧 Mod；若想两份都保留，请点「仍然导入（保留旧 Mod）」。", parent=dlg)
                return
            choose({"action": "replace", "disable_old": chosen})
        def do_delete():
            chosen = chosen_names()
            if not chosen:
                messagebox.showinfo("提示", "请先勾选至少一个要删除的旧 Mod；若想保留旧 Mod 文件，请点「禁用旧 Mod 并导入新 Mod」。", parent=dlg)
                return
            choose({"action": "replace", "delete_old": chosen})
        box2 = tk.Frame(dlg, bg=BG)
        box2.pack(fill="x", padx=30, pady=(0, 12))
        self._btn(box2, "⏸ 禁用勾选的旧 Mod，并导入新 Mod（不删除｜可随时切回）", do_disable,
                  kind="primary", pady=9, track=False).pack(fill="x", pady=2)
        self._btn(box2, "🗑 删除勾选的旧 Mod，并导入新 Mod（移入 _backups 回收站）", do_delete,
                  kind="secondary", pady=8, track=False).pack(fill="x", pady=2)
        self._btn(box2, "📥 暂不导入（保留现有 Mod，不做任何改动）", lambda: choose({"action": "skip"}),
                  kind="secondary", pady=8, track=False).pack(fill="x", pady=2)
        self._btn(box2, "➕ 仍然导入（保留旧 Mod，同角色两份可能冲突）", lambda: choose({"action": "allow"}),
                  kind="ghost", pady=7, track=False).pack(fill="x", pady=2)
        dlg.protocol("WM_DELETE_WINDOW", lambda: choose(None))
        self.root.wait_window(dlg)
        req.answer = result["v"]
        req.event.set()

    def _on_imports_done(self, results: list[ImportResult]) -> None:
        self._set_busy(False, "导入完成")
        ok_list = [r for r in results if r.ok]
        all_actions: list[dict] = []
        lines: list[str] = []
        for r in results:
            if r.ok:
                lines.append(f"✅ {r.mod_name} → {r.mod_dir}")
                lines.append(f"   {r.message}")
                if r.backup_dir:
                    lines.append(f"   备份：{r.backup_dir}")
                # 导入报告由 pipeline 落盘，这里找最后生成的报告路径
                all_actions.extend(r.actions)
                self._log(f"导入成功：{r.mod_name}（{r.message}）")
            elif r.message.startswith("已跳过") or r.message.startswith("已暂不导入"):
                lines.append(f"⏭ {Path(r.source).name}：{r.message}")
                self._log(f"跳过：{r.source}（{r.message}）")
            else:
                lines.append(f"❌ {Path(r.source).name}：{r.message}")
                self._log(f"导入失败：{r.source} — {r.message}")
                for e in r.errors[:3]:
                    self._log("   " + e)
            for w in r.warnings[:6]:
                lines.append(f"   ⚠ {w}")
        header = f"导入完成 · 成功 {len(ok_list)}/{len(results)} 个"
        footer = "修复已完成并安装到 Mods。切回游戏按 F10 重载即可生效；若效果不理想，选中该 Mod 点「回滚 / 撤销导入」撤销本次导入。"
        self._log(f"导入结束：成功 {len(ok_list)} 个，失败/跳过 {len(results) - len(ok_list)} 个。")
        if all_actions:
            self._render_actions(all_actions[:200], header=header + "（修复明细）",
                                 footer=footer + "\n" + "\n".join(lines))
        else:
            t = self.detail_text
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.insert("end", header + "\n\n", "h")
            t.insert("end", "\n".join(lines) + "\n\n", "body")
            t.insert("end", footer + "\n", "sub")
            t.configure(state="disabled")
        self.nb.select(0)
        self.last_summary = f"导入 {len(ok_list)} 个 Mod"
        if ok_list:
            sel = ok_list[0].mod_name
            self.refresh_mods(select=sel)
        else:
            self.refresh_mods()

    # ================================================================== 游戏
    def _refresh_game_status(self) -> None:
        def work():
            try:
                from modmaster import game
                st = game.status()
            except Exception:
                st = {"game_running": False, "loader_running": False, "game_pid": None}
            self.q.put(("game_status", st))
        threading.Thread(target=work, daemon=True).start()

    def _render_game_status(self) -> None:
        st = self.game_status or {}
        if st.get("game_running"):
            pid = st.get("game_pid")
            self.game_pill.configure(text=f"● 游戏运行中" + (f" (PID {pid})" if pid else ""), fg=GREEN_T)
        else:
            self.game_pill.configure(text="○ 游戏未运行", fg=MUTED)
        if self.game_status.get("game_running"):
            self._set_busy(self.busy)

    def on_launch_game(self) -> None:
        if self.busy:
            return
        if self.game_status.get("game_running"):
            if not messagebox.askyesno("游戏正在运行", "原神已经在运行中。\n\n要在游戏内重载 mod 吗？（等同于按 F10；也可以切回游戏直接按 F10）", parent=self.root):
                return
            self.on_reload()
            return
        if not messagebox.askyesno("启动游戏", "将通过官方启动脚本启动 GIMI Loader + 原神（可能弹出 UAC 管理员授权）。\n\n继续吗？", parent=self.root):
            return
        self._log("正在启动游戏（GIMI Loader + 原神）…")
        self.status_lbl.configure(text="正在启动游戏，请在弹出的 UAC 窗口点“是”…")
        def work():
            try:
                from modmaster import game
                ok, msg = game.launch_game()
            except Exception as exc:
                ok, msg = False, f"启动失败：{exc}"
            self.q.put(("game_done", ok, msg))
        threading.Thread(target=work, daemon=True).start()

    def on_reload(self) -> None:
        def work():
            try:
                from modmaster import game
                ok, msg = game.send_reload_key()
            except Exception as exc:
                ok, msg = False, f"重载失败：{exc}"
            self.q.put(("reload_done", ("✅ " if ok else "⚠️ ") + msg))
            self.q.put(("toast", msg))
        threading.Thread(target=work, daemon=True).start()

    # ================================================================== 工具
    def on_open_mods_dir(self) -> None:
        try:
            os.startfile(str(config.MODS_DIR))
        except Exception as exc:
            messagebox.showwarning("提示", f"无法打开目录：{exc}", parent=self.root)

    def on_open_report_dir(self) -> None:
        config.ensure_dirs()
        try:
            os.startfile(str(config.REPORT_DIR))
        except Exception as exc:
            messagebox.showwarning("提示", f"无法打开目录：{exc}", parent=self.root)

    def on_open_selected_dir(self) -> None:
        name = self._require_selected()
        if not name:
            return
        try:
            os.startfile(self.mods_by_name[name]["path"])
        except Exception as exc:
            messagebox.showwarning("提示", f"无法打开目录：{exc}", parent=self.root)

    def on_show_backups(self) -> None:
        """列出所有备份（可回滚），双击/按钮回滚。"""
        config.ensure_dirs()
        win = tk.Toplevel(self.root)
        win.title("备份与回滚")
        win.configure(bg=BG)
        w, h = 860, 560
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.transient(self.root)
        tk.Label(win, text="🧰 备份与回滚", bg=BG, fg=TEXT, font=(FONT, 14, "bold")).pack(anchor="w", padx=18, pady=(14, 2))
        tk.Label(win, text="每次修复/导入都会写回滚清单：修复回滚=还原文件并移除新建文件；导入回滚=撤销导入（Mod 移入 Mods\\_backups，可恢复被覆盖的旧版本）。",
                 bg=BG, fg=MUTED, font=self.f_small).pack(anchor="w", padx=18, pady=(0, 8))
        frame = tk.Frame(win, bg=CARD)
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        cols = ("time", "type", "name", "mod", "files", "state")
        tree = ttk.Treeview(frame, columns=cols, show="headings", style="MM.Treeview")
        for cid, txt, ww, anchor in [("time", "时间", 150, "w"), ("type", "类型", 70, "center"),
                                     ("name", "名称", 150, "w"), ("mod", "所在位置", 270, "w"),
                                     ("files", "备份文件", 70, "center"), ("state", "状态", 80, "center")]:
            tree.heading(cid, text=txt)
            tree.column(cid, width=ww, anchor=anchor, stretch=(cid == "mod"))
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview, style="MM.Vertical.TScrollbar")
        tree.configure(yscrollcommand=ys.set)
        tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        info = {"items": []}

        def load():
            for iid in tree.get_children():
                tree.delete(iid)
            info["items"] = []
            for bdir, data in pipeline._find_manifests():
                if data.get("type") not in ("repair", "import"):
                    continue
                nfiles = 0
                for p in bdir.rglob("*"):
                    if p.is_file() and p.name != "manifest.json" and "_orfix_meta" not in p.parts:
                        nfiles += 1
                iid = str(len(info["items"]))
                info["items"].append((bdir, data))
                tree.insert("", "end", iid=iid, values=(
                    data.get("time", ""), "导入" if data.get("type") == "import" else "修复",
                    data.get("name", ""), data.get("mod_root", ""), nfiles,
                    "已回滚" if data.get("rolled_back") else "可回滚",
                ))

        def do_rollback():
            sel = tree.selection()
            if not sel:
                return
            bdir, data = info["items"][int(sel[0])]
            if data.get("rolled_back"):
                messagebox.showinfo("提示", "这次备份已经回滚过了。", parent=win)
                return
            mod_root = Path(data.get("mod_root", ""))
            if not mod_root.exists():
                if not messagebox.askyesno("目录不存在", f"原 mod 目录不存在：\n{mod_root}\n\n仍要尝试还原吗？", parent=win):
                    return
            if data.get("type") == "import":
                ask = f"撤销 {data.get('name')} 的导入（{data.get('time')}）？\n（Mod 会被移入 Mods\\_backups，若导入时覆盖过旧版本会同时恢复）"
            else:
                ask = f"回滚 {data.get('name')} 到 {data.get('time')} 的状态？"
            if not messagebox.askyesno("确认回滚", ask, parent=win):
                return
            try:
                res = pipeline.rollback_mod(mod_root)
            except Exception as exc:
                res = {"ok": False, "message": str(exc)}
            self._log(f"备份回滚：{res.get('message', '')}")
            messagebox.showinfo("回滚结果", res.get("message", ""), parent=win)
            load()
            self.refresh_mods()
            self.last_results.pop(data.get("name", ""), None)
            self.scan_cache.pop(data.get("name", ""), None)

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=18, pady=(0, 14))
        self._btn(btns, "↩ 回滚所选备份", do_rollback, kind="primary", pady=7, track=False).pack(side="left")
        self._btn(btns, "🔄 刷新", load, kind="secondary", pady=7, track=False).pack(side="left", padx=8)
        self._btn(btns, "📂 打开备份目录", lambda: os.startfile(str(config.BACKUP_ROOT)), kind="secondary", pady=7, track=False).pack(side="left", padx=8)
        self._btn(btns, "关闭", win.destroy, kind="ghost", pady=7, track=False).pack(side="right")
        load()

    def on_vertex_limit(self) -> None:
        """GIMI 加载器顶点上限（8.8MB ↔ 15.2MB）扩容 / 恢复。"""
        if self.busy:
            return
        win = tk.Toplevel(self.root)
        win.title("GIMI 顶点上限扩容 · ModMaster")
        win.configure(bg=BG)
        w, h = 780, 540
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.transient(self.root)
        tk.Label(win, text="🩹 GIMI 顶点上限扩容（撕裂 / 缺件）", bg=BG, fg=TEXT, font=(FONT, 14, "bold")).pack(anchor="w", padx=18, pady=(14, 8))
        card = tk.Frame(win, bg=CARD)
        card.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        st_lbl = tk.Label(card, text="", bg=CARD, fg=TEXT, font=self.f_body, justify="left", anchor="w", wraplength=700)
        st_lbl.pack(fill="x", padx=14, pady=(12, 6))
        big_lbl = tk.Label(card, text="", bg=CARD, fg=MUTED, font=self.f_small, justify="left", anchor="w", wraplength=700)
        big_lbl.pack(fill="x", padx=14, pady=(0, 6))
        det = tk.Text(card, bg=CARD2, fg=TEXT, relief="flat", wrap="word", font=self.f_small, height=9, padx=10, pady=8)
        det.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        det.configure(state="disabled")
        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=18, pady=(0, 12))

        def render() -> None:
            st = gimipatch.loader_status()
            state = st.get("state")
            color = {"legacy": YELLOW, "raised": GREEN_T, "unknown": MUTED, "missing": RED, "error": RED}.get(state, TEXT)
            st_lbl.configure(text=st.get("message", ""), fg=color)
            oversized = gimipatch.oversized_mods()
            if oversized:
                txt = "顶点数超过 220,000 的 Mod：" + "、".join(
                    f"{d['name']}（{d['max_vertices']:,} 顶点）" for d in oversized)
            else:
                txt = "当前没有顶点数超过 220,000 的 Mod。"
            big_lbl.configure(text=txt)
            det.configure(state="normal")
            det.delete("1.0", "end")
            state_txt = {"legacy": "原版 8.8MB（220,000 顶点）", "raised": "已扩容 15.2MB（380,000 顶点）",
                         "unknown": "未识别（新版 DLL / XXMI，无需处理）", "missing": "找不到 d3d11.dll",
                         "error": "读取失败"}.get(state, str(state))
            lines = [
                f"d3d11.dll：{st.get('path', '')}",
                f"当前状态：{state_txt}",
                f"备份文件：{st.get('backup_path', '')}（{'存在' if st.get('backup_exists') else '无'}）",
                "",
                "说明：GIMI 自带的 3DMigoto 1.3.16 只认旧的 VertexLimitRaise 写法，蒙皮缓冲上限 8.8MB（220,000 顶点 × 40 字节）；",
                "顶点数超过 220,000 的 Mod（如 298,161 顶点的 Odette）在 GIMI 下会：高顶点号部件整块消失（头饰 / 裙摆 / 飘带 / 鞋）、",
                "跨上限的三角形被拉到原点 →「向中心放射状撕裂」。扩容到 15.2MB（380,000 顶点）即可，等价于换 XXMI 新版 DLL。",
                "修改 d3d11.dll 前会先备份为 d3d11.dll.bak-orig-8800000；游戏运行时 DLL 被占用，请先退出游戏再操作。",
            ]
            det.insert("end", "\n".join(lines))
            det.configure(state="disabled")
            patch_btn.configure(state=("normal" if state == "legacy" else "disabled"))
            restore_btn.configure(state=("normal" if state == "raised" else "disabled"))

        def do_patch() -> None:
            res = gimipatch.patch_loader()
            self._log(f"顶点上限扩容：{res.get('message', '')}")
            if not res.get("ok"):
                messagebox.showwarning("提示", res.get("message", "扩容失败"), parent=win)
            else:
                messagebox.showinfo("完成", res.get("message", "已扩容"), parent=win)
            render()
            self.refresh_mods()

        def do_restore() -> None:
            if not messagebox.askyesno("恢复原版", "确定把 GIMI 的 d3d11.dll 恢复为原版 8.8MB 上限吗？\n（顶点数超过 220,000 的 Mod 会重新缺件 / 撕裂）", parent=win):
                return
            res = gimipatch.restore_loader()
            self._log(f"顶点上限恢复：{res.get('message', '')}")
            if not res.get("ok"):
                messagebox.showwarning("提示", res.get("message", "恢复失败"), parent=win)
            else:
                messagebox.showinfo("完成", res.get("message", "已恢复"), parent=win)
            render()
            self.refresh_mods()

        patch_btn = self._btn(btns, "🩹 扩容到 15.2MB（380,000 顶点）", do_patch, kind="green", pady=7, track=False)
        patch_btn.pack(side="left", padx=(0, 8))
        restore_btn = self._btn(btns, "↩ 恢复原版 8.8MB", do_restore, kind="secondary", pady=7, track=False)
        restore_btn.pack(side="left", padx=(0, 8))
        self._btn(btns, "关闭", win.destroy, kind="ghost", pady=7, track=False).pack(side="right")
        render()

    def on_help(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("使用说明")
        win.configure(bg=BG)
        w, h = 800, 640
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.transient(self.root)
        txt = tk.Text(win, bg=CARD, fg=TEXT, relief="flat", wrap="word", font=self.f_body, padx=16, pady=14)
        txt.pack(fill="both", expand=True, padx=16, pady=16)
        self._setup_text_tags(txt)
        content = [
            ("h", "ModMaster 使用说明\n"),
            ("sub", "一个软件解决原神 7.2 GIMI mod 的：旧哈希、人物撕裂、变绿、冲突、导入、启用/禁用、回滚。\n\n"),
            ("info", "一、最常见用法\n"),
            ("body", "1. 拖入 mod 压缩包 / 文件夹 / .ini（或点左侧「选择 mod 文件」）→ 自动解压 → 识别单模/多模 → 智能修复 → 安装到 GIMI\\Mods。\n"
                     "2. 已安装的 mod：点左侧「⚡ 一键扫描并修复全部」，或选中某个 Mod 点「🔧 修复此 Mod」。\n"
                     "3. 切回游戏按 F10 重载（或点右上角「🔄 F10 重载」）；首次启动点「🚀 启动游戏」。\n"
                     "4. 不用的 Mod：在列表选中后点「🗑 删除」（或按 Delete 键）→ 确认 → 整个 Mod 移入 Mods\\_backups\\deleted_<名字>_<时间>\\，想恢复手动移回即可。\n\n"),
            ("body", "5. 多版本包（同一 Mod 的多个版本，如 v1 / v2 / v3 / v4 - manual）：导入时自动合并成一个文件夹，只启用默认版本（优先 manual / 手动）；选中后点「🔀 切换版本」选择要启用的版本即可（只停用其它版本，不删除文件），切回游戏按 F10 重载。\n\n"),
            ("body", "6. 游戏内切换按键：支持按键切换形态 / 样式的 Mod 选中后点「⌨ 按键说明」，列出每个按键的功能（读取 INI 的 [Key...] 配置），例如「→ / ← 切换形态：Tartaglia → TartagliaDelusion → …」「5 切换 Shader 常亮」「Q 触发爆发」；详情区也会显示当前启用版本的按键。多版本包在「🔀 切换版本」弹窗里每个版本下方也会标出该版本的按键（不同版本按键可能不同）。\n\n"),
            ("info", "二、它会自动做什么\n"),
            ("body", "· 哈希修复：把旧版本哈希映射到 7.2（4.1/4.3/4.4-4.7/5.4/7.2 映射表；4.1 角色还会重映射 blend 顶点组——合并包 / 多版本子目录里的 *blend*.buf 也会递归查找一起处理，避免 4.1 老 Mod 人物撕裂）。\n"
                     "· 撕裂修复：补全/修正 VertexLimitRaise 的 override_vertex_count、override_byte_stride；检查 Position/Blend/Texcoord/IB 资源缺失与 stride 异常。\n"
                     "· 顶点上限（GIMI 旧加载器撕裂）：GIMI 自带 3DMigoto 1.3.16 只认旧的 VertexLimitRaise 写法，蒙皮缓冲上限 8.8MB（220,000 顶点 × 40 字节）；顶点数超过 220,000 的 Mod（如 298,161 顶点的 Odette）会整块部件消失（头饰 / 裙摆 / 飘带 / 鞋）、跨上限的三角形被拉到原点 →「向中心放射状撕裂」。扫描时会提示 ⚠；修复时会自动把 GIMI\\d3d11.dll 的顶点上限扩容到 15.2MB（380,000 顶点，先备份 d3d11.dll.bak-orig-8800000），效果等价于换 XXMI Launcher 的新版 DLL；也可在「更多工具 → 🩹 顶点上限扩容」里手动扩容 / 恢复原版。\n"
                     "· INI 智能编辑：识别同一 Mod 里多个活动 INI 覆盖同一模型 hash 的冲突（保留主 INI、其余改名 DISABLED 并备份）；检测旧槽位/旧 AGMG 写法；重复 section 等。\n"
                     "· 防变绿 / ORFix：把旧版贴图绑定规范化到 7.2 约定（ps-t0=NormalMap、ps-t1=Diffuse、ps-t2=LightMap），补 `run = CommandList\\global\\ORFix\\ORFix`；多形态包（if / else 多分支）逐分支补全、并清理多余的总调用；只把材质槽 ps-t0..ps-t9 当作绑定（ps-t69 TexFx / ps-t70 outline 不算），已有 ORFix 不再重复补、重复调用清成一条（ORFIX-DUP）；ORFix 材质修复；缺少法线时生成平法线。\n\n"),
            ("info", "三、安全与回滚\n"),
            ("body", "· 修复前会把所有将被修改的文件备份到 backups\\<名字>_<时间>\\（含 manifest）；\n"
                     "· 「↩ 回滚 / 撤销导入」：修复过的 Mod 还原文件并移除本次新建的 ORFix 报告/平法线等；导入的 Mod 则撤销导入——整个 Mod 移入 Mods\\_backups（不删除文件，导入时覆盖的旧版本会恢复）；「↩ 备份与回滚」可看全部历史备份；\n"
                     "· 不会真的删除你的 mod 文件：「🗑 删除」只是把整个 Mod 移入 Mods\\_backups\\deleted_<名字>_<时间>\\ 回收站，可手动移回；同 mod 多活动 INI 冲突时只改名加 DISABLED 前缀；\n"
                     "· 每次修复/导入都会写 Markdown 报告到 reports\\ 目录。\n\n"),
            ("info", "四、为什么还会有人物撕裂 / 变绿？\n"),
            ("body", "· 撕裂：极旧模型（哈希已不在映射表里、顶点数/IB 结构已不兼容 7.2）；报告会标 ⚠️ 需注意项；可回滚后换 7.2 版 mod。\n"
                     "· 顶点数超过 22 万的大 Mod 在 GIMI 旧加载器下会缺件 / 向中心放射状撕裂（见上「顶点上限」）；v1.1.9 起自动把 d3d11.dll 上限扩容到 15.2MB，也可在「🩹 顶点上限扩容」里手动扩容 / 恢复。\n"
                     "· 4.1 时代老 Mod 的顶点组编号与 7.2 不同，必须把 Blend 缓冲按角色表重映射（如宁光 Ningguang Base、安柏 Amber Global 等）；合并包（merged.ini 在包根、Blend 在版本子目录里）旧版只在 INI 同目录找 blend 会漏掉——v1.1.7 起递归整包查找并重映射，报告会写「已重映射 4.1 顶点组（角色名）：N 个 blend 文件」。\n"
                     "· 同一 Mod 的多个版本（v1 / v2 / v3 / v4）被同时启用：它们覆盖相同的模型哈希、互相覆盖绘制，游戏内表现为撕裂 / 错乱——只启用一个版本即可（多版本包导入时已自动合并为一个文件夹并只启用默认版本；已分开成多个文件夹的可选中后逐个用「⏸ 禁用」只留一个，或用「🔀 切换版本」）。\n"
                     "· 变绿：贴图槽位/法线/ORFix 未生效或游戏未重载；确认已 F10，且 mod 内没有残留的旧 ShaderRegex/AGMG 着色器覆盖（见报告警告）。\n"
                     "· 多个 mod 抢同一个角色：列表里同角色启用多份时会标「⚠同角色」，可到「🧬 角色查重」页签一键禁用或删除多余的那份（一个角色只保留一份）；导入同角色 Mod 时也会弹窗让你选择：禁用旧版并导入新版（不删除，可随时切回）/ 删除旧版 / 暂不导入 / 仍然导入。\n\n"),
            ("info", "五、角色查重与生效检测\n"),
            ("body", "· 角色查重（🧬 页签）：按文件夹名 + INI/文件名内容识别每个 Mod 属于哪个角色 / 模型，列出同角色或同模型的多份 Mod；\n"
                     "  · 识别规则（v1.1.11）：手动标记（`.modmaster_state.json` 的 `char_override`，点「🏷 标记角色」设置）优先；其次是**模型哈希指纹**（内置角色哈希库，老哈希先经 GIFix 映射链推到 7.2，命中即高置信度）；再是文件夹名 / 内容别名；隐藏文件（如 `.nahidamd`、`.modmaster_state.json`）不计入证据；文本里只出现 1 处角色名不算识别；同角色分组只在双方都是高置信度（文件夹名 / 哈希命中，或内容 ≥3 处）时成立；词典已补齐经典角色与 6.x–7.x 新角色（优菈、枫原万叶、迪奥娜、罗莎莉亚、辛焱、烟绯、瑶瑶、米卡、埃洛伊、赛索斯、瓦蕾莎、伊涅芙、菈乌玛、法尔伽、尼可、爱丽丝、奈芙尔、杜林 Durin、奥黛塔 Odette、薇斯纳 Vesna、菲林斯 Flins、爱诺 Aino、赫丽娅 Helia、莉奈娅 Linnea 等）；\n"
                     "  · 冲突组（同时启用 ≥2 份）= 会互相覆盖，建议只留一份：选中想用的那份点「🔁 切换到此」即可一键切换（启用它、禁用同组其它启用项，不删除文件，可随时切回）；也可点「⏸ 禁用 / 启用」或「🗑 删除所选」；\n"
                     "  · 删除不会丢文件：整个 Mod 移到 Mods\\_backups\\deleted_<名字>_<时间>\\，想恢复手动移回即可；「⏸ 禁用」更轻——只给活动 INI 加 DISABLED 前缀，Mod 文件和设置都在，随时可重新启用切回；\n"
                     "  · 合规组（只有 1 份启用，其余已禁用）= 无需处理。\n"
                     "· 生效检测（✅ 页签）：读取 GIMI 的 d3d11_log.txt，判断每个 Mod 的 INI 是否被游戏真正加载：\n"
                     "  · ✅ 生效 = 日志里已加载；❌ 未加载 = 启用但日志里没有（未生效）；⏳ 需重启验证 = 启动后改过/刚修过，需 F10 或重启游戏后再检测；\n"
                     "  · ⏸ 已禁用 = 当前禁用；— 无日志 = 还没启动过游戏。\n\n"),
            ("info", "六、其他\n"),
            ("body", "· 7z/rar：本机未装 7-Zip/WinRAR 时，请把压缩包转成 zip 或解压后拖入文件夹。\n"
                     "· 禁用/启用：选中 Mod 点「⏸ 禁用 / ▶ 启用」，禁用只是给活动 INI 加 DISABLED 前缀并记录清单，可一键恢复。\n"
                     "· 切换版本（🔀）：多版本包专用——弹窗里选一个版本启用，其余版本禁用（不删除文件）；只有多版本包（一个文件夹内含多个版本子目录）时按钮可用。\n"
                     "· 按键说明（⌨）：读取 Mod 的 [Key...] 节，列出游戏内切换按键和功能（按键、循环/开关类型、作用变量与取值、生效条件）；只有带游戏内按键的 Mod 按钮才可用；修改版本后按键以当前启用版本的 INI 为准。\n"
                     "· 删除 Mod：主列表选中 →「🗑 删除」或 Delete 键（移入 Mods\\_backups 回收站，不真删；也可在「🧬 角色查重」里删除所选）。\n"
                     "· INI 编辑器：选中 Mod →「📝 INI 编辑」，保存前自动备份，可恢复最近备份。\n"),
            ("sub", f"\n路径：Mods = {config.MODS_DIR}\n备份 = {config.BACKUP_ROOT}\n报告 = {config.REPORT_DIR}"),
        ]
        for tag, s in content:
            txt.insert("end", s, tag)
        txt.configure(state="disabled")
        self._btn(win, "关闭", win.destroy, kind="secondary", pady=7, track=False).pack(pady=(0, 14))

    def on_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("路径与设置")
        win.configure(bg=BG)
        w, h = 680, 430
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.transient(self.root)
        tk.Label(win, text="⚙ 路径与设置", bg=BG, fg=TEXT, font=(FONT, 14, "bold")).pack(anchor="w", padx=18, pady=(14, 8))
        card = tk.Frame(win, bg=CARD)
        card.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        s = config.settings()
        rows = [("Mods 目录", s["mods_dir"]), ("游戏程序", s["game_exe"]), ("启动脚本", s["launch_script"]),
                ("备份目录", s["backup_root"]), ("报告目录", s["report_dir"]),
                ("哈希映射（内置）", s["gifix_script"]), ("ORFix 引擎（内置）", s["orfix_main"]),
                ("Python", str(config.PYTHON_EXE))]
        for i, (k, v) in enumerate(rows):
            tk.Label(card, text=k, bg=CARD, fg=MUTED, font=self.f_small, width=14, anchor="w").grid(row=i, column=0, sticky="w", padx=(14, 6), pady=6)
            e = tk.Entry(card, bg=CARD2, fg=TEXT, relief="flat", font=self.f_mono_s, insertbackground=TEXT)
            e.insert(0, v)
            e.configure(state="readonly", readonlybackground=CARD2)
            e.grid(row=i, column=1, sticky="ew", padx=(0, 14), pady=6)
        card.grid_columnconfigure(1, weight=1)
        tk.Label(win, text="如需更改 Mods/游戏路径，可设置环境变量 MODMASTER_MODS_DIR / MODMASTER_GAME_DIR 后重启本应用。",
                 bg=BG, fg=MUTED, font=self.f_small, wraplength=620, justify="left").pack(anchor="w", padx=18)
        self._btn(win, "关闭", win.destroy, kind="secondary", pady=7, track=False).pack(pady=(8, 14))

    # ------------------------------------------------------------------ INI 编辑器
    def on_open_ini_editor(self) -> None:
        if self.busy:
            return
        win = tk.Toplevel(self.root)
        win.title("INI 智能编辑器 · ModMaster")
        win.configure(bg=BG)
        w, h = 1120, 720
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        win.transient(self.root)
        win.minsize(820, 520)

        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(top, text="Mod：", bg=BG, fg=MUTED, font=self.f_small).pack(side="left")
        mods = [m["name"] for m in self.mods]
        mod_var = tk.StringVar(value=self.selected if self.selected in mods else (mods[0] if mods else ""))
        mod_cb = ttk.Combobox(top, textvariable=mod_var, values=mods, state="readonly", width=34, style="MM.TCombobox")
        mod_cb.pack(side="left", padx=(4, 12))
        tk.Label(top, text="文件：", bg=BG, fg=MUTED, font=self.f_small).pack(side="left")
        file_var = tk.StringVar()
        file_cb = ttk.Combobox(top, textvariable=file_var, state="readonly", width=44, style="MM.TCombobox")
        file_cb.pack(side="left", padx=(4, 12))
        info_lbl = tk.Label(top, text="", bg=BG, fg=MUTED, font=self.f_small)
        info_lbl.pack(side="left", padx=(4, 0))

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        editor = tk.Text(body, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", wrap="none",
                         font=self.f_mono, undo=True, padx=10, pady=8, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=ACCENT,
                         selectbackground="#1f3b5c", selectforeground="#ffffff")
        ys = ttk.Scrollbar(body, orient="vertical", command=editor.yview, style="MM.Vertical.TScrollbar")
        xs = ttk.Scrollbar(body, orient="horizontal", command=editor.xview, style="MM.Horizontal.TScrollbar")
        editor.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        editor.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")

        state = {"path": None, "dirty": False}

        def current_paths() -> list[Path]:
            name = mod_var.get()
            m = self.mods_by_name.get(name)
            if not m:
                return []
            root = Path(m["path"])
            return scanner.iter_all_inis(root)

        def load_file(path: Path | None) -> None:
            state["path"] = path
            state["dirty"] = False
            editor.delete("1.0", "end")
            if path is None:
                editor.configure(state="disabled")
                info_lbl.configure(text="没有 INI 文件")
                return
            editor.configure(state="normal")
            try:
                editor.insert("1.0", pipeline.ini_editor_load(path))
                rel = path.relative_to(Path(self.mods_by_name[mod_var.get()]["path"])) if mod_var.get() in self.mods_by_name else path.name
                is_dis = str(rel).lower().startswith("disabled") or "disabled" in Path(rel).name.lower()
                info_lbl.configure(text=("（已禁用文件）" if is_dis else "（活动文件）") + f" {rel}")
            except Exception as exc:
                info_lbl.configure(text=f"读取失败：{exc}")
            editor.edit_reset()

        def refresh_files(select: str | None = None) -> None:
            paths = current_paths()
            root = Path(self.mods_by_name[mod_var.get()]["path"]) if mod_var.get() in self.mods_by_name else None
            labels = []
            for p in paths:
                try:
                    rel = p.relative_to(root).as_posix() if root else p.name
                except Exception:
                    rel = p.name
                prefix = "🚫 " if ("disabled" in rel.lower()) else "📄 "
                labels.append(prefix + rel)
            file_cb.configure(values=labels)
            state["paths"] = paths
            state["labels"] = labels
            if not labels:
                file_var.set("")
                load_file(None)
                return
            if select and select in labels:
                file_var.set(select)
            elif file_var.get() in labels and select is None:
                pass
            else:
                # 默认选第一个活动 INI
                active_idx = next((i for i, lb in enumerate(labels) if lb.startswith("📄")), 0)
                file_var.set(labels[active_idx])
            on_file_change()

        def on_file_change(_e=None) -> None:
            lb = file_var.get()
            idx = state.get("labels", []).index(lb) if lb in state.get("labels", []) else -1
            load_file(state["paths"][idx] if idx >= 0 else None)

        def on_mod_change(_e=None) -> None:
            file_var.set("")
            refresh_files()

        def save() -> None:
            p = state.get("path")
            if p is None:
                return
            try:
                text = editor.get("1.0", "end-1c")
                res = pipeline.ini_editor_save(p, text)
                state["dirty"] = False
                self._log(f"INI 保存：{p.name}（备份：{res.get('backup') or '无'}）")
                self.status_lbl.configure(text=f"已保存 {p.name}（已自动备份）")
                if messagebox.askyesno("已保存", f"已保存 {p.name}，并自动备份原文件。\n\n要顺便对它所在的 Mod 跑一次「智能修复」（哈希/撕裂/INI/ORFix）吗？", parent=win):
                    win.destroy()
                    self.refresh_mods(select=mod_var.get())
                    self.selected = mod_var.get()
                    self.on_repair_selected()
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc), parent=win)

        def restore() -> None:
            p = state.get("path")
            if p is None:
                return
            backups = pipeline.ini_editor_backups(p)
            if not backups:
                messagebox.showinfo("提示", "这个 INI 还没有编辑器备份（备份只在保存时创建）。", parent=win)
                return
            latest = backups[0]
            if not messagebox.askyesno("恢复备份", f"用最近一次备份覆盖 {p.name}？\n{latest}", parent=win):
                return
            res = pipeline.ini_editor_restore(latest, p)
            self._log(f"INI 恢复：{p.name} ← {latest}")
            refresh_files(select=file_var.get())

        editor.bind("<<Modified>>", lambda e: state.__setitem__("dirty", True))
        mod_cb.bind("<<ComboboxSelected>>", on_mod_change)
        file_cb.bind("<<ComboboxSelected>>", on_file_change)

        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=14, pady=(0, 12))
        self._btn(bar, "💾 保存（自动备份）", save, kind="primary", pady=7, track=False).pack(side="left")
        self._btn(bar, "↩ 恢复最近备份", restore, kind="secondary", pady=7, track=False).pack(side="left", padx=8)
        self._btn(bar, "⟳ 重新加载", lambda: refresh_files(select=file_var.get()), kind="secondary", pady=7, track=False).pack(side="left", padx=8)
        self._btn(bar, "关闭", win.destroy, kind="ghost", pady=7, track=False).pack(side="right")
        tk.Label(bar, text="提示：保存后需在游戏内按 F10 重载；改动哈希/绑定有风险时先备份（保存自动备份）。",
                 bg=BG, fg=MUTED, font=(FONT, 8)).pack(side="left", padx=(14, 0))

        refresh_files()

    # ------------------------------------------------------------------ 关闭
    def _on_close(self) -> None:
        if self.busy:
            if not messagebox.askyesno("仍在处理中", "任务尚未完成，确定要退出吗？", parent=self.root):
                return
        self.root.destroy()


def main() -> None:
    config.ensure_dirs()
    root = None
    try:
        from modmaster import dnd as dnd_mod
        if hasattr(dnd_mod, "create_root"):
            try:
                root = dnd_mod.create_root()
            except Exception:
                # 某些启动方式下 venv 的 site-packages 可能不在 sys.path 中：
                # 手动补上本项目 venv 的 site-packages 后重试一次，确保拖拽可用
                import sys
                from pathlib import Path
                cand = Path(__file__).resolve().parent.parent / "tools" / "venv" / "Lib" / "site-packages"
                if cand.is_dir() and str(cand) not in sys.path:
                    sys.path.insert(0, str(cand))
                    import importlib
                    importlib.reload(dnd_mod)
                    root = dnd_mod.create_root()
    except Exception:
        root = None
    if root is None:
        root = tk.Tk()
    ModMasterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
