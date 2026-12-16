# -*- coding: utf-8 -*-
"""YT Studio 4K - native desktop interface (no browser, no web server)."""
from __future__ import annotations

import io
import json
import os
import queue
import sys
import threading
import time
import urllib.request
from pathlib import Path
from tkinter import filedialog

_TCL = Path(sys.prefix) / "Library" / "lib"     # bundled Windows runtime: tell Tk where its scripts are
if (_TCL / "tcl8.6").is_dir():
    os.environ.setdefault("TCL_LIBRARY", str(_TCL / "tcl8.6"))
    os.environ.setdefault("TK_LIBRARY", str(_TCL / "tk8.6"))

import customtkinter as ctk
from PIL import Image

import core
from i18n import I18N

APP_TITLE = "YT Studio 4K"
HERE = Path(__file__).resolve().parent
GUI_PREFS = core.DATA_DIR / "gui.json"
IS_WIN = sys.platform.startswith("win")
FAMILY = "Segoe UI" if IS_WIN else None

# (light, dark)
BG = ("#f1f3f6", "#15171b")
SIDE = ("#ffffff", "#1b1e23")
PANEL = ("#ffffff", "#202429")
PANEL2 = ("#f1f3f6", "#272c33")
INPUT = ("#ffffff", "#181b1f")
HOVER = ("#e6e9ee", "#2e343c")
BORDER = ("#d5d9e0", "#31363e")
TEXT = ("#161b22", "#eef1f5")
MUTED = ("#667085", "#8d97a6")
ACCENT = ("#14a85a", "#2ccb73")
ACCENT_H = ("#0f9650", "#3ddb83")
ACCENT_INK = ("#ffffff", "#04170d")
ACCENT_SOFT = ("#d8f3e4", "#173a2a")
BLUE = ("#2563eb", "#4c9bff")
WARN = ("#c77700", "#f5a524")
DANGER = ("#d92d3f", "#ff5d6c")

VIDEO_FORMATS = [("mp4", "MP4 - most compatible"), ("mkv", "MKV - flexible container"), ("webm", "WebM - VP9 / Opus")]
AUDIO_FORMATS = [("mp3", "MP3"), ("m4a", "M4A (AAC)"), ("flac", "FLAC - lossless"), ("wav", "WAV - lossless")]
AUDIO_EXTS = ("mp3", "m4a", "flac", "wav")
AUDIO_PROFILES = [("320", "Studio 320 kbps", "Hi-Res"), ("256", "High 256 kbps", "Crisp"),
                  ("192", "Standard 192 kbps", "Balanced"), ("128", "Compact 128 kbps", "Small")]
DEFAULT_VIDEO_PROFILES = [
    {"quality": "best", "label": "Max Quality", "fps": 0, "vcodec": "Auto", "estimated_size": 0},
    {"quality": "2160", "label": "4K UHD", "fps": 0, "vcodec": "VP9/AV1", "estimated_size": 0},
    {"quality": "1440", "label": "2K QHD", "fps": 0, "vcodec": "VP9", "estimated_size": 0},
    {"quality": "1080", "label": "1080p FHD", "fps": 0, "vcodec": "H.264", "estimated_size": 0},
    {"quality": "720", "label": "720p HD", "fps": 0, "vcodec": "H.264", "estimated_size": 0},
    {"quality": "480", "label": "480p SD", "fps": 0, "vcodec": "H.264", "estimated_size": 0},
]
LANGS = {"en": "English", "es": "Español", "fr": "Français", "de": "Deutsch",
         "ja": "日本語", "zh": "中文", "hi": "हिन्दी", "si": "සිංහල"}
ACTIVE = ("queued", "downloading", "converting")


# ----------------------------------------------------------------------------- helpers
def font(size=13, weight="normal"):
    return ctk.CTkFont(family=FAMILY, size=size, weight=weight)


def hbytes(n) -> str:
    if not n:
        return ""
    v, i = float(n), 0
    units = ["B", "KB", "MB", "GB", "TB"]
    while v >= 1024 and i < 4:
        v /= 1024
        i += 1
    return f"{v:.0f} {units[i]}" if i == 0 else f"{v:.1f} {units[i]}"


def hdur(sec) -> str:
    if not sec:
        return "LIVE"
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def hviews(n) -> str:
    if not n:
        return ""
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            return f"{n / div:.1f}{suf} views"
    return f"{n} views"


def hdate(s) -> str:
    if not s or len(s) != 8:
        return ""
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    try:
        return f"{months[int(s[4:6]) - 1]} {int(s[6:8])}, {s[:4]}"
    except Exception:
        return ""


def res_tag(q) -> str:
    if q == "best":
        return "MAX"
    try:
        n = int(q)
    except Exception:
        return ""
    return "8K" if n >= 4320 else "4K" if n >= 2160 else "2K" if n >= 1440 else "FHD" if n >= 1080 else "HD" if n >= 720 else ""


def clip(text: str, n: int) -> str:
    text = text or ""
    return text if len(text) <= n else text[: n - 1] + "…"


def load_prefs() -> dict:
    try:
        return json.loads(GUI_PREFS.read_text("utf-8"))
    except Exception:
        return {}


def save_prefs(p: dict):
    try:
        GUI_PREFS.parent.mkdir(parents=True, exist_ok=True)
        GUI_PREFS.write_text(json.dumps(p), "utf-8")
    except Exception:
        pass


class Thumbs:
    """Downloads thumbnails in the background and caches them as CTkImages."""

    def __init__(self, app):
        self.app = app
        self.cache: dict[tuple, ctk.CTkImage] = {}
        self.pending: set[tuple] = set()

    def get(self, url: str, size: tuple[int, int], cb):
        if not url:
            return
        key = (url, size)
        if key in self.cache:
            cb(self.cache[key])
            return
        if key in self.pending:
            return
        self.pending.add(key)

        def work():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                data = urllib.request.urlopen(req, timeout=15).read()
                img = Image.open(io.BytesIO(data)).convert("RGB")
                w, h = img.size
                target = size[0] / size[1]
                if w / h > target:
                    nw = int(h * target)
                    img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
                else:
                    nh = int(w / target)
                    img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
                img = img.resize((size[0] * 2, size[1] * 2), Image.LANCZOS)
                self.app.bg_done(lambda: self._finish(key, img, cb))
            except Exception:
                self.pending.discard(key)

        threading.Thread(target=work, daemon=True).start()

    def _finish(self, key, img, cb):
        self.pending.discard(key)
        ci = ctk.CTkImage(light_image=img, dark_image=img, size=key[1])
        self.cache[key] = ci
        try:
            cb(ci)
        except Exception:
            pass


def tag(parent, text, fg=PANEL2, color=MUTED):
    return ctk.CTkLabel(parent, text=text, font=font(11, "bold"), fg_color=fg, text_color=color,
                        corner_radius=6, height=20, padx=8)


def primary_btn(parent, text, command, width=0, height=40, **kw):
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=10,
                         fg_color=ACCENT, hover_color=ACCENT_H, text_color=ACCENT_INK, font=font(13, "bold"), **kw)


def ghost_btn(parent, text, command, width=0, height=40, **kw):
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=10,
                         fg_color=PANEL2, hover_color=HOVER, text_color=TEXT, border_width=1,
                         border_color=BORDER, font=font(13, "bold"), **kw)


def small_btn(parent, text, command, danger=False, accent=False):
    return ctk.CTkButton(parent, text=text, command=command, width=0, height=28, corner_radius=8,
                         fg_color="transparent", hover_color=HOVER, font=font(12, "bold"),
                         text_color=DANGER if danger else ACCENT if accent else MUTED)


# ----------------------------------------------------------------------------- job row
class JobRow(ctk.CTkFrame):
    def __init__(self, parent, app, jid):
        super().__init__(parent, fg_color=PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        self.app, self.jid = app, jid
        self.sig = None
        self.thumb_url = None
        self.grid_columnconfigure(1, weight=1)

        self.thumb = ctk.CTkLabel(self, text="", width=148, height=83, fg_color=PANEL2, corner_radius=9)
        self.thumb.grid(row=0, column=0, rowspan=1, padx=12, pady=12, sticky="n")

        info = ctk.CTkFrame(self, fg_color="transparent")
        info.grid(row=0, column=1, sticky="nsew", pady=12)
        info.grid_columnconfigure(0, weight=1)
        self.title = ctk.CTkLabel(info, text="", font=font(14, "bold"), anchor="w", justify="left", text_color=TEXT)
        self.title.grid(row=0, column=0, sticky="ew")
        self.tags = ctk.CTkFrame(info, fg_color="transparent")
        self.tags.grid(row=1, column=0, sticky="w", pady=(5, 5))
        self.bar = ctk.CTkProgressBar(info, height=7, corner_radius=4, fg_color=PANEL2, progress_color=ACCENT)
        self.bar.grid(row=2, column=0, sticky="ew", pady=(0, 5))
        self.bar.set(0)
        self.meta = ctk.CTkLabel(info, text="", font=font(12), text_color=MUTED, anchor="w")
        self.meta.grid(row=3, column=0, sticky="w")

        self.actions = ctk.CTkFrame(self, fg_color="transparent")
        self.actions.grid(row=0, column=2, padx=(0, 10), sticky="e")

    def update_from(self, d: dict):
        status = d["status"]
        done = status == "completed"
        self.title.configure(text=clip(d.get("title") or "Fetching information…", 88))

        # thumbnail
        url = d.get("thumbnail") or ""
        if url and url != self.thumb_url:
            self.thumb_url = url
            self.app.thumbs.get(url, (148, 83), lambda im: self.thumb.configure(image=im))

        pct = max(0.0, min(100.0, d.get("progress") or 0)) / 100
        self.bar.set(1.0 if done else pct)
        color = (ACCENT if status in ("downloading", "queued", "completed", "converting")
                 else WARN if status == "paused" else DANGER)
        self.bar.configure(progress_color=color)
        if status == "converting":
            self.bar.configure(mode="indeterminate")
            self.bar.start()
        else:
            self.bar.stop()
            self.bar.configure(mode="determinate")
            self.bar.set(1.0 if done else pct)

        # meta line
        bits = []
        if status == "downloading":
            bits.append(f"{pct * 100:.0f}%")
        bits.append(d.get("message") or status)
        if d.get("total_bytes"):
            bits.append(f"{hbytes(d.get('downloaded_bytes'))} / {hbytes(d['total_bytes'])}")
        elif d.get("file_size"):
            bits.append(hbytes(d["file_size"]))
        if d.get("speed"):
            bits.append(d["speed"])
        if d.get("eta"):
            bits.append(f"ETA {d['eta']}")
        self.meta.configure(text="   •   ".join(bits), text_color=ACCENT if done else MUTED)

        # tags + actions only change when the "shape" changes
        sig = (status, d.get("format"), d.get("quality"), d.get("mode"))
        if sig != self.sig:
            self.sig = sig
            self._build_tags(d)
            self._build_actions(d)

    def _build_tags(self, d):
        for w in self.tags.winfo_children():
            w.destroy()
        tag(self.tags, (d.get("format") or "").upper()).pack(side="left", padx=(0, 6))
        q = self._quality_label(d)
        if q:
            tag(self.tags, q, ACCENT_SOFT if False else PANEL2, BLUE).pack(side="left", padx=(0, 6))
        st = d["status"]
        if st == "completed":
            tag(self.tags, "COMPLETED", ACCENT_SOFT, ACCENT).pack(side="left")
        elif st == "paused":
            tag(self.tags, "PAUSED", PANEL2, WARN).pack(side="left")
        elif st in ("error", "cancelled"):
            tag(self.tags, st.upper(), PANEL2, DANGER).pack(side="left")

    @staticmethod
    def _quality_label(d):
        if d.get("kind") == "convert" or d.get("mode") == "subtitles":
            return ""
        q = str(d.get("quality") or "")
        if q == "best":
            return "MAX"
        if d.get("mode") == "audio":
            return f"{q}k" if q.isdigit() else "LOSSLESS"
        if q.isdigit():
            r = res_tag(q)
            return f"{q}p" + (f" {r}" if r in ("4K", "8K", "2K") else "")
        return q

    def _build_actions(self, d):
        for w in self.actions.winfo_children():
            w.destroy()
        st, jid = d["status"], self.jid
        J = core.JOBS
        btns = []
        if st == "completed":
            btns.append(("Open", lambda: J.action(jid, "open"), "accent"))
            btns.append(("Folder", lambda: J.action(jid, "reveal"), ""))
        if d.get("kind") == "youtube" and st in ("queued", "downloading"):
            btns.append(("Pause", lambda: J.action(jid, "pause"), ""))
        if d.get("kind") == "youtube" and st in ("paused", "error", "cancelled"):
            btns.append(("Resume", lambda: J.action(jid, "resume"), "accent"))
        if st in ("queued", "downloading", "converting", "paused"):
            btns.append(("Cancel", lambda: J.action(jid, "cancel"), "danger"))
        btns.append(("Remove", lambda: self.app.remove_job(jid), "danger"))
        for text, cmd, kind in btns:
            small_btn(self.actions, text, cmd, danger=kind == "danger", accent=kind == "accent").pack(side="left", padx=1)


# ----------------------------------------------------------------------------- dialogs
class Dialog(ctk.CTkToplevel):
    def __init__(self, app, title, w, h):
        super().__init__(app)
        self.app = app
        self.title(title)
        self.configure(fg_color=PANEL)
        self.geometry(f"{w}x{h}")
        self.minsize(w - 80, min(h, 420))
        self.transient(app)
        self.after(60, self._center, w, h)
        self.after(120, self._front)
        self.after(200, self._grab)
        self.bind("<Escape>", lambda e: self.destroy())
        if IS_WIN:
            self.after(260, lambda: self._set_icon())

    def _set_icon(self):
        try:
            self.iconbitmap(str(HERE / "icon.ico"))
        except Exception:
            pass

    def _center(self, w, h):
        try:
            x = self.app.winfo_rootx() + (self.app.winfo_width() - w) // 2
            y = self.app.winfo_rooty() + (self.app.winfo_height() - h) // 2
            self.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def _front(self):
        try:
            self.lift()
            self.attributes("-topmost", True)
            self.after(300, lambda: self.attributes("-topmost", False))
            self.focus_force()
        except Exception:
            pass

    def _grab(self):
        try:
            self.grab_set()
            self.focus_set()
        except Exception:
            pass


class DownloadDialog(Dialog):
    def __init__(self, app, meta):
        super().__init__(app, app.tr("dl_dialog_title", "Download"), 760, 740)
        self.meta = meta
        self.mode = "video"
        self.quality = "best"
        self.profiles = meta.get("quality_profiles") or DEFAULT_VIDEO_PROFILES
        self.subs = meta.get("subtitles") or []
        self.tracks = meta.get("audio_tracks") or []
        s = core.SETTINGS.get()

        # header
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(20, 6))
        self.thumb = ctk.CTkLabel(head, text="", width=190, height=107, fg_color=PANEL2, corner_radius=10)
        self.thumb.pack(side="left")
        app.thumbs.get(meta.get("thumbnail", ""), (190, 107), lambda im: self.thumb.configure(image=im))
        txt = ctk.CTkFrame(head, fg_color="transparent")
        txt.pack(side="left", fill="both", expand=True, padx=(16, 0))
        ctk.CTkLabel(txt, text=clip(meta.get("title", ""), 110), font=font(16, "bold"), wraplength=480,
                     justify="left", anchor="w", text_color=TEXT).pack(anchor="w")
        sub = "  •  ".join(x for x in (meta.get("uploader"), hviews(meta.get("view_count")),
                                      hdate(meta.get("upload_date")), hdur(meta.get("duration"))) if x)
        ctk.CTkLabel(txt, text=sub, font=font(12), text_color=MUTED, anchor="w", wraplength=480,
                     justify="left").pack(anchor="w", pady=(6, 0))

        # tabs
        self._tab_values = [app.tr("tab_video", "Video"), app.tr("tab_audio", "Audio"), app.tr("tab_subtitles", "Subtitles")]
        self.tabs = ctk.CTkSegmentedButton(
            self, values=self._tab_values,
            command=self._tab_changed, height=36, font=font(13, "bold"), corner_radius=10,
            selected_color=ACCENT, selected_hover_color=ACCENT_H, unselected_color=PANEL2,
            unselected_hover_color=HOVER, text_color=TEXT, fg_color=PANEL2)
        self.tabs.pack(fill="x", padx=22, pady=(12, 8))
        self._tab_names = ["video", "audio", "subtitles"]

        # options row
        self.opts = ctk.CTkFrame(self, fg_color="transparent")
        self.opts.pack(fill="x", padx=22)
        self.fmt_var = ctk.StringVar()
        self.sub_var = ctk.StringVar(value="No subtitles")
        self.lang_var = ctk.StringVar(value="Original / Default")
        self.sub_only_var = ctk.StringVar()
        self.cols = []
        self.fmt_menu = self._labeled(self.opts, app.tr("container_format", "Format"), self.fmt_var, [], self._fmt_changed, 0)
        self.sub_names = {x["name"]: x["code"] for x in self.subs}
        self.sub_menu = self._labeled(self.opts, app.tr("subtitles_lang", "Subtitles"), self.sub_var,
                                      ["No subtitles"] + list(self.sub_names), None, 1)
        self.track_names = {x["name"]: x["code"] for x in self.tracks}
        self.lang_menu = self._labeled(self.opts, app.tr("audio_track", "Audio Language"), self.lang_var,
                                       ["Original / Default"] + list(self.track_names), None, 2)
        for i in range(3):
            self.opts.grid_columnconfigure(i, weight=1, uniform="o")

        # body: quality table / subtitles pane
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=22, pady=(10, 0))
        self.table = ctk.CTkFrame(self.body, fg_color=INPUT, corner_radius=12, border_width=1, border_color=BORDER)
        hdr = ctk.CTkFrame(self.table, fg_color=PANEL2, corner_radius=0, height=30)
        hdr.pack(fill="x", padx=1, pady=(1, 0))
        self._cols(hdr)
        for i, t in enumerate((" ", app.tr("col_quality", "QUALITY").upper(), "FPS", "CODEC", app.tr("col_size", "SIZE").upper())):
            ctk.CTkLabel(hdr, text=t, font=font(10, "bold"), text_color=MUTED, anchor="w").grid(
                row=0, column=i, pady=5, padx=(0, 14) if i == 4 else 0, sticky="e" if i == 4 else "w")
        self.rows_frame = ctk.CTkScrollableFrame(self.table, fg_color="transparent", corner_radius=0)
        self.rows_frame.pack(fill="both", expand=True, padx=1, pady=1)
        self.subs_pane = ctk.CTkFrame(self.body, fg_color="transparent")
        self.sub_only_menu = self._labeled(self.subs_pane, app.tr("subtitles_lang", "Subtitles"), self.sub_only_var,
                                           list(self.sub_names) or ["—"], None, 0)
        self.subs_pane.grid_columnconfigure(0, weight=1)
        msg = "Subtitles are saved as a standalone .srt file in your download folder."
        if not self.subs:
            msg = "This video has no subtitles available.\n" + msg
        ctk.CTkLabel(self.subs_pane, text=msg, font=font(12), text_color=MUTED, justify="left", anchor="w").grid(
            row=2, column=0, sticky="w", pady=(12, 0))
        if self.subs:
            self.sub_only_var.set(next(iter(self.sub_names)))

        self.embed_var = ctk.BooleanVar(value=bool(s.get("subtitle_embed", True)))
        self.embed_chk = ctk.CTkCheckBox(self, text=app.tr("embed_subs", "Embed selected subtitles into the video file"),
                                         variable=self.embed_var, fg_color=ACCENT, hover_color=ACCENT_H,
                                         checkmark_color=ACCENT_INK, font=font(13), text_color=TEXT)
        self.embed_chk.pack(anchor="w", padx=22, pady=(10, 0))

        # footer
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=22, pady=18)
        ctk.CTkLabel(foot, text=app.tr("download_in", "Download in:"), font=font(12), text_color=MUTED).pack(side="left")
        self.path_btn = ctk.CTkButton(foot, text=clip(str(core.download_dir()), 38), height=32, corner_radius=8,
                                      fg_color=PANEL2, hover_color=HOVER, text_color=TEXT, border_width=1,
                                      border_color=BORDER, font=font(12), command=self._change_dir)
        self.path_btn.pack(side="left", padx=8)
        self.dl_btn = primary_btn(foot, "⬇  " + app.tr("download_btn", "Download"), self._download, width=140)
        self.dl_btn.pack(side="right")
        ghost_btn(foot, app.tr("cancel", "Cancel"), self.destroy, width=96).pack(side="right", padx=8)

        # initial mode
        pref = s.get("smart_mode_quality")
        self.quality = next((p["quality"] for p in self.profiles if p["quality"] == pref), self.profiles[0]["quality"])
        self.tabs.set(app.tr("tab_video", "Video"))
        self._set_mode("video")

    @staticmethod
    def _cols(f):
        for i, (w, wt) in enumerate(((44, 0), (270, 0), (80, 0), (110, 0), (90, 1))):
            f.grid_columnconfigure(i, minsize=w, weight=wt)

    def _labeled(self, parent, label, var, values, cmd, col):
        f = ctk.CTkFrame(parent, fg_color="transparent")
        f.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0))
        ctk.CTkLabel(f, text=label, font=font(11, "bold"), text_color=MUTED, anchor="w").pack(anchor="w")
        m = ctk.CTkOptionMenu(f, variable=var, values=values or [" "], command=cmd, height=34, corner_radius=8,
                              fg_color=INPUT, button_color=PANEL2, button_hover_color=HOVER, text_color=TEXT,
                              dropdown_fg_color=PANEL, dropdown_text_color=TEXT, dropdown_hover_color=HOVER,
                              font=font(13), dropdown_font=font(13), dynamic_resizing=False)
        m.pack(fill="x", pady=(3, 0))
        m.frame = f
        return m

    # --- mode handling
    def _tab_changed(self, value):
        self._set_mode(self._tab_names[self._tab_values.index(value)])

    def _set_mode(self, mode):
        self.mode = mode
        media = mode != "subtitles"
        if media:
            self.subs_pane.pack_forget()
            self.table.pack(fill="both", expand=True)
        else:
            self.table.pack_forget()
            self.subs_pane.pack(fill="x", anchor="n")
        # show/hide per-mode option boxes
        self.sub_menu.frame.grid() if (mode == "video" and self.subs) else self.sub_menu.frame.grid_remove()
        self.lang_menu.frame.grid() if (media and self.tracks) else self.lang_menu.frame.grid_remove()
        self.fmt_menu.frame.grid() if media else self.fmt_menu.frame.grid_remove()
        if mode == "video":
            self.fmt_menu.configure(values=[l for _, l in VIDEO_FORMATS])
            pref = core.SETTINGS.get().get("smart_mode_format", "mp4")
            self.fmt_var.set(next((l for v, l in VIDEO_FORMATS if v == pref), VIDEO_FORMATS[0][1]))
            if not any(p["quality"] == self.quality for p in self.profiles):
                self.quality = self.profiles[0]["quality"]
        elif mode == "audio":
            self.fmt_menu.configure(values=[l for _, l in AUDIO_FORMATS])
            pref = core.SETTINGS.get().get("audio_format", "mp3")
            self.fmt_var.set(next((l for v, l in AUDIO_FORMATS if v == pref), AUDIO_FORMATS[0][1]))
            if self.quality not in [p[0] for p in AUDIO_PROFILES]:
                self.quality = core.SETTINGS.get().get("audio_quality", "320")
        if mode == "video":
            self.embed_chk.pack(anchor="w", padx=22, pady=(10, 0), before=self.dl_btn.master)
        else:
            self.embed_chk.pack_forget()
        self._render_rows()
        self.dl_btn.configure(state="disabled" if (mode == "subtitles" and not self.subs) else "normal")

    def _fmt_value(self):
        label = self.fmt_var.get()
        table = AUDIO_FORMATS if self.mode == "audio" else VIDEO_FORMATS
        return next((v for v, l in table if l == label), table[0][0])

    def _fmt_changed(self, _=None):
        self._render_rows()

    def _render_rows(self):
        for w in self.rows_frame.winfo_children():
            w.destroy()
        if self.mode == "subtitles":
            return
        dur = self.meta.get("duration") or 0
        rows = []
        if self.mode == "audio":
            fmt = self._fmt_value()
            if fmt in ("flac", "wav"):
                ctk.CTkLabel(self.rows_frame, text=f"{fmt.upper()} is lossless — the original audio is converted without quality loss,\nso no bitrate is needed.",
                             font=font(13), text_color=MUTED, justify="center").pack(pady=40)
                return
            for q, label, codec in AUDIO_PROFILES:
                size = f"~{hbytes(int(q) * 1000 / 8 * dur)}" if dur else ""
                rows.append((q, label, "HI-FI" if q == "320" else "", "—", codec, size))
        else:
            for p in self.profiles:
                q = p["quality"]
                tg = res_tag(q)
                res = "" if q == "best" else f"  ·  {q}p"
                rows.append((q, p["label"] + res, tg, f"{p['fps']} fps" if p.get("fps") else "—", p.get("vcodec") or "—",
                             f"~{hbytes(p['estimated_size'])}" if p.get("estimated_size") else "—"))
        for q, name, badge, fps, codec, size in rows:
            active = q == self.quality
            row = ctk.CTkFrame(self.rows_frame, fg_color=ACCENT_SOFT if active else "transparent", corner_radius=8, height=40)
            row.pack(fill="x", pady=1)
            row.pack_propagate(False)
            self._cols(row)
            dot = ctk.CTkLabel(row, text="◉" if active else "○", font=font(15), text_color=ACCENT if active else MUTED, anchor="w")
            dot.grid(row=0, column=0, padx=(14, 0), pady=7, sticky="w")
            nm = ctk.CTkFrame(row, fg_color="transparent", height=26)
            nm.grid(row=0, column=1, sticky="w")
            lbl = ctk.CTkLabel(nm, text=name, font=font(13, "bold"), text_color=TEXT, anchor="w")
            lbl.pack(side="left")
            kids = [dot, nm, lbl]
            if badge:
                hi = badge in ("MAX", "4K", "8K", "HI-FI")
                b = tag(nm, badge, ACCENT if hi else BLUE, ACCENT_INK if hi else ("#ffffff", "#ffffff"))
                b.pack(side="left", padx=8)
                kids.append(b)
            for i, txt in enumerate((fps, codec, size)):
                l = ctk.CTkLabel(row, text=txt, font=font(12), text_color=MUTED, anchor="e" if i == 2 else "w")
                l.grid(row=0, column=2 + i, sticky="e" if i == 2 else "w", padx=(0, 14) if i == 2 else 0)
                kids.append(l)
            for w in [row, *kids]:
                w.bind("<Button-1>", lambda e, qq=q: self._pick(qq))

    def _pick(self, q):
        self.quality = q
        self._render_rows()

    def _change_dir(self):
        d = filedialog.askdirectory(parent=self, initialdir=str(core.download_dir()), title="Choose download folder")
        if d:
            core.SETTINGS.update({"download_dir": d})
            self.path_btn.configure(text=clip(str(core.download_dir()), 38))
            self.app.refresh_path()

    def _download(self):
        m = self.meta
        base = {"url": m.get("url") or "", "title": m.get("title", ""), "thumbnail": m.get("thumbnail", "")}
        if self.mode == "subtitles":
            payload = {**base, "mode": "subtitles", "format": "srt", "quality": "best",
                       "subtitle_lang": self.sub_names.get(self.sub_only_var.get(), "en"), "audio_lang": "auto"}
        else:
            sub = self.sub_names.get(self.sub_var.get(), "none") if self.mode == "video" else "none"
            payload = {**base, "mode": self.mode, "format": self._fmt_value(), "quality": self.quality,
                       "subtitle_lang": sub, "audio_lang": self.track_names.get(self.lang_var.get(), "auto"),
                       "subtitle_embed": bool(self.embed_var.get())}
        core.JOBS.add(core.new_job(payload))
        self.app.after_enqueue()
        self.destroy()


class PlaylistDialog(Dialog):
    def __init__(self, app, data):
        super().__init__(app, data.get("title", "Playlist"), 760, 700)
        entries = data.get("entries") or []
        ctk.CTkLabel(self, text=clip(data.get("title", ""), 70), font=font(17, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=22, pady=(18, 0))
        ctk.CTkLabel(self, text=f"{len(entries)} videos" + (f"  •  {data['uploader']}" if data.get("uploader") else ""),
                     font=font(12), text_color=MUTED, anchor="w").pack(fill="x", padx=22)

        ctl = ctk.CTkFrame(self, fg_color="transparent")
        ctl.pack(fill="x", padx=22, pady=12)
        s = core.SETTINGS.get()
        self.mode_var = ctk.StringVar(value="Video")
        self.fmt_var = ctk.StringVar()
        self.q_var = ctk.StringVar()
        kw = dict(height=32, corner_radius=8, fg_color=INPUT, button_color=PANEL2, button_hover_color=HOVER,
                  text_color=TEXT, dropdown_fg_color=PANEL, dropdown_text_color=TEXT, dropdown_hover_color=HOVER, font=font(12))
        ctk.CTkOptionMenu(ctl, variable=self.mode_var, values=["Video", "Audio"], command=lambda _: self._fill(), width=100, **kw).pack(side="left")
        self.fmt_menu = ctk.CTkOptionMenu(ctl, variable=self.fmt_var, values=["mp4"], width=90, **kw)
        self.fmt_menu.pack(side="left", padx=8)
        self.q_menu = ctk.CTkOptionMenu(ctl, variable=self.q_var, values=["Max available"], width=150, **kw)
        self.q_menu.pack(side="left")
        small_btn(ctl, "Clear", lambda: self._all(False)).pack(side="right")
        small_btn(ctl, "Select all", lambda: self._all(True), accent=True).pack(side="right")

        self.list = ctk.CTkScrollableFrame(self, fg_color=INPUT, corner_radius=12, border_width=1, border_color=BORDER)
        self.list.pack(fill="both", expand=True, padx=22)
        self.items = []
        for e in entries:
            var = ctk.BooleanVar(value=True)
            f = ctk.CTkFrame(self.list, fg_color="transparent")
            f.pack(fill="x")
            ctk.CTkCheckBox(f, text="", variable=var, width=28, checkbox_width=20, checkbox_height=20, fg_color=ACCENT,
                            hover_color=ACCENT_H, checkmark_color=ACCENT_INK, command=self._count).pack(side="left", padx=(8, 0), pady=5)
            ctk.CTkLabel(f, text=f"{e['index']}.  {clip(e['title'], 74)}", font=font(13), text_color=TEXT, anchor="w").pack(side="left", padx=4)
            ctk.CTkLabel(f, text=hdur(e.get("duration")), font=font(12), text_color=MUTED).pack(side="right", padx=10)
            self.items.append((var, e))

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=22, pady=16)
        self.count = ctk.CTkLabel(foot, text="", font=font(12), text_color=MUTED)
        self.count.pack(side="left")
        self.go = primary_btn(foot, "⬇  Download", self._go, width=140)
        self.go.pack(side="right")
        ghost_btn(foot, "Cancel", self.destroy, width=96).pack(side="right", padx=8)
        self.fmt_menu.configure(command=None)
        self._fill()
        self._count()

    def _fill(self):
        s = core.SETTINGS.get()
        if self.mode_var.get() == "Audio":
            self.fmt_menu.configure(values=[v for v, _ in AUDIO_FORMATS])
            self.fmt_var.set(s.get("audio_format", "mp3"))
            self.q_map = {f"{q} kbps": q for q, _, _ in AUDIO_PROFILES}
            self.q_menu.configure(values=list(self.q_map))
            self.q_var.set(next((k for k, v in self.q_map.items() if v == s.get("audio_quality", "320")), "320 kbps"))
        else:
            self.fmt_menu.configure(values=[v for v, _ in VIDEO_FORMATS])
            self.fmt_var.set("mp4")
            self.q_map = {"Max available": "best", "4K (2160p)": "2160", "2K (1440p)": "1440", "1080p": "1080", "720p": "720", "480p": "480"}
            self.q_menu.configure(values=list(self.q_map))
            self.q_var.set(next((k for k, v in self.q_map.items() if v == s.get("smart_mode_quality", "1080")), "1080p"))

    def _all(self, state):
        for var, _ in self.items:
            var.set(state)
        self._count()

    def _count(self):
        n = sum(1 for v, _ in self.items if v.get())
        self.count.configure(text=f"{n} selected")
        self.go.configure(state="normal" if n else "disabled")

    def _go(self):
        mode = "audio" if self.mode_var.get() == "Audio" else "video"
        n = 0
        for var, e in self.items:
            if var.get() and e.get("url"):
                core.JOBS.add(core.new_job({"url": e["url"], "title": e["title"], "thumbnail": e.get("thumbnail", ""),
                                            "mode": mode, "format": self.fmt_var.get(), "quality": self.q_map.get(self.q_var.get(), "best")}))
                n += 1
        self.app.after_enqueue(f"{n} videos added to Downloads")
        self.destroy()


class BatchDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, app.tr("batch_title", "Batch Download URLs"), 620, 470)
        ctk.CTkLabel(self, text=app.tr("batch_title", "Batch Download URLs"), font=font(17, "bold"), text_color=TEXT).pack(anchor="w", padx=22, pady=(20, 4))
        ctk.CTkLabel(self, text="Paste several links, one per line. They download with the default\nformat and quality from Preferences.",
                     font=font(12), text_color=MUTED, justify="left").pack(anchor="w", padx=22)
        self.box = ctk.CTkTextbox(self, fg_color=INPUT, border_width=1, border_color=BORDER, corner_radius=10, font=font(13), text_color=TEXT)
        self.box.pack(fill="both", expand=True, padx=22, pady=12)
        self.err = ctk.CTkLabel(self, text="", text_color=DANGER, font=font(12))
        self.err.pack(anchor="w", padx=22)
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=22, pady=16)
        primary_btn(foot, "Start Batch", self._go, width=130).pack(side="right")
        ghost_btn(foot, app.tr("cancel", "Cancel"), self.destroy, width=96).pack(side="right", padx=8)

    def _go(self):
        lines = [l.strip() for l in self.box.get("1.0", "end").splitlines() if l.strip()]
        bad = [l for l in lines if not l.lower().startswith("http")]
        if not lines or bad:
            self.err.configure(text="Please paste valid links starting with http(s)://")
            return
        s = core.SETTINGS.get()
        fmt = s.get("smart_mode_format", "mp4")
        audio = fmt in AUDIO_EXTS
        for u in lines:
            core.JOBS.add(core.new_job({"url": u, "mode": "audio" if audio else "video", "format": fmt,
                                        "quality": s.get("audio_quality", "320") if audio else s.get("smart_mode_quality", "2160")}))
        self.app.after_enqueue(f"{len(lines)} links added")
        self.destroy()


class PrefsDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, app.tr("prefs_title", "Preferences"), 800, 620)
        self.s = core.SETTINGS.get()
        self.gp = load_prefs()
        self.vars: dict[str, ctk.Variable] = {}
        self.tv = tv = ctk.CTkTabview(self, fg_color=PANEL, segmented_button_selected_color=ACCENT,
                            segmented_button_selected_hover_color=ACCENT_H, segmented_button_unselected_color=PANEL2,
                            segmented_button_unselected_hover_color=HOVER, text_color=TEXT,
                            segmented_button_fg_color=PANEL2, corner_radius=12)
        tv.pack(fill="both", expand=True, padx=18, pady=(16, 0))
        for name in ("General", "Downloads", "Performance", "Video", "Audio", "Subtitles", "Connection", "Advanced"):
            tv.add(name)
        self._general(tv.tab("General"))
        self._downloads(tv.tab("Downloads"))
        self._perf(tv.tab("Performance"))
        self._video(tv.tab("Video"))
        self._audio(tv.tab("Audio"))
        self._subs(tv.tab("Subtitles"))
        self._conn(tv.tab("Connection"))
        self._adv(tv.tab("Advanced"))
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=22, pady=14)
        primary_btn(foot, "Save", self._save, width=100).pack(side="right")
        ghost_btn(foot, "Close", self.destroy, width=90).pack(side="right", padx=8)

    # building blocks
    def _opt(self, tab, label, key, values, current, width=240):
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", pady=7)
        ctk.CTkLabel(row, text=label, font=font(13), text_color=TEXT, anchor="w").pack(side="left")
        var = ctk.StringVar(value=current)
        ctk.CTkOptionMenu(row, variable=var, values=values, width=width, height=34, corner_radius=8, fg_color=INPUT,
                          button_color=PANEL2, button_hover_color=HOVER, text_color=TEXT, dropdown_fg_color=PANEL,
                          dropdown_text_color=TEXT, dropdown_hover_color=HOVER, font=font(13)).pack(side="right")
        self.vars[key] = var

    def _switch(self, tab, title, desc, key, value):
        row = ctk.CTkFrame(tab, fg_color=PANEL2, corner_radius=10)
        row.pack(fill="x", pady=5)
        t = ctk.CTkFrame(row, fg_color="transparent")
        t.pack(side="left", padx=14, pady=10)
        ctk.CTkLabel(t, text=title, font=font(13, "bold"), text_color=TEXT, anchor="w").pack(anchor="w")
        ctk.CTkLabel(t, text=desc, font=font(11), text_color=MUTED, anchor="w").pack(anchor="w")
        var = ctk.BooleanVar(value=bool(value))
        ctk.CTkSwitch(row, text="", variable=var, progress_color=ACCENT, width=44).pack(side="right", padx=14)
        self.vars[key] = var

    def _general(self, t):
        row = ctk.CTkFrame(t, fg_color="transparent")
        row.pack(fill="x", pady=7)
        ctk.CTkLabel(row, text="Download folder", font=font(13), text_color=TEXT).pack(side="left")
        self.dir_var = ctk.StringVar(value=self.s["download_dir"])
        ghost_btn(row, "Browse…", self._browse, width=90, height=34).pack(side="right")
        ctk.CTkEntry(row, textvariable=self.dir_var, width=270, height=34, fg_color=INPUT, border_color=BORDER,
                     text_color=TEXT, state="readonly").pack(side="right", padx=8)
        self._opt(t, "Appearance", "theme", ["Dark", "Light", "System"], self.gp.get("theme", "Dark"))
        self._opt(t, "Language (restart needed)", "lang", list(LANGS.values()), LANGS.get(self.gp.get("lang", "en"), "English"))

    def _browse(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.dir_var.get(), title="Choose download folder")
        if d:
            self.dir_var.set(d)

    def _downloads(self, t):
        self._opt(t, "Simultaneous downloads", "concurrent_downloads", ["1", "2", "3", "4"], str(self.s["concurrent_downloads"]), 120)
        self._opt(t, "Parallel connections per file", "concurrent_fragments", ["1", "4", "6", "8"], str(self.s["concurrent_fragments"]), 120)
        self.speeds = {"Unlimited": 0, "512 KB/s": 512, "1 MB/s": 1024, "2 MB/s": 2048, "5 MB/s": 5120, "10 MB/s": 10240, "25 MB/s": 25600}
        cur = next((k for k, v in self.speeds.items() if v == int(self.s.get("speed_limit", 0))), "Unlimited")
        self._opt(t, "Speed limit", "speed_limit", list(self.speeds), cur, 160)

    def _perf(self, t):
        n = core.cpu_count()
        ctk.CTkLabel(t, text=f"Detected: {n} logical CPU cores", font=font(12), text_color=MUTED, anchor="w").pack(anchor="w", pady=(0, 2))
        self.threads = {f"Auto (all {n} core{'s' if n > 1 else ''})": 0}
        for c in (1, 2, 4, 6, 8, 12, 16, 24, 32):
            if c <= n:
                self.threads[f"{c} thread{'s' if c > 1 else ''}"] = c
        cur = next((k for k, v in self.threads.items() if v == int(self.s.get("cpu_threads", 0))), list(self.threads)[0])
        self._opt(t, "CPU threads for FFmpeg", "cpu_threads", list(self.threads), cur, 200)
        self.prios = {"Low (background)": "low", "Below normal": "below_normal", "Normal": "normal",
                      "Above normal": "above_normal", "High": "high"}
        cur = next((k for k, v in self.prios.items() if v == self.s.get("cpu_priority", "normal")), "Normal")
        self._opt(t, "CPU priority", "cpu_priority", list(self.prios), cur, 200)
        gpu = core.HW["encoder"]
        self.modes = {"Auto (GPU if available)": "auto", "CPU only (x264)": "cpu", "GPU only": "gpu"}
        cur = next((k for k, v in self.modes.items() if v == self.s.get("encoder_mode", "auto")), "Auto (GPU if available)")
        self._opt(t, "Video encoder", "encoder_mode", list(self.modes), cur, 200)
        ctk.CTkLabel(t, text=("GPU detected: " + gpu) if gpu != "libx264" else "No GPU encoder detected — CPU (x264) will be used.",
                     font=font(11), text_color=ACCENT if gpu != "libx264" else MUTED, anchor="w").pack(anchor="w")
        self.presets = {"Ultra fast (largest file)": "ultrafast", "Super fast": "superfast", "Very fast (default)": "veryfast",
                        "Faster": "faster", "Fast": "fast", "Medium": "medium", "Slow (smallest file)": "slow"}
        cur = next((k for k, v in self.presets.items() if v == self.s.get("encoder_preset", "veryfast")), "Very fast (default)")
        self._opt(t, "Encoder speed preset", "encoder_preset", list(self.presets), cur, 200)
        self.crfs = {"16 - Near lossless": 16, "18 - Visually lossless": 18, "20 - High (default)": 20,
                     "23 - Balanced": 23, "26 - Small file": 26, "28 - Smallest": 28}
        cur = next((k for k, v in self.crfs.items() if v == int(self.s.get("video_crf", 20))), "20 - High (default)")
        self._opt(t, "Video quality (CRF)", "video_crf", list(self.crfs), cur, 200)
        ctk.CTkLabel(t, text="Used for conversions and format changes. Fewer threads / lower priority keep the PC\nresponsive while converting; slower presets make smaller files.",
                     font=font(11), text_color=MUTED, justify="left", anchor="w").pack(anchor="w", pady=(6, 0))

    def _video(self, t):
        fm = ["mp4", "mkv", "webm", "mp3", "m4a", "flac"]
        self._opt(t, "Default format", "smart_mode_format", fm, self.s["smart_mode_format"], 120)
        self.res = {"Max available": "best", "8K (4320p)": "4320", "4K (2160p)": "2160", "2K (1440p)": "1440",
                    "1080p Full HD": "1080", "720p HD": "720", "480p": "480"}
        cur = next((k for k, v in self.res.items() if v == self.s["smart_mode_quality"]), "4K (2160p)")
        self._opt(t, "Default resolution", "smart_mode_quality", list(self.res), cur, 170)
        self._switch(t, "Embed thumbnail", "Add cover art to MP4 / MKV / audio files", "embed_thumbnail", self.s["embed_thumbnail"])

    def _audio(self, t):
        self._opt(t, "Default audio format", "audio_format", ["mp3", "m4a", "flac", "wav"], self.s["audio_format"], 120)
        self._opt(t, "Default bitrate", "audio_quality", ["320", "256", "192", "128"], str(self.s["audio_quality"]), 120)
        self._switch(t, "Loudness normalization", "Consistent EBU R128 volume across audio exports", "loudnorm", self.s["loudnorm"])

    def _subs(self, t):
        self._switch(t, "Embed subtitles into video", "Off: save as a separate .srt file next to the video", "subtitle_embed", self.s["subtitle_embed"])

    def _conn(self, t):
        row = ctk.CTkFrame(t, fg_color="transparent")
        row.pack(fill="x", pady=7)
        ctk.CTkLabel(row, text="Proxy", font=font(13), text_color=TEXT).pack(side="left")
        self.proxy_var = ctk.StringVar(value=self.s.get("proxy", ""))
        ctk.CTkEntry(row, textvariable=self.proxy_var, width=330, height=34, fg_color=INPUT, border_color=BORDER, text_color=TEXT,
                     placeholder_text="http://127.0.0.1:8080  or  socks5://127.0.0.1:1080").pack(side="right")
        self.browsers = {"Don't use cookies": "", "Chrome": "chrome", "Microsoft Edge": "edge", "Firefox": "firefox", "Brave": "brave", "Opera": "opera"}
        cur = next((k for k, v in self.browsers.items() if v == self.s.get("cookies_browser", "")), "Don't use cookies")
        self._opt(t, "Use cookies from browser", "cookies_browser", list(self.browsers), cur, 200)
        ctk.CTkLabel(t, text="Helps with age-restricted or members-only videos.\nClose the browser first on Windows.",
                     font=font(11), text_color=MUTED, justify="left").pack(anchor="w", pady=4)

    def _adv(self, t):
        self._switch(t, "Embed title metadata", "Write title and author tags into output files", "embed_metadata", self.s["embed_metadata"])
        self._switch(t, "Save description", "Store the video description as a .description file", "write_description", self.s["write_description"])

    def _save(self):
        v = {k: x.get() for k, x in self.vars.items()}
        patch = {
            "download_dir": self.dir_var.get(),
            "concurrent_downloads": int(v["concurrent_downloads"]),
            "concurrent_fragments": int(v["concurrent_fragments"]),
            "speed_limit": self.speeds.get(v["speed_limit"], 0),
            "smart_mode_format": v["smart_mode_format"],
            "smart_mode_quality": self.res.get(v["smart_mode_quality"], "2160"),
            "embed_thumbnail": v["embed_thumbnail"],
            "cpu_threads": self.threads.get(v["cpu_threads"], 0), "cpu_priority": self.prios.get(v["cpu_priority"], "normal"),
            "encoder_mode": self.modes.get(v["encoder_mode"], "auto"), "hardware_accel": self.modes.get(v["encoder_mode"], "auto") != "cpu",
            "encoder_preset": self.presets.get(v["encoder_preset"], "veryfast"), "video_crf": self.crfs.get(v["video_crf"], 20),
            "audio_format": v["audio_format"], "audio_quality": v["audio_quality"], "loudnorm": v["loudnorm"],
            "subtitle_embed": v["subtitle_embed"],
            "proxy": self.proxy_var.get().strip(), "cookies_browser": self.browsers.get(v["cookies_browser"], ""),
            "embed_metadata": v["embed_metadata"], "write_description": v["write_description"],
        }
        core.SETTINGS.update(patch)
        core.apply_priority()
        lang = next((k for k, n in LANGS.items() if n == v["lang"]), "en")
        self.gp.update({"theme": v["theme"], "lang": lang})
        save_prefs(self.gp)
        self.app.apply_theme()
        self.app.sync_settings()
        self.app.toast("Preferences saved" + (" — restart to change language" if lang != self.app.lang else ""))
        self.destroy()


# ----------------------------------------------------------------------------- main window
class App(ctk.CTk):
    def __init__(self):
        self.gp = load_prefs()
        ctk.set_appearance_mode({"Dark": "dark", "Light": "light", "System": "system"}.get(self.gp.get("theme", "Dark"), "dark"))
        super().__init__(fg_color=BG)
        self.lang = self.gp.get("lang", "en") if self.gp.get("lang") in I18N else "en"
        self.title(APP_TITLE)
        self.geometry("1200x800")
        self.minsize(980, 640)
        self.q: queue.Queue = queue.Queue()
        self.thumbs = Thumbs(self)
        self.rows: dict[str, JobRow] = {}
        self.filter = "All"
        self.last_sig = None
        self.prev_status: dict[str, str] | None = None
        self.busy = False
        self.selected_file: str | None = None
        self._toast_job = None
        if IS_WIN:
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YTStudio4K.Downloader")
            except Exception:
                pass
            self.after(250, self._set_icon)

        self._build()
        self.sync_settings()
        self.after(100, self._pump)
        self.after(300, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind_all("<Control-v>", self._ctrl_v)

    # ---- i18n / misc
    def tr(self, key, default=""):
        return I18N.get(self.lang, {}).get(key) or I18N["en"].get(key) or default

    def _set_icon(self):
        try:
            self.iconbitmap(str(HERE / "icon.ico"))
        except Exception:
            pass

    def bg_done(self, fn):
        self.q.put(fn)

    def run_bg(self, work, done):
        def runner():
            try:
                res = work()
                self.q.put(lambda: done(res, None))
            except Exception as e:  # noqa: BLE001
                err = core.clean_error(e)
                self.q.put(lambda: done(None, err))
        threading.Thread(target=runner, daemon=True).start()

    def _pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.after(80, self._pump)

    def apply_theme(self):
        gp = load_prefs()
        ctk.set_appearance_mode({"Dark": "dark", "Light": "light", "System": "system"}.get(gp.get("theme", "Dark"), "dark"))

    def _ctrl_v(self, e):
        if isinstance(self.focus_get(), (ctk.CTkEntry, ctk.CTkTextbox)) or "entry" in str(self.focus_get()).lower() or "text" in str(self.focus_get()).lower():
            return
        self.paste_link()

    # ---- layout
    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._sidebar()
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)
        self.main = main

        # toolbar
        bar = ctk.CTkFrame(main, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 0))
        bar.grid_columnconfigure(1, weight=1)
        primary_btn(bar, "🔗".replace("🔗", "⛓") + "  " + self.tr("paste_link", "Paste Link"), self.paste_link, width=150, height=44).grid(row=0, column=0)
        self.url_var = ctk.StringVar()
        self.url = ctk.CTkEntry(bar, textvariable=self.url_var, height=44, corner_radius=11, fg_color=INPUT, border_color=BORDER,
                                text_color=TEXT, font=font(13), placeholder_text="Paste or type a video or playlist link…", placeholder_text_color=MUTED)
        self.url.grid(row=0, column=1, sticky="ew", padx=10)
        self.url.bind("<Return>", lambda e: self.analyze())
        self.analyze_btn = ghost_btn(bar, self.tr("analyze", "Analyze"), self.analyze, width=96, height=44)
        self.analyze_btn.grid(row=0, column=2)
        ghost_btn(bar, "📁".replace("📁", "▣") + "  " + self.tr("open_folder", "Open Folder"), self.open_folder, width=140, height=44).grid(row=0, column=3, padx=(10, 0))
        self.err = ctk.CTkLabel(main, text="", text_color=DANGER, font=font(12), anchor="w", justify="left", wraplength=800)
        self.err.grid(row=1, column=0, sticky="ew", padx=24, pady=(6, 0))

        # views
        self.views = {}
        self.views["downloads"] = self._downloads_view(main)
        self.views["converter"] = self._converter_view(main)
        self.show_view("downloads")

        # status bar
        sb = ctk.CTkFrame(main, fg_color=SIDE, corner_radius=0, height=32)
        sb.grid(row=3, column=0, sticky="ew")
        self.sb_items = ctk.CTkLabel(sb, text="0 items", font=font(11), text_color=MUTED)
        self.sb_items.pack(side="left", padx=(22, 14), pady=5)
        self.sb_speed = ctk.CTkLabel(sb, text="↓ 0 B/s", font=font(11, "bold"), text_color=MUTED)
        self.sb_speed.pack(side="left")
        self.sb_path = ctk.CTkLabel(sb, text="", font=font(11), text_color=MUTED)
        self.sb_path.pack(side="right", padx=22)

        self.toast_lbl = ctk.CTkLabel(self, text="", font=font(13), fg_color=PANEL, text_color=TEXT, corner_radius=12,
                                      height=42, padx=18)

    def _sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=SIDE, corner_radius=0, width=236)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(20, 18))
        try:
            ico = Image.open(HERE / "icon.ico")
            ico = ico.convert("RGBA").resize((72, 72), Image.LANCZOS)
            self.logo = ctk.CTkImage(light_image=ico, dark_image=ico, size=(38, 38))
            ctk.CTkLabel(brand, text="", image=self.logo).pack(side="left")
        except Exception:
            pass
        bt = ctk.CTkFrame(brand, fg_color="transparent")
        bt.pack(side="left", padx=10)
        name = ctk.CTkFrame(bt, fg_color="transparent")
        name.pack(anchor="w")
        ctk.CTkLabel(name, text="YT Studio", font=font(16, "bold"), text_color=TEXT).pack(side="left")
        tag(name, "4K", ACCENT, ACCENT_INK).pack(side="left", padx=6)
        ctk.CTkLabel(bt, text="Downloader & Converter", font=font(11), text_color=MUTED).pack(anchor="w")

        self.nav = {}
        for key, glyph, label, cmd in (
            ("downloads", "⬇", self.tr("nav_downloads", "Downloads"), lambda: self.show_view("downloads")),
            ("converter", "⇄", self.tr("nav_converter", "Converter"), lambda: self.show_view("converter")),
            ("batch", "☰", self.tr("batch_links", "Batch Links"), lambda: BatchDialog(self)),
        ):
            b = ctk.CTkButton(sb, text=f"  {glyph}    {label}", anchor="w", height=40, corner_radius=10, fg_color="transparent",
                              hover_color=HOVER, text_color=MUTED, font=font(14, "bold"), command=cmd)
            b.pack(fill="x", padx=12, pady=2)
            self.nav[key] = b
        self.badge = tag(self.nav["downloads"], "0", ACCENT, ACCENT_INK)

        # footer
        ctk.CTkButton(sb, text=f"  ⚙    {self.tr('preferences', 'Preferences')}", anchor="w", height=40, corner_radius=10,
                      fg_color="transparent", hover_color=HOVER, text_color=MUTED, font=font(14, "bold"),
                      command=lambda: PrefsDialog(self)).pack(side="bottom", fill="x", padx=12, pady=(0, 6))
        self.engine = ctk.CTkLabel(sb, text="● Starting engine…", font=font(11), text_color=MUTED, fg_color=PANEL2,
                                   corner_radius=8, height=30, anchor="w", padx=10)
        self.engine.pack(side="bottom", fill="x", padx=14, pady=(0, 6))

    def _downloads_view(self, parent):
        v = ctk.CTkFrame(parent, fg_color="transparent")
        v.grid_columnconfigure(0, weight=1)
        v.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(v, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=22, pady=(12, 8))
        self.seg = ctk.CTkSegmentedButton(head, values=["All", "Active", "Completed"], command=self._filter_changed, height=34,
                                          selected_color=ACCENT, selected_hover_color=ACCENT_H, unselected_color=PANEL,
                                          unselected_hover_color=HOVER, text_color=TEXT, fg_color=PANEL, font=font(13, "bold"))
        self.seg.set("All")
        self.seg.pack(side="left")
        small_btn(head, self.tr("clear_done", "Clear completed"), self.clear_done).pack(side="right")
        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *a: self._refresh_rows(force=True))
        ctk.CTkEntry(head, textvariable=self.search_var, width=190, height=32, corner_radius=8, fg_color=INPUT, border_color=BORDER,
                     text_color=TEXT, placeholder_text="Filter…", placeholder_text_color=MUTED, font=font(12)).pack(side="right", padx=8)
        self.list = ctk.CTkScrollableFrame(v, fg_color="transparent", corner_radius=0)
        self.list.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(0, 8))
        self.empty = ctk.CTkFrame(self.list, fg_color="transparent", border_width=2, border_color=BORDER, corner_radius=16)
        ctk.CTkLabel(self.empty, text="⬇", font=font(40, "bold"), text_color=ACCENT).pack(pady=(50, 6))
        ctk.CTkLabel(self.empty, text=self.tr("empty_title", "Nothing here yet"), font=font(18, "bold"), text_color=TEXT).pack()
        ctk.CTkLabel(self.empty, text=self.tr("empty_text", ""), font=font(13), text_color=MUTED, wraplength=380).pack(pady=(6, 50))
        return v

    def _converter_view(self, parent):
        v = ctk.CTkFrame(parent, fg_color="transparent")
        card = ctk.CTkFrame(v, fg_color=PANEL, corner_radius=16, border_width=1, border_color=BORDER)
        card.pack(anchor="nw", padx=22, pady=14, fill="x")
        card.configure()
        ctk.CTkLabel(card, text=self.tr("nav_converter", "Converter"), font=font(20, "bold"), text_color=TEXT).pack(anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(card, text="Convert any local video or audio file. Hardware acceleration is used when enabled in Preferences.",
                     font=font(12), text_color=MUTED, anchor="w").pack(anchor="w", padx=24)
        self.drop = ctk.CTkButton(card, text="⇪\n\n" + self.tr("drop_hint", "Click to choose a video or audio file"), height=150, corner_radius=14,
                                  fg_color=PANEL2, hover_color=ACCENT_SOFT, text_color=TEXT, border_width=2, border_color=BORDER,
                                  font=font(14, "bold"), command=self.pick_file)
        self.drop.pack(fill="x", padx=24, pady=16)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=24)
        self.conv_fmt = ctk.StringVar(value="mp3")
        self.conv_q = ctk.StringVar(value="192")
        kw = dict(height=36, corner_radius=8, fg_color=INPUT, button_color=PANEL2, button_hover_color=HOVER, text_color=TEXT,
                  dropdown_fg_color=PANEL, dropdown_text_color=TEXT, dropdown_hover_color=HOVER, font=font(13))
        for col, (lab, var, vals, cmd) in enumerate((
            (self.tr("convert_to", "Convert To"), self.conv_fmt, ["mp3", "m4a", "flac", "wav", "mp4", "mkv", "webm"], self._conv_fmt_changed),
            ("Quality", self.conv_q, ["320", "256", "192", "128"], None),
        )):
            f = ctk.CTkFrame(row, fg_color="transparent")
            f.grid(row=0, column=col, sticky="ew", padx=(0, 12))
            row.grid_columnconfigure(col, weight=1)
            ctk.CTkLabel(f, text=lab, font=font(11, "bold"), text_color=MUTED).pack(anchor="w")
            m = ctk.CTkOptionMenu(f, variable=var, values=vals, command=cmd, **kw)
            m.pack(fill="x", pady=(3, 0))
            if col == 1:
                self.conv_q_menu = m
        primary_btn(card, "⇄  " + self.tr("convert_file", "Convert File"), self.convert, width=170).pack(anchor="e", padx=24, pady=22)
        return v

    # ---- views
    def show_view(self, name):
        for k, v in self.views.items():
            if k == name:
                v.grid(row=2, column=0, sticky="nsew")
            else:
                v.grid_remove()
        for k, b in self.nav.items():
            if k in ("downloads", "converter"):
                b.configure(fg_color=ACCENT_SOFT if k == name else "transparent", text_color=ACCENT if k == name else MUTED)

    def _filter_changed(self, v):
        self.filter = v
        self._refresh_rows(force=True)

    # ---- settings sync
    def sync_settings(self):
        s = core.SETTINGS.get()
        self.refresh_path()

    def refresh_path(self):
        self.sb_path.configure(text=str(core.download_dir()))

    # ---- actions
    def toast(self, msg, error=False):
        self.toast_lbl.configure(text=("✕  " if error else "✓  ") + msg, text_color=DANGER if error else TEXT)
        self.toast_lbl.place(relx=1.0, rely=1.0, x=-24, y=-50, anchor="se")
        self.toast_lbl.lift()
        if self._toast_job:
            self.after_cancel(self._toast_job)
        self._toast_job = self.after(3600, self.toast_lbl.place_forget)

    def open_folder(self):
        core.open_in_os(str(core.download_dir()))

    def paste_link(self):
        try:
            clip_text = self.clipboard_get().strip()
        except Exception:
            clip_text = ""
        if clip_text.lower().startswith("http"):
            self.url_var.set(clip_text)
            self.analyze()
        else:
            self.url.focus_set()

    def analyze(self):
        url = self.url_var.get().strip()
        if not url or self.busy:
            return
        if not url.lower().startswith("http"):
            self.err.configure(text="Please enter a valid link starting with http(s)://")
            return
        self.err.configure(text="")
        self.busy = True
        self.analyze_btn.configure(text="…", state="disabled")
        self.run_bg(lambda: core.inspect_url(url), self._analyzed)

    def _analyzed(self, data, err):
        self.busy = False
        self.analyze_btn.configure(text=self.tr("analyze", "Analyze"), state="normal")
        if err:
            self.err.configure(text=err)
            return
        if data.get("is_playlist"):
            PlaylistDialog(self, data)
            return
        DownloadDialog(self, data)

    def after_enqueue(self, msg="Added to Downloads"):
        self.url_var.set("")
        self.show_view("downloads")
        self.toast(msg)
        self._refresh_rows(force=True)

    def remove_job(self, jid):
        core.JOBS.remove(jid)
        self._refresh_rows(force=True)

    def clear_done(self):
        for d in core.JOBS.list():
            if d["status"] == "completed":
                core.JOBS.remove(d["job_id"])
        self._refresh_rows(force=True)

    # ---- converter
    def pick_file(self):
        p = filedialog.askopenfilename(parent=self, title="Choose a media file", filetypes=[
            ("Media files", "*.mp4 *.mkv *.mov *.webm *.avi *.flv *.mp3 *.wav *.m4a *.flac *.ogg *.aac"), ("All files", "*.*")])
        if p:
            self.selected_file = p
            self.drop.configure(text=f"✓\n\n{clip(os.path.basename(p), 60)}\n{hbytes(os.path.getsize(p))}", border_color=ACCENT)

    def _conv_fmt_changed(self, v):
        if v in ("flac", "wav"):
            self.conv_q_menu.configure(values=["lossless"])
            self.conv_q.set("lossless")
        elif v in ("mp4", "mkv", "webm"):
            self.conv_q_menu.configure(values=["best"])
            self.conv_q.set("best")
        else:
            self.conv_q_menu.configure(values=["320", "256", "192", "128"])
            self.conv_q.set("192")

    def convert(self):
        if not self.selected_file:
            self.toast("Please choose a media file first.", True)
            return
        job = core.Job("convert", title=os.path.basename(self.selected_file), mode="convert", format=self.conv_fmt.get(),
                       quality=self.conv_q.get(), src_path=self.selected_file)
        job.message = "Waiting in queue"
        core.JOBS.add(job)
        self.selected_file = None
        self.drop.configure(text="⇪\n\n" + self.tr("drop_hint", "Click to choose a video or audio file"), border_color=BORDER)
        self.after_enqueue("Conversion started")

    # ---- live updates
    def _tick(self):
        try:
            self._refresh_rows()
            self._engine_status()
        except Exception:
            pass
        self.after(500, self._tick)

    def _engine_status(self):
        if core.HW["ready"]:
            hw = core.HW["encoder"]
            ff = core.ffmpeg_exe()
            if not ff:
                self.engine.configure(text="● FFmpeg missing", text_color=DANGER)
            else:
                self.engine.configure(text=f"● {'GPU ' + hw if hw != 'libx264' else 'CPU + FFmpeg'} · yt-dlp {core.yt_dlp.version.__version__[:10]}",
                                      text_color=ACCENT)

    def _refresh_rows(self, force=False):
        jobs = core.JOBS.list() if core.JOBS else []
        q = self.search_var.get().strip().lower()
        flt = self.filter

        def visible(d):
            if flt == "Active" and d["status"] not in ACTIVE + ("paused",):
                return False
            if flt == "Completed" and d["status"] != "completed":
                return False
            return not q or q in f"{d.get('title', '')} {d.get('format', '')}".lower()

        # toasts for completed / failed
        cur = {d["job_id"]: d["status"] for d in jobs}
        if self.prev_status is not None:
            for d in jobs:
                p = self.prev_status.get(d["job_id"])
                if p and p != "completed" and d["status"] == "completed":
                    self.toast(f"Finished: {clip(d.get('title', ''), 48)}")
                elif p and p != "error" and d["status"] == "error":
                    self.toast(f"Failed: {clip(d.get('title', ''), 36)} — {clip(d.get('message', ''), 40)}", True)
        self.prev_status = cur

        vis = [d for d in jobs if visible(d)]
        ids = [d["job_id"] for d in vis]
        for jid in list(self.rows):
            if jid not in cur:
                self.rows.pop(jid).destroy()
        for d in vis:
            if d["job_id"] not in self.rows:
                self.rows[d["job_id"]] = JobRow(self.list, self, d["job_id"])
        sig = tuple(ids)
        if force or sig != self.last_sig:
            self.last_sig = sig
            for r in self.rows.values():
                r.pack_forget()
            self.empty.pack_forget()
            for d in vis:
                self.rows[d["job_id"]].pack(fill="x", pady=4, padx=(0, 6))
            if not vis:
                self.empty.pack(fill="x", pady=30, padx=40)
        for d in vis:
            self.rows[d["job_id"]].update_from(d)

        active = [d for d in jobs if d["status"] in ACTIVE or d["status"] == "paused"]
        n_act = len(active)
        if n_act:
            self.badge.configure(text=str(n_act))
            self.badge.place(relx=1.0, x=-12, rely=0.5, anchor="e")
        else:
            self.badge.place_forget()
        self.seg.configure(values=["All", "Active", "Completed"])
        self.sb_items.configure(text=f"{len(jobs)} {'item' if len(jobs) == 1 else 'items'}")
        bps = sum((d["speed_history"][-1] if d.get("speed_history") else 0) for d in jobs if d["status"] == "downloading")
        self.sb_speed.configure(text=f"↓ {hbytes(bps) or '0 B'}/s", text_color=ACCENT if bps else MUTED)

    def _close(self):
        try:
            core.JOBS.save()
        finally:
            os._exit(0)


def main():
    core.init()
    ctk.set_default_color_theme("green")
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
