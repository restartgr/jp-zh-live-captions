"""日中字幕：读取 Windows 11「实时辅助字幕」识别出的日语，翻译成中文显示在可调整大小的窗口里。"""
import ctypes
import os
import queue
import re
import threading
import time
import tkinter as tk
import winreg
from tkinter import filedialog, messagebox, simpledialog, ttk

import credentials
import transcript
from board import Board
from segmenter import Segmenter
from translator import translate
from view import CaptionView

PREFS = r"Software\TeamsCC"
BG, PANEL = "#15211e", "#1d2b27"


def get_pref(name, default):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PREFS) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return type(default)(value)
    except (OSError, ValueError):
        return default


def set_pref(name, value):
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PREFS) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))
    except OSError:
        pass


def on_screen(geometry):
    """True if the saved window position is still on a connected monitor."""
    match = re.fullmatch(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", geometry)
    if not match:
        return False
    width, height, x, y = (int(v) for v in match.groups())
    metrics = ctypes.windll.user32.GetSystemMetrics
    left, top, total_w, total_h = (metrics(i) for i in (76, 77, 78, 79))
    return width >= 300 and height >= 120 and left <= x + 80 <= left + total_w \
        and top <= y + 20 <= top + total_h


class App:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.board = Board()
        self.token = None
        self.capture_thread = None
        self.reader = None
        self.quitting = False
        self.load_keys()

        root.title("日中字幕")
        root.configure(bg=BG)
        root.minsize(320, 150)
        saved = get_pref("Geometry", "")
        if on_screen(saved):
            root.geometry(saved)
        else:
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            width, height = min(820, sw - 40), min(280, sh // 3)
            root.geometry(f"{width}x{height}+{(sw - width) // 2}+{max(0, sh - height - 90)}")
        self.topmost = tk.BooleanVar(root, value=get_pref("Topmost", "1") == "1")
        self.hide_system = tk.BooleanVar(root, value=get_pref("HideSystem", "1") == "1")
        self.font_size = get_pref("FontSize", 18)
        self.alpha = tk.DoubleVar(root, value=min(1.0, max(0.4, get_pref("Alpha", 0.95))))
        root.attributes("-topmost", self.topmost.get())
        root.attributes("-alpha", self.alpha.get())

        style = ttk.Style(root)
        style.configure("Bar.TFrame", background=PANEL)
        style.configure("Bar.TCheckbutton", background=PANEL, foreground="#dfe9e4")

        bar = ttk.Frame(root, style="Bar.TFrame", padding=(6, 4))
        bar.pack(fill="x")
        self.toggle = ttk.Button(bar, text="开始字幕", command=self.toggle_capture)
        self.toggle.pack(side="left")
        ttk.Button(bar, text="系统字幕窗口", command=self.show_system).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="清空", command=self.clear).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="导出对照", command=self.export).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="A+", width=3, command=lambda: self.zoom(2)).pack(side="right")
        ttk.Button(bar, text="A-", width=3, command=lambda: self.zoom(-2)).pack(side="right", padx=(0, 2))
        ttk.Checkbutton(bar, text="置顶", variable=self.topmost, style="Bar.TCheckbutton",
                        command=self.topmost_changed).pack(side="right", padx=6)

        bar2 = ttk.Frame(root, style="Bar.TFrame", padding=(6, 0, 6, 4))
        bar2.pack(fill="x")
        provider = ttk.Combobox(bar2, values=("Google", "Azure"), textvariable=self.provider,
                                state="readonly", width=8)
        provider.pack(side="left")
        provider.bind("<<ComboboxSelected>>", lambda _: self.provider_changed())
        # On Windows the mouse wheel silently changes a combobox; only allow deliberate clicks.
        provider.bind("<MouseWheel>", lambda _: "break")
        ttk.Button(bar2, text="API 密钥", command=self.configure_api).pack(side="left", padx=(4, 0))
        ttk.Button(bar2, text="测试翻译", command=self.test_connection).pack(side="left", padx=(4, 0))
        ttk.Checkbutton(bar2, text="隐藏系统字幕", variable=self.hide_system, style="Bar.TCheckbutton",
                        command=lambda: set_pref("HideSystem", int(self.hide_system.get()))
                        ).pack(side="left", padx=8)
        ttk.Scale(bar2, from_=0.4, to=1.0, variable=self.alpha, length=90,
                  command=lambda _: root.attributes("-alpha", self.alpha.get())).pack(side="right")
        tk.Label(bar2, text="透明度", bg=PANEL, fg="#dfe9e4").pack(side="right")

        self.status = tk.Label(root, anchor="w", bg=PANEL, fg="#aeccbf", padx=8)
        self.status.pack(side="bottom", fill="x")
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(body, bg=BG, fg="white", wrap="char", bd=0, padx=12, pady=8,
                            highlightthickness=0, cursor="arrow")
        self.text.pack(side="left", fill="both", expand=True)
        self.view = CaptionView(self.text, scroll)
        self.apply_font()

        self.status.config(text="点「开始字幕」。首次使用请先看说明，把系统实时辅助字幕的语言设为日语。")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll()

    # ---------- settings ----------
    def load_keys(self):
        self.keys = {"Google": os.getenv("GOOGLE_TRANSLATE_API_KEY", "").strip(),
                     "Azure": os.getenv("AZURE_TRANSLATOR_KEY", "").strip()}
        self.region = os.environ.get("AZURE_TRANSLATOR_REGION", "").strip()
        for name in self.keys:
            try:
                saved = credentials.load(name)
            except (OSError, ValueError, KeyError):
                continue
            if saved:
                self.keys[name] = saved["key"]
                if name == "Azure":
                    self.region = saved.get("region", "")
        default = "Azure" if self.keys["Azure"] and not self.keys["Google"] else "Google"
        saved = get_pref("Provider", default)
        self.provider = tk.StringVar(self.root, value=saved if saved in self.keys else default)

    def provider_changed(self):
        set_pref("Provider", self.provider.get())
        if self.token:
            self.stop("已切换翻译服务，请重新开始字幕。")

    def configure_api(self):
        provider = self.provider.get()
        key = simpledialog.askstring(provider, f"输入 {provider} 翻译 API 密钥（保存到本机凭据管理器；留空可清除）",
                                     show="*", parent=self.root, initialvalue=self.keys[provider])
        if key is None:
            return False
        region = self.region if provider == "Azure" else ""
        if provider == "Azure" and key.strip():
            region = simpledialog.askstring("Azure Translator", "资源区域（Global 可留空）",
                                            parent=self.root, initialvalue=self.region)
            if region is None:
                return False
        try:
            credentials.save(provider, key.strip(), region.strip())
        except OSError as exc:
            self.status.config(text=f"保存系统凭据失败：{exc}")
            return False
        if provider == "Azure":
            self.region = region.strip()
        self.keys[provider] = key.strip()
        self.status.config(text="密钥已保存，下次打开会自动读取。" if key.strip() else "已清除密钥。")
        return bool(key.strip())

    def test_connection(self):
        provider = self.provider.get()
        if not self.keys[provider] and not self.configure_api():
            return
        key, region = self.keys[provider], self.region
        self.status.config(text="正在测试翻译…")

        def check():
            try:
                result = translate("明日の会議は午後三時です。", key, region, provider)
                self.events.put((None, "status", "翻译连接成功 · " + result))
            except Exception as exc:
                self.events.put((None, "status", str(exc)))
        threading.Thread(target=check, daemon=True).start()

    def topmost_changed(self):
        self.root.attributes("-topmost", self.topmost.get())
        set_pref("Topmost", int(self.topmost.get()))

    def zoom(self, step):
        self.font_size = min(48, max(10, self.font_size + step))
        set_pref("FontSize", self.font_size)
        self.apply_font()
        self.view.keep_up()

    def apply_font(self):
        size = self.font_size
        self.text.tag_configure("zh", font=("Microsoft YaHei UI", size), foreground="#ffffff",
                                spacing3=max(6, size // 2))
        self.text.tag_configure("jp", font=("Yu Gothic UI", max(9, round(size * 0.6))),
                                foreground="#8fa89e", spacing1=2)
        self.text.tag_configure("live", foreground="#c7d8d0")
        self.text.tag_configure("skipped", font=("Microsoft YaHei UI", max(9, round(size * 0.6))),
                                foreground="#7d8f88")

    # ---------- capture ----------
    def toggle_capture(self):
        if self.token:
            self.stop("已停止，字幕已清空。")
            count = len(self.board.record)
            if count:
                self.status.config(text=f"已停止。本轮共 {count} 句，点「导出对照」保存中日对照文本。")
        else:
            self.start()

    def start(self):
        # Meeting text only ever goes to the service the user selected.
        provider = self.provider.get()
        if not self.keys[provider]:
            prompt = f"当前选择的是 {provider}，还没有它的 API 密钥，请先填写。"
            self.status.config(text=prompt)
            if not self.configure_api():
                if self.status.cget("text") in (prompt, "已清除密钥。"):   # keep a save error visible
                    self.status.config(text=f"未开始：{provider} 还没有 API 密钥。")
                return
        if self.capture_thread and self.capture_thread.is_alive():
            self.status.config(text="正在停止上一次的字幕，请稍后再点。")
            return
        if not self.keep_record("开始新一轮"):
            return
        token = self.token = threading.Event()
        self.board.start()
        self.toggle.config(text="停止字幕")
        self.status.config(text="正在打开系统实时辅助字幕…")
        key, region = self.keys[provider], self.region
        self.capture_thread = threading.Thread(
            target=self.capture, args=(token, self.hide_system.get(), provider), daemon=True)
        self.capture_thread.start()
        threading.Thread(target=self.translations, args=(token, key, region, provider),
                         daemon=True).start()

    def stop(self, message):
        """Stop listening and empty the window and queue, so old captions never linger on screen."""
        if self.token:
            self.token.set()
        self.token = None
        self.board.stop()
        self.toggle.config(text="开始字幕")
        self.status.config(text=message)

    def send(self, token, kind, value):
        if not token.is_set():
            self.events.put((token, kind, value))

    def capture(self, token, hide_system, provider):
        # Runs in its own thread: never touch Tk variables or widgets here.
        try:
            import uiautomation as auto
            import livecaptions
        except Exception as exc:
            self.send(token, "error", f"缺少界面读取组件：{exc}")
            return
        with auto.UIAutomationInitializerInThread():
            reader = livecaptions.Reader()
            try:
                reader.open()
                self.reader = reader
                generation, segmenter = None, None
                last_seen = ""      # last non-blank frame, so a blank read right after Clear can't reset the baseline
                hidden = False
                waiting = time.monotonic()
                told = False
                while not token.is_set():
                    if not reader.alive():
                        self.send(token, "status", "系统实时字幕被关闭了，正在重新打开…")
                        reader.open()
                        hidden, waiting, told = False, time.monotonic(), False
                        if segmenter is not None:
                            # A fresh window only shows speech from after it opened (still after
                            # Start/Clear): don't align it with the old window's text. Row ids go on,
                            # so rows already shown keep theirs.
                            segmenter = Segmenter(segmenter.next_id)
                            segmenter.feed("", time.monotonic())
                            last_seen = ""
                    current = self.board.generation
                    text = reader.read()
                    if self.board.generation != current:
                        continue    # Clear/Stop happened during the read: take a fresh sample
                    if text is None:
                        if not told and time.monotonic() - waiting > 6:
                            told = True
                            reader.show()
                            self.send(token, "status", "读不到系统字幕文字：请在弹出的「实时辅助字幕」窗口完成首次设置，"
                                                       "并在其设置里把语言切换为日语。")
                        token.wait(0.4)
                        continue
                    if not hidden:
                        hidden = True
                        if hide_system:
                            reader.hide()
                        self.send(token, "status", "正在听电脑声音（日语）· 识别在本机，文字发送至 "
                                                   + provider + " 翻译")
                    if generation != current:
                        # Started, or the user clicked Clear: what was on screen in this sample,
                        # read after the click, is the new baseline and is never sent.
                        generation, segmenter = current, Segmenter()
                        if not text.strip() and last_seen:
                            # A blank read (often a UI Automation glitch): what was on screen
                            # before the click stays baseline, so it can't come back as new speech.
                            segmenter.feed(last_seen, time.monotonic())
                    if text.strip():
                        last_seen = text
                    updates = segmenter.feed(text, time.monotonic())
                    for row_id in segmenter.gone:
                        self.send(token, "gone", (generation, row_id))
                    for update in updates:
                        self.send(token, "row", (generation, *update, segmenter.after.get(update[0]),
                                                 segmenter.before.get(update[0])))
                    token.wait(0.1)
            except Exception as exc:
                self.send(token, "error", str(exc) or repr(exc))
            finally:
                self.reader = None
                reader.close(quit=self.quitting)

    def translations(self, token, key, region, provider):
        while True:
            job = self.board.next_job(token)
            if job is None:
                return
            if token.is_set() or not self.board.is_current(job[0]):
                continue    # cleared or stopped after it was dequeued: never send it
            try:
                self.send(token, "zh", (*job, translate(job[2], key, region, provider)))
            except Exception as exc:
                self.send(token, "status", f"翻译失败：{exc}")
                token.wait(2)

    def show_system(self):
        reader = self.reader
        if reader:
            self.hide_system.set(False)
            set_pref("HideSystem", 0)
            reader.show()
        else:
            try:
                os.startfile("ms-settings:easeofaccess-closedcaptioning")
            except OSError:
                pass
            self.status.config(text="字幕未开始。可按 Win+Ctrl+L 打开系统实时辅助字幕，在其设置里选日语。")

    # ---------- display ----------
    def clear(self):
        # Queued text and row events still in self.events belong to the old generation
        # and are dropped; a request already on its way cannot be recalled, but its
        # result is discarded instead of being shown.
        self.board.clear()
        self.status.config(text="已清空字幕和尚未发送的翻译；本轮记录仍可导出。" if self.token
                           else "已清空，上一轮的记录也已删除。")

    # ---------- export ----------
    def export(self):
        """Save this session (or the last one) as Japanese/Chinese text. True if saved."""
        record = self.board.export()
        if not record:
            self.status.config(text="还没有可以导出的字幕。")
            return False
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出中日对照", initialfile=transcript.file_name(record),
            defaultextension=".txt", filetypes=[("文本文件", "*.txt")])
        if not path:
            return False
        record = self.board.export()    # captions may have gone on while the dialog was open
        try:
            with open(path, "w", encoding="utf-8-sig") as file:
                file.write(transcript.to_text(record))
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return False
        self.board.saved()
        self.status.config(text=f"已导出 {len(record)} 句：{path}")
        return True

    def keep_record(self, action):
        """Offer to export before the record is lost. False if the user wants to stay."""
        if not self.board.unsaved or not self.board.record:
            return True
        answer = messagebox.askyesnocancel(
            "还没有导出", f"有 {len(self.board.record)} 句中日对照还没有导出，{action}后就找不回来了。\n\n要先导出吗？",
            parent=self.root)
        if answer is None:
            return False
        return self.export() if answer else True

    def poll(self):
        while True:
            try:
                token, kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if token is not None and token is not self.token:
                continue
            if kind == "status":
                self.status.config(text=value)
            elif kind == "error":
                self.stop(value + "（字幕已清空）")
            elif kind == "row":
                self.board.update(*value)
            elif kind == "gone":
                self.board.remove(*value)
            elif kind == "zh":
                self.board.translated(*value)
        rows = self.board.snapshot()
        if rows is not None:
            self.view.render(rows)
        self.root.after(80, self.poll)

    def close(self):
        if not self.keep_record("关闭"):
            return
        if self.root.state() == "normal":
            set_pref("Geometry", self.root.geometry())
        set_pref("Alpha", round(self.alpha.get(), 2))
        thread = self.capture_thread
        self.quitting = True    # closing the app closes Live Captions too
        self.stop("")
        if thread:
            thread.join(6)  # let the reader close the system captions window
        self.root.destroy()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    app = tk.Tk()
    App(app)
    app.mainloop()
