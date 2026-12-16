<div align="center">

<img src="icon.ico" width="96" alt="YT Studio 4K logo">

# YT Studio 4K

**A fast, clean Windows desktop app to download and convert video & audio, up to 4K / 8K.**

![Version](https://img.shields.io/badge/version-2.0.0-2ea44f?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-powered-007808?style=for-the-badge&logo=ffmpeg&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-lightgrey?style=for-the-badge)

[Features](#-features) • [How it works](#-how-it-works) • [Install](#-installation) • [Run from source](#-run-from-source) • [Build the installer](#-build-the-installer) • [Tech stack](#-tech-stack)

</div>

---

## ✨ Overview

**YT Studio 4K** keeps you in control. Paste a link, choose **Video** or **Audio**, pick the format and quality you want, and download. No ads, no browser extensions, no hidden defaults.

It ships as a **single self-contained installer**: Python, FFmpeg and a JavaScript engine are all bundled, so there is nothing else to install.

> 📸 **Screenshots:** add images to a `docs/` folder and link them here.
>
> `![Download window](docs/download-window.png)`
> `![Download queue](docs/queue.png)`

---

## 🚀 Features

| | |
|---|---|
| 🎬 **Video downloads** | Choose format and quality up to 4K / 8K where the source offers it |
| 🎧 **Audio downloads** | Extract audio in your preferred format and bitrate |
| 💬 **Subtitles** | Download as standalone `.srt` or embed into the video |
| 📃 **Playlists & batch** | Select individual items or paste many links at once |
| ⇄ **Built-in converter** | Convert local media files without leaving the app |
| ⚡ **GPU encoding** | NVIDIA, Intel and AMD hardware encoders with automatic CPU fallback |
| 🏷️ **Metadata** | Embed metadata and thumbnails, optional loudness normalization |
| 🌐 **Audio language** | Pick an alternate audio track when the video offers several |
| 🔧 **Advanced** | Speed limit, proxy, browser cookies, CPU priority and thread control |
| 🎨 **Themes** | Light, dark and system themes |
| 🌍 **8 languages** | English, Español, Français, Deutsch, 日本語, 中文, हिन्दी, සිංහල |

---

## 🧭 How it works

```text
 1. Paste a link         →  Ctrl+V or the "Paste Link" button
 2. Choose Video / Audio →  a dialog opens with every available option
 3. Pick format & quality→  see FPS, codec and estimated size
 4. Download             →  live progress, speed and ETA in the queue
```

Every download goes through the selection window, so you always decide what you get.

---

## 📦 Installation

1. Download **`YT-Studio-4K-Setup.exe`** from the [Releases](../../releases) page.
2. Run it and follow the wizard.
3. Launch **YT Studio 4K** from the Start menu or desktop shortcut.

> **Note:** the installer is not code-signed, so Windows SmartScreen may show a warning. Click **More info → Run anyway**.

**Troubleshooting:** if setup reports *"Error opening file for writing"*, close YT Studio 4K and any Python windows, pause antivirus for a moment, then click **Retry**.

---

## 🛠 Run from source

Requirements: **Python 3.10+** (3.12 recommended) on Windows.

```bash
git clone https://github.com/<your-username>/yt-studio-4k.git
cd yt-studio-4k

pip install "yt-dlp[default]" customtkinter pillow imageio-ffmpeg

python gui.py
```

For YouTube extraction, yt-dlp also needs a JavaScript runtime. Install [Deno](https://deno.com) and make sure `deno` is on your `PATH`, or place `deno.exe` in a `tools/` folder next to the app.

---

## 🏗 Build the installer

The installer is built with [NSIS](https://nsis.sourceforge.io).

Create a build folder containing `installer.nsi` and:

```text
build/
├── installer.nsi
├── app/        gui.py, core.py, i18n.py, icon.ico
├── runtime/    Python 3.12 (Windows) + site-packages
└── tools/      deno.exe
```

Then compile:

```bash
makensis installer.nsi
```

This produces **`YT-Studio-4K-Setup.exe`**. The installer closes any running copy, removes the old runtime (with retries), and installs per-user, so no administrator rights are required.

---

## 🧱 Tech stack

| Area | Technology |
|---|---|
| Language | Python 3.12 |
| GUI | CustomTkinter / Tkinter |
| Download engine | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| Media processing | [FFmpeg](https://ffmpeg.org) via `imageio-ffmpeg` |
| Imaging | Pillow |
| JavaScript runtime | [Deno](https://deno.com) |
| Concurrency | `threading` + `queue` job manager |
| Packaging | NSIS |

---

## 📁 Project structure

```text
.
├── gui.py          # Main window, dialogs, download queue UI
├── core.py         # Settings, job manager, yt-dlp / FFmpeg integration
├── i18n.py         # Translations (8 languages)
├── icon.ico        # Application icon
├── installer.nsi   # NSIS installer script
└── README.md
```

---

## 🗺 Roadmap

- [ ] Code-signed installer
- [ ] Auto-update check
- [ ] Download scheduler
- [ ] More interface languages

---

## ⚠️ Disclaimer

This tool is intended for **personal use** with content you have the right to download. Respect copyright law and the terms of service of the platforms you use. The authors are not responsible for misuse.

---

## 🙏 Acknowledgements

Built on the shoulders of [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter), [Pillow](https://python-pillow.org) and [NSIS](https://nsis.sourceforge.io).

## 📄 License

Released under the **MIT License**. Add a `LICENSE` file to your repository, or change this section to the license you prefer.

<div align="center">

Made with ❤️ in Sri Lanka 🇱🇰

</div>
