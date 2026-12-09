# -*- coding: utf-8 -*-
"""Qwen4-35B-A3B 本地推理控制台。

STRATA :8080 —— 六种预设；BASALT :8090 —— 代码/图形与创作模式。
网络轮询、日志读取、启动和停止均在后台线程执行，UI 线程只更新控件。
"""
import json
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox
import urllib.request

ROOT = os.environ.get("QWEN4_ROOT", r"<QWEN4_ROOT>")
SRC = os.path.join(ROOT, "src")
SERVER = os.path.join(SRC, "terminal", "serve", "server.py")
PY = os.environ.get("QWEN4_PYTHON", r"<STRATA_HOME>\terminal\0.1.70\python\python.exe")
CUDA_DIR = os.environ.get("CUDA_12_6", r"<CUDA_12_6>")
CUDA_BIN = os.path.join(CUDA_DIR, "bin")

BASALT = os.environ.get("BASALT_HOME", os.path.join(ROOT, "basalt-rtx40-v0.3.5", "basalt-rtx40-v0.3.5-windows-x64"))
BASALT_EXE = os.path.join(BASALT, "bin", "basalt.exe")
BASALT_PACK = r"<MODEL_ROOT>/basalt-packs\qwen4-q5xl-vision.basalt"
BASALT_CUDA = os.environ.get("CUDA_13_5", r"<CUDA_13_5>")
BASALT_LOG = os.path.join(ROOT, "strata-basalt-8090.log")

# Deep navy surfaces with restrained blue/violet accents; no costly effects.
BG = "#0B1020"
SURFACE = "#111A2B"
PANEL = "#131F33"
CARD = "#15233A"
CARD_HOVER = "#192A45"
LINE = "#263650"
TEXT = "#EFF4FF"
MUTED = "#A1B0C8"
FAINT = "#71819B"
BLUE = "#75A8FF"
BLUE_DARK = "#2B5FBA"
VIOLET = "#B69AFF"
GREEN = "#48D597"
AMBER = "#FFC978"
RED = "#FF727C"

STRATA_MODELS = [
    ("Q5_K_XL", "strata-qwen4-q5xl.json", "strata-qwen4-q5xl.log", False,
     "质量优先 · 512K 上下文 · DFlash2", "Q5 · 4030 槽", "Q"),
    ("Abiray IQ4_XS", "strata-qwen4-dflash2.json", "strata-qwen4-dflash2.log", True,
     "速度均衡 · 512K 上下文 · DFlash2", "最快 IQ4 · 6217 槽", "A"),
    ("SC117 UD-IQ4_XS", "strata-qwen4-sc117.json", "strata-qwen4-sc117.log", True,
     "低误拒 · 512K 上下文 · 5bit dense", "SC117 · DFlash2", "S"),
    ("GSQ IQ3_S", "strata-qwen4-gsq-iq3s.json", "strata-qwen4-gsq-iq3s.log", True,
     "轻量档 · 512K 上下文 · DFlash2", "IQ3_S · 7786 槽", "G"),
    ("写小说", "strata-qwen4-novel.json", "strata-qwen4-novel.log", False,
     "长篇创作预设 · 温度 0.95 · 抑制重复", "创作模式", "文"),
    ("单位共享", "strata-qwen4-share.json", "strata-qwen4-share.log", True,
     "双并发 · 局域网访问 · IQ3_S", "共享模式", "2"),
]

BASALT_MODES = [
    ("代码 · 图形", "SVG、前端、代码与结构化输出", "温度 0.15 · 512K · 动态视觉",
     ["--temperature", "0.15", "--top-p", "0.95", "--top-k", "20", "--min-p", "0.02"], "</>"),
    ("创作 · 长文", "小说、散文与长篇写作", "温度 0.9 · 循环保护 · 512K",
     ["--temperature", "0.9", "--top-p", "0.95", "--top-k", "20",
      "--thinking-loop-tokens", "128"], "Aa"),
]

EXTRA_SERVER_ARGS = {"strata-qwen4-share.json": ["--host", "0.0.0.0"]}
STRATA_TUNING_ENV = {
    "STRATA_FUSE_CONVAB": "1",
    "STRATA_ROUTE_TAIL_SKIP": "5",
    "STRATA_POOL_SPIN_US": "200",
    "STRATA_GDN_TC_ANY_SMS": "1",
}


def http_json(url, timeout=1.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return None


def kill_port(port):
    """Stop listeners on one of this launcher's reserved ports."""
    try:
        result = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True, timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW)
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and "LISTENING" in parts and parts[1].endswith(":" + str(port)):
                pid = parts[-1]
                if pid.isdigit():
                    subprocess.run(["taskkill", "/F", "/T", "/PID", pid],
                                   capture_output=True, timeout=8,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        pass


def kill_image(path):
    """End only processes whose executable path exactly matches path."""
    try:
        result = subprocess.run(
            ["wmic", "process", "where", "ExecutablePath='%s'" % path.replace("\\", "\\\\"),
             "get", "ProcessId"], capture_output=True, text=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW)
        for line in result.stdout.splitlines():
            pid = line.strip()
            if pid.isdigit():
                subprocess.run(["taskkill", "/F", "/T", "/PID", pid],
                               capture_output=True, timeout=8,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        pass


class StatusTile:
    def __init__(self, parent, title, port, accent):
        self.frame = tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        self.frame.configure(width=204, height=54)
        self.frame.pack_propagate(False)
        self.dot = tk.Canvas(self.frame, width=12, height=12, bg=SURFACE, highlightthickness=0)
        self.dot.pack(side="left", padx=(12, 9))
        self.dot_id = self.dot.create_oval(2, 2, 10, 10, fill=FAINT, outline="")
        text = tk.Frame(self.frame, bg=SURFACE)
        text.pack(side="left", fill="y", pady=7)
        tk.Label(text, text=title, bg=SURFACE, fg=accent,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.value = tk.Label(text, text="未运行 · " + port, bg=SURFACE, fg=MUTED,
                              font=("Segoe UI", 8))
        self.value.pack(anchor="w", pady=(1, 0))

    def set_state(self, state, message, accent):
        color = {"ok": GREEN, "ready": AMBER, "busy": AMBER, "off": FAINT}.get(state, FAINT)
        self.dot.itemconfig(self.dot_id, fill=color)
        self.value.config(text=message, fg=GREEN if state == "ok" else MUTED)


class ModeCard:
    def __init__(self, parent, title, description, tag, monogram, accent, on_launch, compact=False):
        self.accent = accent
        self.frame = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        self.frame.configure(height=128 if compact else 208)
        self.frame.grid_propagate(False)
        pad = (13, 11) if compact else (17, 15)
        top = tk.Frame(self.frame, bg=CARD)
        top.pack(fill="x", padx=pad[0], pady=(pad[1], 4))
        self.icon = tk.Canvas(top, width=34, height=34, bg=CARD, highlightthickness=0)
        self.icon.pack(side="left", padx=(0, 10))
        self.icon.create_oval(1, 1, 33, 33, fill=accent, outline="")
        self.icon.create_text(17, 17, text=monogram, fill="#101827",
                              font=("Segoe UI", 9, "bold"))
        title_box = tk.Frame(top, bg=CARD)
        title_box.pack(side="left", fill="x", expand=True, pady=(1, 0))
        tk.Label(title_box, text=title, bg=CARD, fg=TEXT,
                 font=("Segoe UI", 11 if compact else 13, "bold")).pack(anchor="w")
        self.status = tk.Label(title_box, text="离线", bg=CARD, fg=FAINT,
                               font=("Segoe UI", 8))
        self.status.pack(anchor="w", pady=(2, 0))
        self.button = tk.Button(
            top, text="启动", command=on_launch, bg=accent, fg="#0C1422",
            relief="flat", bd=0, font=("Segoe UI", 9, "bold"), padx=14, pady=6,
            activebackground=accent, activeforeground="#0C1422", cursor="hand2")
        self.button.pack(side="right", padx=(6, 0))

        self.description = tk.Label(self.frame, text=description, bg=CARD, fg=MUTED,
                                     font=("Segoe UI", 9), anchor="w", justify="left",
                                     wraplength=400)
        self.description.pack(fill="x", padx=pad[0], pady=(7, 2))
        self.footer = tk.Frame(self.frame, bg=CARD)
        self.footer.pack(fill="x", padx=pad[0], pady=(8, 0))
        self.tag_label = tk.Label(self.footer, text=tag, bg="#202F49", fg=accent,
                                  font=("Segoe UI", 8, "bold"), padx=8, pady=3)
        self.tag_label.pack(side="left")
        self.frame.bind("<Enter>", lambda _e: self._hover(True))
        self.frame.bind("<Leave>", lambda _e: self._hover(False))

    def _hover(self, active):
        bg = CARD_HOVER if active else CARD
        self.frame.config(bg=bg)
        self.description.config(bg=bg)
        self.footer.config(bg=bg)
        self.tag_label.config(bg="#263A58" if active else "#202F49")
        self.icon.config(bg=bg)
        for container in self.frame.winfo_children():
            if isinstance(container, tk.Frame):
                container.config(bg=bg)
                for child in container.winfo_children():
                    if child is self.button or child is self.tag_label:
                        continue
                    if isinstance(child, tk.Frame):
                        child.config(bg=bg)
                        for label in child.winfo_children():
                            label.config(bg=bg)
                    elif isinstance(child, tk.Label):
                        child.config(bg=bg)

    def set_state(self, state, message=None, action_text=None, disabled=False):
        color = {"ok": GREEN, "ready": AMBER, "busy": AMBER, "off": FAINT}.get(state, FAINT)
        self.status.config(text=message or {"ok": "模型已加载", "ready": "服务待机",
                                            "busy": "正在处理…", "off": "离线"}.get(state, "离线"),
                           fg=color)
        if state == "ok":
            self.button.config(text="运行中", state="disabled", bg="#294637", fg=GREEN)
        elif state == "busy":
            self.button.config(text="处理中…", state="disabled", bg="#344052", fg=MUTED)
        elif state == "ready":
            self.button.config(text=action_text or "预热",
                               state="disabled" if disabled else "normal",
                               bg=self.accent, fg="#0C1422")
        else:
            self.button.config(text="启动", state="normal", bg=self.accent, fg="#0C1422")


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Qwen4 · 本地推理控制台")
        self.geometry("1020x800")
        self.minsize(920, 760)
        self.configure(bg=BG)
        self.proc = {"strata": None, "basalt": None}
        self.busy = {"strata": False, "basalt": False}
        self.stopping = False
        self.servers = {"strata": False, "basalt": False}
        self.online = {"strata": False, "basalt": False}
        self.launch_mode = {"strata": None, "basalt": None}
        self.events = queue.Queue()
        self.poll_stop = threading.Event()
        self.cards = []
        self.basalt_cards = []
        self.status_tiles = {}
        self._tab = "strata"
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._drain_events)
        threading.Thread(target=self._status_loop, name="service-status", daemon=True).start()

    def _build(self):
        shell = tk.Frame(self, bg=BG)
        shell.pack(fill="both", expand=True, padx=24, pady=(18, 14))

        hero = tk.Frame(shell, bg=BG)
        hero.pack(fill="x", pady=(0, 15))
        brand = tk.Frame(hero, bg=BG)
        brand.pack(side="left", fill="y")
        mark = tk.Canvas(brand, width=44, height=44, bg=BG, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12), pady=(2, 0))
        mark.create_oval(2, 2, 42, 42, fill=BLUE_DARK, outline="")
        mark.create_text(22, 22, text="Q4", fill=TEXT, font=("Segoe UI", 13, "bold"))
        titlebox = tk.Frame(brand, bg=BG)
        titlebox.pack(side="left", fill="y")
        tk.Label(titlebox, text="QWEN4  /  LOCAL INFERENCE", bg=BG, fg=BLUE,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(3, 0))
        tk.Label(titlebox, text="本地推理工作台", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w", pady=(1, 0))
        tk.Label(titlebox, text="模型服务、预设与显存状态，一处管理", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(0, 1))

        status_group = tk.Frame(hero, bg=BG)
        status_group.pack(side="right", anchor="ne", pady=(3, 0))
        for key, title, port, accent in (
                ("strata", "STRATA", "127.0.0.1 : 8080", BLUE),
                ("basalt", "BASALT", "127.0.0.1 : 8090", VIOLET)):
            tile = StatusTile(status_group, title, port, accent)
            tile.frame.pack(side="left", padx=(8, 0))
            self.status_tiles[key] = tile

        nav = tk.Frame(shell, bg=BG)
        nav.pack(fill="x", pady=(0, 11))
        self.tab_btn = {}
        for key, label, subtitle, accent in (
                ("strata", "STRATA", "六种模型预设", BLUE),
                ("basalt", "BASALT", "长文档与视觉", VIOLET)):
            btn = tk.Button(nav, text=label + "   " + subtitle,
                            command=lambda k=key: self._show(k), bg=PANEL, fg=MUTED,
                            relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                            padx=15, pady=9, activebackground=PANEL,
                            activeforeground=TEXT, cursor="hand2")
            btn.pack(side="left", padx=(0, 8))
            self.tab_btn[key] = (btn, accent)

        self.page = tk.Frame(shell, bg=BG)
        self.page.pack(fill="both", expand=True)
        self.page.rowconfigure(0, weight=1)
        self.page.columnconfigure(0, weight=1)
        self.f_strata = tk.Frame(self.page, bg=BG)
        self.f_basalt = tk.Frame(self.page, bg=BG)
        self.f_strata.grid(row=0, column=0, sticky="nsew")
        self.f_basalt.grid(row=0, column=0, sticky="nsew")
        self._build_strata_page()
        self._build_basalt_page()

        separator = tk.Frame(shell, bg=LINE, height=1)
        separator.pack(fill="x", pady=(8, 10))
        actions = tk.Frame(shell, bg=BG)
        actions.pack(fill="x", pady=(0, 8))
        tk.Label(actions, text="服务操作", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side="left", padx=(0, 12))
        self.stop_btn = self._button(actions, "停止全部", RED, self._stop_all, dark_text=False)
        self.stop_btn.pack(side="left")
        self._button(actions, "打开聊天页", "#233149", self._open).pack(side="left", padx=8)
        self._button(actions, "查看日志", "#233149", self._tail_log).pack(side="left")
        tk.Label(actions, text="本机服务 · 模型文件与配置保留不变", bg=BG, fg=FAINT,
                 font=("Microsoft YaHei UI", 8)).pack(side="right")

        log_panel = tk.Frame(shell, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        log_panel.pack(fill="x")
        log_head = tk.Frame(log_panel, bg=SURFACE)
        log_head.pack(fill="x", padx=11, pady=(7, 2))
        tk.Label(log_head, text="ACTIVITY", bg=SURFACE, fg=BLUE,
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(log_head, text="运行信息", bg=SURFACE, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(7, 0))
        self.logbox = tk.Text(log_panel, height=3, bg=SURFACE, fg="#B8C5D9", bd=0,
                              font=("Consolas", 8), wrap="word", insertbackground=TEXT,
                              padx=11, pady=2, selectbackground=BLUE_DARK,
                              highlightthickness=0)
        self.logbox.pack(fill="x", padx=0, pady=(0, 7))
        self._log("控制台就绪。选择预设启动服务；STRATA 首次加载约 30–90 秒。")
        self._show("strata")

    def _build_strata_page(self):
        heading = tk.Frame(self.f_strata, bg=BG)
        heading.pack(fill="x", pady=(0, 9))
        tk.Label(heading, text="选择推理配置", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
        tk.Label(heading, text="启动后会在 127.0.0.1:8080 提供兼容 API。切换配置前请先停止当前服务。",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(2, 0))
        grid = tk.Frame(self.f_strata, bg=BG)
        grid.pack(fill="both", expand=True)
        for col in range(2):
            grid.columnconfigure(col, weight=1, uniform="strata-col")
        for row in range(3):
            grid.rowconfigure(row, weight=1, uniform="strata-row")
        for i, (name, cfg, log, share_off, sub, tag, mono) in enumerate(STRATA_MODELS):
            card = ModeCard(grid, name, sub, tag, mono, BLUE,
                            lambda i=i: self._start("strata", i), compact=True)
            card.frame.grid(row=i // 2, column=i % 2, sticky="nsew", padx=5, pady=5)
            self.cards.append((i, card))

    def _build_basalt_page(self):
        heading = tk.Frame(self.f_basalt, bg=BG)
        heading.pack(fill="x", pady=(0, 9))
        tk.Label(heading, text="长文档与视觉", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
        tk.Label(heading, text="BASALT 使用按需加载；空闲五分钟后自动释放显存。",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(2, 0))
        grid = tk.Frame(self.f_basalt, bg=BG)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="basalt-col")
        grid.columnconfigure(1, weight=1, uniform="basalt-col")
        for i, (name, sub, tag, extra, mono) in enumerate(BASALT_MODES):
            card = ModeCard(grid, name, sub, tag, mono, VIOLET,
                            lambda i=i: self._start("basalt", i), compact=False)
            card.frame.grid(row=0, column=i, sticky="nsew", padx=5, pady=5)
            self.basalt_cards.append((i, card))

        controls = tk.Frame(self.f_basalt, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)
        controls.pack(fill="x", padx=5, pady=(9, 0))
        left = tk.Frame(controls, bg=SURFACE)
        left.pack(side="left", padx=14, pady=11)
        tk.Label(left, text="显存管理", bg=SURFACE, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        tk.Label(left, text="手动预热，或立即释放显存。模型从 SSD 冷加载约 19 秒。",
                 bg=SURFACE, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(3, 0))
        right = tk.Frame(controls, bg=SURFACE)
        right.pack(side="right", padx=12, pady=11)
        self._button(right, "预热模型", VIOLET,
                     lambda: self._basalt_ctl("/models/load"), dark_text=True).pack(side="left")
        self._button(right, "释放显存", "#27354A",
                     lambda: self._basalt_ctl("/models/unload")).pack(side="left", padx=(8, 0))

    @staticmethod
    def _button(parent, text, color, command, dark_text=False):
        foreground = "#101827" if dark_text else TEXT
        return tk.Button(parent, text=text, command=command, bg=color, fg=foreground,
                         relief="flat", bd=0, font=("Microsoft YaHei UI", 9, "bold"),
                         padx=13, pady=7, activebackground=color,
                         activeforeground=foreground, cursor="hand2")

    def _show(self, key):
        self._tab = key
        (self.f_strata if key == "strata" else self.f_basalt).tkraise()
        for name, (button, accent) in self.tab_btn.items():
            if name == key:
                button.config(bg=accent, fg="#101827", activebackground=accent)
            else:
                button.config(bg=PANEL, fg=MUTED, activebackground=PANEL)

    def _log(self, message):
        self.logbox.insert("end", "[%s] %s\n" % (time.strftime("%H:%M:%S"), message))
        self.logbox.see("end")
        # Keep the visible activity feed bounded during long sessions.
        try:
            if int(self.logbox.index("end-1c").split(".")[0]) > 180:
                self.logbox.delete("1.0", "40.0")
        except (ValueError, tk.TclError):
            pass

    def _post_log(self, message):
        self.events.put(("log", message))

    def _status_loop(self):
        while not self.poll_stop.is_set():
            strata = http_json("http://127.0.0.1:8080/health")
            basalt = http_json("http://127.0.0.1:8090/v1/models")
            b_loaded = False
            if basalt:
                try:
                    b_loaded = basalt["data"][0]["status"]["value"] == "loaded"
                except (KeyError, IndexError, TypeError):
                    pass
            self.events.put(("status", {
                "strata": (strata is not None, bool(strata and strata.get("loaded"))),
                "basalt": (basalt is not None, b_loaded),
            }))
            if self.poll_stop.wait(2.5):
                break

    def _drain_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "status":
                    for engine, (server_up, loaded) in event[1].items():
                        self.servers[engine] = server_up
                        self.online[engine] = loaded
                    self._render_status()
                elif kind == "log":
                    self._log(event[1])
                elif kind == "busy":
                    self.busy[event[1]] = event[2]
                    self._render_status()
                elif kind == "launch":
                    _, engine, idx, pid = event
                    self.launch_mode[engine] = idx
                    self.proc[engine] = pid
                    self._log("%s 服务进程已启动（PID %s）。" % (engine.upper(), pid))
                elif kind == "stop_done":
                    self.stopping = False
                    self.busy["strata"] = self.busy["basalt"] = False
                    self.servers["strata"] = self.servers["basalt"] = False
                    self.online["strata"] = self.online["basalt"] = False
                    self.launch_mode["strata"] = self.launch_mode["basalt"] = None
                    self.stop_btn.config(state="normal")
                    self._log("停止指令已执行；服务状态正在刷新。")
                    self._render_status()
                elif kind == "ctl_done":
                    self.busy["basalt"] = False
                    self._render_status()
                elif kind == "log_file":
                    self.logbox.delete("1.0", "end")
                    self._log(event[1])
                    for line in event[2]:
                        self.logbox.insert("end", line.rstrip() + "\n")
                    self.logbox.see("end")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._drain_events)

    def _render_status(self):
        for engine, tile in self.status_tiles.items():
            if self.busy[engine] or self.stopping:
                state, message = "busy", "操作进行中 · " + ("8080" if engine == "strata" else "8090")
            elif self.online[engine]:
                state, message = "ok", "模型已加载 · " + ("8080" if engine == "strata" else "8090")
            elif self.servers[engine]:
                state = "ready"
                message = ("服务待机 · 按需加载" if engine == "basalt" else "服务在线 · 等待引擎")
            else:
                state, message = "off", "未运行 · " + ("127.0.0.1 : 8080" if engine == "strata" else "127.0.0.1 : 8090")
            tile.set_state(state, message, BLUE if engine == "strata" else VIOLET)

        for engine, index, card in (
                [("strata", idx, card) for idx, card in self.cards] +
                [("basalt", idx, card) for idx, card in self.basalt_cards]):
            if self.busy[engine] or self.stopping:
                card.set_state("busy")
            elif self.online[engine]:
                card.set_state("ok")
            elif self.servers[engine] and engine == "basalt":
                card.set_state("ready", "服务已启动 · 模型未加载", action_text="预热")
            elif self.servers[engine]:
                card.set_state("ready", "服务已连接 · 等待引擎", action_text="等待", disabled=True)
            else:
                card.set_state("off")
        self.stop_btn.config(state="disabled" if self.stopping else "normal")

    def _env_strata(self, share_off):
        env = os.environ.copy()
        env["CUDA_PATH"] = CUDA_DIR
        env["PATH"] = CUDA_BIN + ";" + env.get("PATH", "")
        env["STRATA_DATA_DIR"] = os.environ.get("STRATA_DATA_DIR", r"<MODEL_ROOT>")
        env["STRATA_RESIDENT_HEADROOM_GIB"] = "0"
        env.update(STRATA_TUNING_ENV)
        if share_off:
            env["STRATA_PREFILL_CPU_SHARE"] = "0"
        else:
            env.pop("STRATA_PREFILL_CPU_SHARE", None)
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
            env.pop(key, None)
        return env

    def _env_basalt(self):
        env = os.environ.copy()
        env["PATH"] = os.path.join(BASALT_CUDA, "bin") + ";" + env.get("PATH", "")
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
            env.pop(key, None)
        return env

    def _start(self, engine, index):
        if self.busy[engine] or self.stopping:
            return
        if self.servers[engine]:
            if engine == "basalt" and self.launch_mode[engine] == index and not self.online[engine]:
                self._log("BASALT 正在待机，预热当前模式…")
                self._basalt_ctl("/models/load")
            elif self.online[engine]:
                self._log("%s 已有模型在运行；切换预设前请先停止服务。" % engine.upper())
            elif engine == "basalt":
                self._log("BASALT 服务已在线；请用「预热模型」加载当前模式，切换模式前先停止服务。")
            else:
                self._log("STRATA 服务已响应；请等待加载完成或先停止服务。")
            return
        self.busy[engine] = True
        self._render_status()
        if engine == "strata":
            name, cfg, _log, share_off, _sub, _tag, _mono = STRATA_MODELS[index]
            self._log("启动 STRATA · %s … 首次加载约 30–90 秒。" % name)
            threading.Thread(target=self._start_strata, args=(index, cfg, share_off),
                             name="start-strata", daemon=True).start()
        else:
            name, _sub, _tag, extra, _mono = BASALT_MODES[index]
            self._log("启动 BASALT · %s … 首次加载约 19 秒；空闲 5 分钟自动释放显存。" % name)
            threading.Thread(target=self._start_basalt, args=(index, extra),
                             name="start-basalt", daemon=True).start()

    def _start_strata(self, index, cfgname, share_off):
        try:
            kill_port(8080)
            kill_image(os.path.join(ROOT, "src", "build-q4lite", "strata.exe"))
            kill_image(os.path.join(ROOT, "main-src", "engine", "build-q4lite", "strata.exe"))
            time.sleep(0.6)
            cfg = os.path.join(ROOT, cfgname)
            if not os.path.exists(PY):
                raise RuntimeError("找不到 Python 运行时：%s" % PY)
            if not os.path.exists(SERVER):
                raise RuntimeError("找不到服务入口：%s" % SERVER)
            if not os.path.exists(cfg):
                raise RuntimeError("找不到配置：%s" % cfg)
            proc = subprocess.Popen(
                [PY, SERVER, "--engine", "strata", "--config", cfg, "--port", "8080"]
                + EXTRA_SERVER_ARGS.get(cfgname, []),
                env=self._env_strata(share_off), cwd=ROOT,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.events.put(("launch", "strata", index, proc.pid))
        except Exception as error:
            self._post_log("STRATA 启动失败：%r" % error)
        finally:
            self.events.put(("busy", "strata", False))

    def _start_basalt(self, index, extra):
        try:
            kill_port(8090)
            kill_image(BASALT_EXE)
            time.sleep(0.6)
            if not os.path.exists(BASALT_EXE):
                raise RuntimeError("找不到 basalt.exe：%s" % BASALT_EXE)
            if not os.path.exists(BASALT_PACK):
                raise RuntimeError("找不到模型包：%s" % BASALT_PACK)
            command = [BASALT_EXE, "serve", BASALT_PACK,
                       "--port", "8090", "--max-context", "524288", "--kv", "int8",
                       "--resident-experts", "--spec", "6", "--prefill", "4096",
                       "--ple-io", "direct", "--vision", "dynamic", "--lazy",
                       "--idle-unload", "300"] + extra
            with open(BASALT_LOG, "ab") as logfile:
                proc = subprocess.Popen(
                    command, cwd=os.path.dirname(BASALT_EXE), env=self._env_basalt(),
                    stdout=logfile, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.events.put(("launch", "basalt", index, proc.pid))
        except Exception as error:
            self._post_log("BASALT 启动失败：%r" % error)
        finally:
            self.events.put(("busy", "basalt", False))

    def _stop_all(self):
        if self.stopping:
            return
        if self.busy["strata"] or self.busy["basalt"]:
            self._log("当前有启动或预热操作，请等它完成后再停止服务。")
            return
        self.stopping = True
        self._render_status()
        self._log("停止 8080 / 8090 服务…")
        threading.Thread(target=self._stop_worker, name="stop-services", daemon=True).start()

    def _stop_worker(self):
        kill_port(8080)
        kill_port(8090)
        kill_image(os.path.join(ROOT, "src", "build-q4lite", "strata.exe"))
        kill_image(os.path.join(ROOT, "main-src", "engine", "build-q4lite", "strata.exe"))
        kill_image(BASALT_EXE)
        self.events.put(("stop_done",))

    def _basalt_ctl(self, path):
        if self.busy["basalt"]:
            self._log("BASALT 当前有操作正在进行。")
            return
        if not self.servers["basalt"]:
            self._log("BASALT 服务尚未启动；先启动一个 BASALT 预设。")
            return
        self.busy["basalt"] = True
        self._render_status()

        def work():
            start = time.time()
            try:
                request = urllib.request.Request(
                    "http://127.0.0.1:8090" + path, data=b"{}",
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(request, timeout=600) as response:
                    response.read()
                self._post_log("%s 完成（%.1f 秒）。" % (path, time.time() - start))
            except Exception as error:
                self._post_log("%s 失败：%r" % (path, error))
            finally:
                self.events.put(("ctl_done",))

        threading.Thread(target=work, name="basalt-control", daemon=True).start()

    def _open(self):
        url = "http://127.0.0.1:8090/" if self.servers["basalt"] else "http://127.0.0.1:8080/"
        try:
            os.startfile(url)
        except Exception as error:
            self._log("打开浏览器失败：%r" % error)

    def _tail_log(self):
        candidates = [os.path.join(ROOT, item[2]) for _index, item in enumerate(STRATA_MODELS)
                      if os.path.exists(os.path.join(ROOT, item[2]))]
        if os.path.exists(BASALT_LOG):
            candidates.append(BASALT_LOG)
        if not candidates:
            self._log("还没有找到服务日志。")
            return
        best = max(candidates, key=os.path.getmtime)
        self._log("正在读取最近日志…")

        def read_tail():
            try:
                with open(best, "rb") as logfile:
                    logfile.seek(0, os.SEEK_END)
                    size = logfile.tell()
                    logfile.seek(max(0, size - 65536), os.SEEK_SET)
                    lines = logfile.read().decode("utf-8", "replace").splitlines()[-16:]
                self.events.put(("log_file", os.path.basename(best), lines))
            except Exception as error:
                self._post_log("读取日志失败：%r" % error)

        threading.Thread(target=read_tail, name="read-service-log", daemon=True).start()

    def _on_close(self):
        if any(self.servers.values()) or any(self.busy.values()):
            if not messagebox.askyesno("退出控制台", "服务仍在运行或正在启动。\n退出控制台不会停止服务，确定退出吗？"):
                return
        self.poll_stop.set()
        self.destroy()


if __name__ == "__main__":
    Launcher().mainloop()

