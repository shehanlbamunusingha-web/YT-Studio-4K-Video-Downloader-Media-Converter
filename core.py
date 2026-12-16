"""YT Studio 4K - download/convert engine (yt-dlp + ffmpeg). No web server; used by gui.py."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

# Bundled runtime: tell Tk where its scripts live (no effect on a normal Python install)
_TCL = Path(sys.prefix) / "Library" / "lib"
if (_TCL / "tcl8.6").is_dir():
    os.environ.setdefault("TCL_LIBRARY", str(_TCL / "tcl8.6"))
    os.environ.setdefault("TK_LIBRARY", str(_TCL / "tk8.6"))

import yt_dlp
from yt_dlp.utils import DownloadCancelled

APP_NAME = "YouTube Downloader"   # data folder name (kept so old settings carry over)
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / APP_NAME
IS_WIN = sys.platform.startswith("win")
NO_WINDOW = 0x08000000 if IS_WIN else 0
ANSI = re.compile(r"\x1b\[[0-9;]*m")

DEFAULT_SETTINGS = {
    "smart_mode": False,
    "concurrent_downloads": 2,
    "concurrent_fragments": 4,
    "hardware_accel": False,
    "embed_metadata": True,
    "loudnorm": False,
    "smart_mode_format": "mp4",
    "smart_mode_quality": "2160",
    "download_dir": str(Path.home() / "Downloads" / APP_NAME),
    "speed_limit": 0,            # KB/s, 0 = unlimited
    "proxy": "",
    "cookies_browser": "",       # chrome / edge / firefox / brave ... or empty
    "embed_thumbnail": False,
    "write_description": False,
    "subtitle_embed": True,      # default: embed subtitles into the video
    "audio_quality": "320",
    "audio_format": "mp3",
    # --- performance
    "cpu_threads": 0,            # FFmpeg threads, 0 = automatic (all cores)
    "cpu_priority": "normal",    # low / below_normal / normal / above_normal / high
    "encoder_mode": "auto",      # auto (GPU if available) / cpu / gpu
    "encoder_preset": "veryfast",
    "video_crf": 20,             # x264 quality: lower = better quality, bigger file
}

PRIORITY_CHOICES = ("low", "below_normal", "normal", "above_normal", "high")
ENCODER_MODES = ("auto", "cpu", "gpu")
PRESET_CHOICES = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow")
WIN_PRIORITY = {"low": 0x00000040, "below_normal": 0x00004000, "normal": 0x00000020,
                "above_normal": 0x00008000, "high": 0x00000080}
NV_PRESET = {"ultrafast": "p1", "superfast": "p2", "veryfast": "p3", "faster": "p3",
             "fast": "p4", "medium": "p5", "slow": "p6"}

LANG_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian",
    "pt": "Portuguese", "ru": "Russian", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "hi": "Hindi", "ta": "Tamil", "si": "Sinhala", "ar": "Arabic", "tr": "Turkish",
    "id": "Indonesian", "th": "Thai", "vi": "Vietnamese", "bn": "Bengali", "ur": "Urdu",
}


# --------------------------------------------------------------------------- helpers
def clean_error(exc) -> str:
    msg = ANSI.sub("", str(exc)).strip()
    msg = re.sub(r"^ERROR:\s*", "", msg)
    msg = re.sub(r"^\[[^\]]+\]\s*[\w-]+:\s*", "", msg)
    return (msg.splitlines() or ["Something went wrong."])[0][:220]


def fmt_bytes(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def fmt_eta(sec) -> str:
    if sec is None:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def tool_path(name: str) -> str | None:
    """Find a bundled helper (ffmpeg / qjs) next to the app or on PATH."""
    for base in (APP_DIR.parent / "tools", APP_DIR / "tools", Path(sys.executable).parent):
        for cand in (name + ".exe", name):
            p = base / cand
            if p.exists():
                return str(p)
    return shutil.which(name)


def ffmpeg_exe() -> str | None:
    p = tool_path("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:150] or "file"


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    return path


def open_in_os(path: str, select: bool = False):
    try:
        if IS_WIN:
            if select and os.path.isfile(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                os.startfile(path if os.path.exists(path) else os.path.dirname(path))  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path if os.path.isdir(path) else os.path.dirname(path)])
    except Exception:
        pass


# --------------------------------------------------------------------------- settings
class Settings:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = dict(DEFAULT_SETTINGS)
        try:
            self.data.update(json.loads((DATA_DIR / "settings.json").read_text("utf-8")))
        except Exception:
            pass
        self.data["smart_mode"] = False

    def get(self):
        with self.lock:
            return dict(self.data)

    def update(self, patch: dict):
        ints = {"concurrent_downloads": (1, 4), "concurrent_fragments": (1, 8),
                "speed_limit": (0, 10_000_000), "cpu_threads": (0, 128), "video_crf": (14, 32)}
        bools = ("smart_mode", "hardware_accel", "embed_metadata", "loudnorm", "embed_thumbnail",
                 "write_description", "subtitle_embed")
        strs = ("smart_mode_format", "smart_mode_quality", "download_dir", "audio_quality", "audio_format")
        free_strs = ("proxy", "cookies_browser")
        choices = {"cpu_priority": PRIORITY_CHOICES, "encoder_mode": ENCODER_MODES, "encoder_preset": PRESET_CHOICES}
        with self.lock:
            for k, (lo, hi) in ints.items():
                if k in patch:
                    try:
                        self.data[k] = max(lo, min(hi, int(patch[k])))
                    except Exception:
                        pass
            for k in bools:
                if k in patch:
                    self.data[k] = bool(patch[k])
            for k in strs:
                if k in patch and isinstance(patch[k], str) and patch[k].strip():
                    self.data[k] = patch[k].strip()
            for k in free_strs:
                if k in patch and isinstance(patch[k], str):
                    self.data[k] = patch[k].strip()
            for k, allowed in choices.items():
                if k in patch and patch[k] in allowed:
                    self.data[k] = patch[k]
            self.data["smart_mode"] = False   # auto-download disabled: always ask Video/Audio + quality
            try:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                (DATA_DIR / "settings.json").write_text(json.dumps(self.data, indent=2), "utf-8")
            except Exception:
                pass
            return dict(self.data)


SETTINGS = Settings()


def download_dir() -> Path:
    d = Path(SETTINGS.get()["download_dir"])
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        d = Path.home() / "Downloads"
        d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- CPU / performance
def cpu_count() -> int:
    return os.cpu_count() or 1


def ff_thread_args() -> list[str]:
    n = int(SETTINGS.get().get("cpu_threads") or 0)
    return ["-threads", str(n)] if n > 0 else []


def proc_flags() -> int:
    """Creation flags for child processes (hidden window + chosen CPU priority)."""
    if not IS_WIN:
        return 0
    return NO_WINDOW | WIN_PRIORITY.get(SETTINGS.get().get("cpu_priority", "normal"), 0x20)


def apply_priority():
    """Set the priority of this app; FFmpeg started by yt-dlp inherits it."""
    pr = SETTINGS.get().get("cpu_priority", "normal")
    try:
        if IS_WIN:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), WIN_PRIORITY.get(pr, 0x20))
        else:
            os.nice(0)  # no-op placeholder; niceness can only be raised by the OS user
    except Exception:
        pass


# --------------------------------------------------------------------------- hardware encoder
HW = {"encoder": "libx264", "ready": False}


def detect_hw_encoder():
    ff = ffmpeg_exe()
    if not ff:
        HW["ready"] = True
        return
    for enc in ("h264_nvenc", "h264_qsv", "h264_amf"):
        try:
            r = subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "color=black:s=256x256:d=0.1", "-frames:v", "1", "-c:v", enc, "-f", "null", "-"],
                capture_output=True, timeout=20, creationflags=NO_WINDOW)
            if r.returncode == 0:
                HW["encoder"] = enc
                break
        except Exception:
            continue
    HW["ready"] = True


# --------------------------------------------------------------------------- jobs
class Job:
    def __init__(self, kind="youtube", **kw):
        self.job_id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.url = kw.get("url", "")
        self.title = kw.get("title") or ""
        self.thumbnail = kw.get("thumbnail") or ""
        self.mode = kw.get("mode", "video")
        self.format = kw.get("format", "mp4")
        self.quality = str(kw.get("quality", "best"))
        self.subtitle_lang = kw.get("subtitle_lang", "none")
        self.audio_lang = kw.get("audio_lang", "auto")
        self.subtitle_embed = bool(kw.get("subtitle_embed", True))
        self.src_path = kw.get("src_path", "")
        self.status = "queued"
        self.message = "Waiting in queue"
        self.progress = 0.0
        self.speed = ""
        self.eta = ""
        self.total_bytes = 0
        self.downloaded_bytes = 0
        self.file_size = 0
        self.speed_history: list[float] = []
        self.filepath = kw.get("filepath", "")
        self.created = time.time()
        self.stop = threading.Event()
        self.stop_reason = ""
        self.streams: dict[str, tuple[int, int]] = {}
        self.thread: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None

    def to_dict(self):
        return {
            "job_id": self.job_id, "kind": self.kind, "url": self.url, "title": self.title,
            "thumbnail": self.thumbnail, "mode": self.mode, "format": self.format,
            "quality": self.quality, "status": self.status, "message": self.message,
            "progress": round(self.progress, 1), "speed": self.speed, "eta": self.eta,
            "total_bytes": self.total_bytes, "downloaded_bytes": self.downloaded_bytes,
            "file_size": self.file_size, "speed_history": self.speed_history[-30:],
            "subtitle_lang": self.subtitle_lang, "audio_lang": self.audio_lang,
            "subtitle_embed": self.subtitle_embed, "filepath": self.filepath, "created": self.created,
        }


class JobManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self.dirty = False
        self.load()
        threading.Thread(target=self.loop, daemon=True).start()

    # --- persistence
    def load(self):
        try:
            rows = json.loads((DATA_DIR / "jobs.json").read_text("utf-8"))
        except Exception:
            return
        for r in rows:
            try:
                j = Job(kind=r.get("kind", "youtube"), url=r.get("url", ""), title=r.get("title"),
                        thumbnail=r.get("thumbnail"), mode=r.get("mode", "video"),
                        format=r.get("format", "mp4"), quality=r.get("quality", "best"),
                        subtitle_lang=r.get("subtitle_lang", "none"),
                        audio_lang=r.get("audio_lang", "auto"), filepath=r.get("filepath", ""),
                        subtitle_embed=r.get("subtitle_embed", True))
                j.job_id = r.get("job_id", j.job_id)
                j.created = r.get("created", j.created)
                j.status = r.get("status", "completed")
                j.progress = float(r.get("progress", 0))
                j.file_size = int(r.get("file_size", 0))
                if j.status in ("queued", "downloading", "converting"):
                    j.status, j.message = "paused", "Paused (app was closed)"
                else:
                    j.message = r.get("message", j.status.title())
                self.jobs[j.job_id] = j
                self.order.append(j.job_id)
            except Exception:
                continue

    def save(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with self.lock:
                rows = [self.jobs[i].to_dict() for i in self.order][-200:]
            (DATA_DIR / "jobs.json").write_text(json.dumps(rows), "utf-8")
        except Exception:
            pass

    # --- api
    def add(self, job: Job):
        with self.lock:
            self.jobs[job.job_id] = job
            self.order.append(job.job_id)
        self.dirty = True
        return job

    def get(self, jid):
        return self.jobs.get(jid)

    def list(self):
        with self.lock:
            return [self.jobs[i].to_dict() for i in reversed(self.order)]

    def remove(self, jid):
        job = self.jobs.get(jid)
        if not job:
            return
        job.stop_reason = "cancel"
        job.stop.set()
        with self.lock:
            self.jobs.pop(jid, None)
            if jid in self.order:
                self.order.remove(jid)
        self.dirty = True

    def action(self, jid, act):
        job = self.jobs.get(jid)
        if not job:
            return False
        if act == "pause" and job.status in ("queued", "downloading"):
            if job.status == "queued":
                job.status, job.message = "paused", "Paused"
            else:
                job.stop_reason = "pause"
                job.stop.set()
        elif act == "cancel" and job.status in ("queued", "downloading", "converting", "paused"):
            if job.status in ("queued", "paused"):
                job.status, job.message = "cancelled", "Cancelled"
            else:
                job.stop_reason = "cancel"
                job.stop.set()
                if job.proc:
                    try:
                        job.proc.kill()
                    except Exception:
                        pass
        elif act == "resume" and job.status in ("paused", "error", "cancelled") and job.kind == "youtube":
            job.stop = threading.Event()
            job.stop_reason = ""
            job.status, job.message, job.speed, job.eta = "queued", "Waiting in queue", "", ""
        elif act == "reveal" and job.filepath:
            open_in_os(job.filepath, select=True)
        elif act == "open" and job.filepath and os.path.exists(job.filepath):
            open_in_os(job.filepath)
        self.dirty = True
        return True

    # --- scheduler
    def loop(self):
        last_save = 0.0
        while True:
            time.sleep(0.4)
            try:
                limit = SETTINGS.get()["concurrent_downloads"]
                with self.lock:
                    running = sum(1 for j in self.jobs.values()
                                  if j.thread and j.thread.is_alive())
                    for jid in list(self.order):
                        if running >= limit:
                            break
                        j = self.jobs.get(jid)
                        if j and j.status == "queued" and not (j.thread and j.thread.is_alive()):
                            j.status, j.message = "downloading", "Starting"
                            target = run_youtube if j.kind == "youtube" else run_convert
                            j.thread = threading.Thread(target=target, args=(j,), daemon=True)
                            j.thread.start()
                            running += 1
                if self.dirty and time.time() - last_save > 2:
                    self.dirty = False
                    last_save = time.time()
                    self.save()
            except Exception:
                pass


# --------------------------------------------------------------------------- download engine
def ydl_base_opts(fragments: int | None = None) -> dict:
    o = {
        "quiet": True, "no_warnings": True, "noprogress": True,
        "windowsfilenames": True, "socket_timeout": 30,
        "retries": 10, "fragment_retries": 10,
        "concurrent_fragment_downloads": fragments or SETTINGS.get()["concurrent_fragments"],
        "http_chunk_size": 10 * 1024 * 1024,
    }
    st = SETTINGS.get()
    if st.get("speed_limit"):
        o["ratelimit"] = int(st["speed_limit"]) * 1024
    if st.get("proxy"):
        o["proxy"] = st["proxy"]
    if st.get("cookies_browser"):
        o["cookiesfrombrowser"] = (st["cookies_browser"],)
    ff = ffmpeg_exe()
    if ff:
        o["ffmpeg_location"] = ff
    thr = ff_thread_args()
    if thr:
        o["postprocessor_args"] = {"ffmpeg": thr}
    deno = tool_path("deno")
    qjs = tool_path("qjs")
    if deno:
        o["js_runtimes"] = {"deno": {"path": deno}}
    elif qjs:
        o["js_runtimes"] = {"quickjs": {"path": qjs}}
    return o


def build_format(job: Job):
    """Return (extra yt-dlp options) for the job."""
    s = SETTINGS.get()
    o: dict = {}
    pps: list[dict] = []
    lang = job.audio_lang if job.audio_lang not in ("auto", "", None) else None
    if job.mode == "subtitles":
        code = job.subtitle_lang if job.subtitle_lang not in ("none", "", None) else "en"
        o.update({"skip_download": True, "writesubtitles": True, "writeautomaticsub": True,
                  "subtitleslangs": [code], "outtmpl": str(download_dir() / "%(title).150s.%(ext)s")})
        pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"})
        o["postprocessors"] = pps
        return o
    if job.mode == "audio":
        o["format"] = f"ba[language^={lang}]/ba/b" if lang else "ba/b"
        codec = job.format if job.format in ("mp3", "m4a", "flac", "wav") else "mp3"
        pp = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
        if codec in ("mp3", "m4a"):
            pp["preferredquality"] = job.quality if job.quality.isdigit() else "320"
        pps.append(pp)
        if s["loudnorm"]:
            o.setdefault("postprocessor_args", {})["extractaudio"] = ff_thread_args() + ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
        o["outtmpl"] = str(download_dir() / "%(title).150s.%(ext)s")
    else:
        q = job.quality
        h = int(q) if q.isdigit() else None
        hf = f"[height<={h}]" if h else ""
        audio = f"ba[language^={lang}]" if lang else "ba"
        o["format"] = f"bv*{hf}+{audio}/bv*{hf}+ba/b{hf}/b"
        fmt = job.format if job.format in ("mp4", "mkv", "webm") else "mp4"
        o["merge_output_format"] = fmt
        if fmt == "mp4":
            o["format_sort"] = ["res", "ext:mp4:m4a"]
        elif fmt == "webm":
            o["format_sort"] = ["res", "vcodec:vp9", "acodec:opus"]
        o["outtmpl"] = str(download_dir() / "%(title).140s [%(height)sp].%(ext)s")
        if job.subtitle_lang not in ("none", "", None):
            o["writesubtitles"] = True
            o["writeautomaticsub"] = True
            o["subtitleslangs"] = [job.subtitle_lang]
            pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"})
            if job.subtitle_embed:
                pps.append({"key": "FFmpegEmbedSubtitle"})
    if s["embed_metadata"]:
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    out_fmt = job.format
    if s["embed_thumbnail"] and out_fmt in ("mp4", "mkv", "mp3", "m4a", "flac"):
        o["writethumbnail"] = True
        pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
        pps.append({"key": "EmbedThumbnail"})
    if s["write_description"]:
        o["writedescription"] = True
    o["postprocessors"] = pps
    return o


def run_youtube(job: Job):
    def hook(d):
        if job.stop.is_set():
            raise DownloadCancelled()
        status = d.get("status")
        key = d.get("filename") or "x"
        if status == "downloading":
            done = d.get("downloaded_bytes") or 0
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            job.streams[key] = (done, tot)
            info = d.get("info_dict") or {}
            reqs = info.get("requested_formats") or [info]
            expected = sum((f.get("filesize") or f.get("filesize_approx") or 0) for f in reqs)
            all_done = sum(v[0] for v in job.streams.values())
            all_known = sum(v[1] for v in job.streams.values())
            total = max(expected, all_known)
            job.downloaded_bytes, job.total_bytes = all_done, total
            if total:
                job.progress = min(all_done / total * 100.0, 99.0)
            speed = d.get("speed")
            job.speed = f"{fmt_bytes(speed)}/s" if speed else ""
            job.eta = fmt_eta(d.get("eta"))
            job.speed_history.append(float(speed or 0))
            del job.speed_history[:-40]
            job.status, job.message = "downloading", "Downloading"
        elif status == "finished":
            tot = d.get("total_bytes") or d.get("downloaded_bytes") or 0
            job.streams[key] = (tot, tot)

    def pp_hook(d):
        if d.get("status") == "started":
            name = d.get("postprocessor", "")
            job.status = "converting"
            job.speed, job.eta = "", ""
            job.message = {"Merger": "Merging video and audio",
                           "ExtractAudio": "Converting audio",
                           "EmbedSubtitle": "Embedding subtitles",
                           "Metadata": "Writing metadata"}.get(name, "Processing")

    def post_hook(path):
        job.filepath = path

    try:
        job.streams.clear()
        opts = ydl_base_opts()
        opts.update(build_format(job))
        opts.update({"noplaylist": True, "progress_hooks": [hook],
                     "postprocessor_hooks": [pp_hook], "post_hooks": [post_hook]})
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(job.url, download=True)
            if not job.title:
                job.title = (info or {}).get("title", "")
            if not job.thumbnail:
                job.thumbnail = (info or {}).get("thumbnail", "")
            if not job.filepath:
                reqs = (info or {}).get("requested_downloads") or []
                if reqs and reqs[0].get("filepath"):
                    job.filepath = reqs[0]["filepath"]
        if job.mode == "subtitles" and not job.filepath:
            job.filepath = str(download_dir())
        if job.filepath and os.path.isfile(job.filepath):
            job.file_size = os.path.getsize(job.filepath)
        job.status, job.progress, job.message = "completed", 100.0, "Finished"
        job.speed = job.eta = ""
    except DownloadCancelled:
        job.status = "paused" if job.stop_reason == "pause" else "cancelled"
        job.message = "Paused. Press Resume to continue." if job.stop_reason == "pause" else "Cancelled"
        job.speed = job.eta = ""
    except Exception as e:  # noqa
        if job.stop.is_set():
            job.status = "paused" if job.stop_reason == "pause" else "cancelled"
            job.message = "Paused" if job.stop_reason == "pause" else "Cancelled"
        else:
            job.status, job.message = "error", clean_error(e)
        job.speed = job.eta = ""
    JOBS.dirty = True


# --------------------------------------------------------------------------- converter
def run_convert(job: Job):
    ff = ffmpeg_exe()
    if not ff:
        job.status, job.message = "error", "FFmpeg was not found."
        return
    src = job.src_path
    fmt = job.format
    q = job.quality
    s = SETTINGS.get()
    out = unique_path(download_dir() / f"{safe_filename(Path(job.title or 'converted').stem)}.{fmt}")
    mode = s.get("encoder_mode", "auto")
    use_hw = mode != "cpu" and HW["encoder"] != "libx264"
    vcodec = HW["encoder"] if use_hw else "libx264"
    preset = s.get("encoder_preset", "veryfast")
    crf = str(s.get("video_crf", 20))
    args = [ff, "-hide_banner", "-y", "-i", src] + ff_thread_args()
    if fmt == "mp3":
        args += ["-vn", "-c:a", "libmp3lame", "-b:a", f"{q if q.isdigit() else 192}k"]
    elif fmt == "m4a":
        args += ["-vn", "-c:a", "aac", "-b:a", f"{q if q.isdigit() else 192}k"]
    elif fmt == "flac":
        args += ["-vn", "-c:a", "flac", "-compression_level", "8"]
    elif fmt == "wav":
        args += ["-vn", "-c:a", "pcm_s16le"]
    elif fmt in ("mp4", "mkv"):
        args += ["-c:v", vcodec]
        if vcodec == "h264_nvenc":
            args += ["-preset", NV_PRESET.get(preset, "p4"), "-cq", str(int(crf) + 1)]
        elif not use_hw:
            args += ["-preset", preset, "-crf", crf]
        args += ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
        if fmt == "mp4":
            args += ["-movflags", "+faststart"]
    elif fmt == "webm":
        args += ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1", "-c:a", "libopus"]
    else:
        job.status, job.message = "error", "Unsupported output format."
        return
    if s["loudnorm"] and fmt in ("mp3", "m4a", "flac", "wav"):
        args += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
    if s["embed_metadata"]:
        args += ["-map_metadata", "0"]
    args += ["-progress", "pipe:1", "-nostats", str(out)]
    try:
        # duration for progress
        dur = 0.0
        probe = subprocess.run([ff, "-hide_banner", "-i", src], capture_output=True, text=True,
                               errors="replace", creationflags=proc_flags())
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr or "")
        if m:
            dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        job.status, job.message = "converting", "Converting"
        job.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    errors="replace", creationflags=proc_flags())
        err_lines: list[str] = []
        threading.Thread(target=lambda: err_lines.extend(job.proc.stderr.readlines()[-30:]),
                         daemon=True).start()
        start = time.time()
        for line in job.proc.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    t = int(line.split("=")[1]) / 1_000_000
                except ValueError:
                    continue
                if dur:
                    job.progress = min(99.0, t / dur * 100)
                    el = time.time() - start
                    if t > 0:
                        job.eta = fmt_eta(max(0, (dur - t) * el / t))
            elif line.startswith("speed=") and line.strip() != "speed=N/A":
                job.speed = line.strip().split("=")[1]
        rc = job.proc.wait()
        if job.stop.is_set():
            job.status, job.message = "cancelled", "Cancelled"
            out.unlink(missing_ok=True)
        elif rc == 0 and out.exists():
            job.filepath = str(out)
            job.file_size = out.stat().st_size
            job.status, job.progress, job.message = "completed", 100.0, "Finished"
        else:
            tail = [l.strip() for l in err_lines if l.strip()]
            job.status, job.message = "error", (tail[-1] if tail else "Conversion failed")[:200]
            out.unlink(missing_ok=True)
    except Exception as e:  # noqa
        job.status, job.message = "error", clean_error(e)
    finally:
        job.speed = job.eta = ""
        try:
            Path(src).unlink(missing_ok=True)
            Path(src).parent.rmdir()
        except Exception:
            pass
        JOBS.dirty = True


# --------------------------------------------------------------------------- inspect
def vc_label(v) -> str:
    v = (v or "").lower()
    if v.startswith("av01"):
        return "AV1"
    if v.startswith(("vp09", "vp9")):
        return "VP9"
    if v.startswith(("avc", "h264")):
        return "H.264"
    if v.startswith(("hev", "hvc", "h265")):
        return "HEVC"
    return (v.split(".")[0] or "hq").upper()


def fsize(f, dur):
    s = f.get("filesize") or f.get("filesize_approx") or 0
    if not s and f.get("tbr") and dur:
        s = int(f["tbr"] * 1000 / 8 * dur)
    return int(s or 0)


def quality_profiles(info):
    dur = info.get("duration") or 0
    fmts = info.get("formats") or []
    vids = [f for f in fmts if f.get("vcodec") not in (None, "none") and f.get("height")]
    if not vids:
        return []
    auds = [f for f in fmts if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]
    aud_size = max((fsize(a, dur) for a in auds), default=0)

    def pick(cands):
        return max(cands, key=lambda f: (f.get("height") or 0, f.get("fps") or 0, f.get("tbr") or 0))

    def make(quality, label, f):
        return {"quality": quality, "label": label, "fps": int(f.get("fps") or 0),
                "vcodec": vc_label(f.get("vcodec")),
                "estimated_size": fsize(f, dur) + aud_size if fsize(f, dur) else 0}

    top = pick(vids)
    out = [make("best", "Max Quality", top)]
    names = [(4320, "8K UHD"), (2160, "4K UHD"), (1440, "2K QHD"), (1080, "1080p FHD"),
             (720, "720p HD"), (480, "480p SD"), (360, "360p"), (240, "240p")]
    for t, label in names:
        c = [f for f in vids if t * 0.85 <= f["height"] <= t]
        if c:
            out.append(make(str(t), label, pick(c)))
    return out


def subtitle_list(info):
    res, seen = [], set()
    for code, items in (info.get("subtitles") or {}).items():
        if code == "live_chat" or code in seen:
            continue
        seen.add(code)
        name = (items[0].get("name") if items else None) or LANG_NAMES.get(code.split("-")[0], code)
        res.append({"code": code, "name": name})
    if not res:
        for code in (info.get("automatic_captions") or {}):
            if code.endswith("-orig"):
                base = code[:-5]
                res.append({"code": base, "name": f"{LANG_NAMES.get(base.split('-')[0], base)} (auto)"})
    return res[:40]


def audio_track_list(info):
    langs = []
    for f in info.get("formats") or []:
        l = f.get("language")
        if l and f.get("vcodec") in (None, "none") and l not in langs:
            langs.append(l)
    if len(langs) < 2:
        return []
    return [{"code": l, "name": LANG_NAMES.get(l.split("-")[0], l)} for l in langs]


def thumb_of(e):
    if e.get("thumbnail"):
        return e["thumbnail"]
    th = e.get("thumbnails") or []
    if th:
        return th[-1].get("url", "")
    if e.get("id") and "youtube" in (e.get("ie_key") or e.get("extractor") or "").lower():
        return f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg"
    return ""


def inspect_url(url: str) -> dict:
    single_hint = bool(re.search(r"[?&]v=", url)) or "youtu.be/" in url
    opts = ydl_base_opts()
    opts.update({"skip_download": True, "extract_flat": "in_playlist",
                 "noplaylist": single_hint, "playlist_items": "1-300"})
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise ValueError("Could not read that link.")
    if info.get("_type") == "playlist":
        entries = []
        for i, e in enumerate([x for x in (info.get("entries") or []) if x], 1):
            link = e.get("url") or e.get("webpage_url") or ""
            if link and not link.startswith("http") and e.get("id"):
                link = f"https://www.youtube.com/watch?v={e['id']}"
            entries.append({"index": i, "url": link, "title": e.get("title") or f"Video {i}",
                            "thumbnail": thumb_of(e), "duration": e.get("duration"),
                            "uploader": e.get("uploader") or e.get("channel") or ""})
        return {"is_playlist": True, "title": info.get("title") or "Playlist",
                "uploader": info.get("uploader") or info.get("channel") or "",
                "entry_count": len(entries), "entries": entries, "url": url}
    return {"is_playlist": False, "url": info.get("webpage_url") or url, "id": info.get("id"),
            "title": info.get("title") or "Untitled", "uploader": info.get("uploader") or info.get("channel") or "",
            "thumbnail": thumb_of(info), "duration": info.get("duration"),
            "view_count": info.get("view_count"), "upload_date": info.get("upload_date") or "",
            "like_count": info.get("like_count"), "webpage_url": info.get("webpage_url") or url,
            "quality_profiles": quality_profiles(info),
            "subtitles": subtitle_list(info), "audio_tracks": audio_track_list(info)}


# --------------------------------------------------------------------------- start-up
JOBS: JobManager = None  # type: ignore


def init():
    """Create the job manager and detect GPU encoders (call once at start-up)."""
    global JOBS
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    apply_priority()
    if JOBS is None:
        JOBS = JobManager()
        threading.Thread(target=detect_hw_encoder, daemon=True).start()
    return JOBS


def new_job(p: dict) -> Job:
    mode = p.get("mode") if p.get("mode") in ("audio", "subtitles") else "video"
    fmt = str(p.get("format") or ("mp3" if mode == "audio" else "srt" if mode == "subtitles" else "mp4")).lower()
    return Job("youtube", url=p["url"], title=p.get("title", ""), thumbnail=p.get("thumbnail", ""),
               mode=mode, format=fmt, quality=str(p.get("quality") or "best"),
               subtitle_lang=p.get("subtitle_lang") or "none", audio_lang=p.get("audio_lang") or "auto",
               subtitle_embed=p.get("subtitle_embed", SETTINGS.get()["subtitle_embed"]))
