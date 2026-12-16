YT Studio 4K - source (native desktop app, no browser/web server)

Files
  gui.py          native window (customtkinter)
  core.py         download / convert engine (yt-dlp + FFmpeg)
  i18n.py         translations (8 languages)
  installer.nsi   NSIS script that builds the Windows Setup.exe

Run from source (any PC with Python 3.9+):
  pip install "yt-dlp[default]" imageio-ffmpeg customtkinter pillow
  python gui.py

Settings, history and thumbnails live in %APPDATA%\YouTube Downloader

Building Setup.exe (Windows)
  1. Install NSIS (https://nsis.sourceforge.io) so makensis.exe is available.
  2. Make a build folder with these next to installer.nsi:
       app\      gui.py, core.py, i18n.py, icon.ico
       runtime\  embeddable Python 3 + site-packages (yt-dlp, customtkinter, pillow, imageio-ffmpeg)
       tools\    FFmpeg and the JavaScript engine
  3. Run:  makensis installer.nsi   ->  YT-Studio-4K-Setup.exe

Change log
  - installer.nsi: stronger "close running copy" step, removes the old runtime
    folder with retries before copying, and shows a Retry prompt instead of the
    "Error opening file for writing" crash (ffi-8.dll locked).
  - gui.py / core.py: removed Smart Mode (auto-download). Pasting a link now always
    opens the Download window: choose Video or Audio, format and quality, then Download.
