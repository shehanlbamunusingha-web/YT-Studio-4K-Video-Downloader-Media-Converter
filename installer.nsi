Unicode true
!define APPNAME "YT Studio 4K"
!define APPVER "2.0.0"
!define PUBLISHER "YT Studio"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\YTStudio4K"

Name "${APPNAME}"
OutFile "YT-Studio-4K-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
InstallDirRegKey HKCU "Software\YTStudio4K" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${APPNAME} ${APPVER}"

!include "MUI2.nsh"
!define MUI_ICON "app\icon.ico"
!define MUI_UNICON "app\icon.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Welcome to ${APPNAME}"
!define MUI_WELCOMEPAGE_TEXT "This wizard installs ${APPNAME} - a fast 4K/8K video downloader and media converter.$\r$\n$\r$\nEverything it needs (Python, FFmpeg and a JavaScript engine) is included. No internet connection is required to install.$\r$\n$\r$\nClick Next to continue."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_RUN_TEXT "Launch ${APPNAME}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro KillBody
  nsExec::Exec "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command $\"Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -like '$INSTDIR\*' -or $$_.CommandLine -like '*$INSTDIR\*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }$\""
  Pop $0
  Sleep 2000
!macroend

Function KillRunning
  !insertmacro KillBody
FunctionEnd

Function un.KillRunning
  !insertmacro KillBody
FunctionEnd

; Remove the old runtime folder before copying. Retries while Windows/antivirus
; still holds a file open, and lets the user close the offending program.
Function CleanOldRuntime
  StrCpy $1 0
  try:
    RMDir /r "$INSTDIR\runtime"
    IfFileExists "$INSTDIR\runtime\*.*" 0 done
    IntOp $1 $1 + 1
    Call KillRunning
    IntCmp $1 6 ask try ask
  ask:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Some old ${APPNAME} files are still in use.$\r$\n$\r$\nClose ${APPNAME}, any Python window, and pause antivirus scanning for a moment, then click Retry." IDRETRY retry_again
    Abort "Installation cancelled: files in $INSTDIR\runtime are locked."
  retry_again:
    StrCpy $1 0
    Goto try
  done:
FunctionEnd

Function LaunchApp
  SetOutPath "$INSTDIR\app"
  Exec '"$INSTDIR\runtime\pythonw.exe" "$INSTDIR\app\gui.py"'
FunctionEnd

Section "${APPNAME} (required)" SecMain
  SectionIn RO
  DetailPrint "Closing any running copy of ${APPNAME}..."
  Call KillRunning
  DetailPrint "Removing old runtime files..."
  Call CleanOldRuntime
  SetOverwrite on
  SetOutPath "$INSTDIR\runtime"
  File /r "runtime\*.*"
  SetOutPath "$INSTDIR\tools"
  File /r "tools\*.*"
  SetOutPath "$INSTDIR\app"
  File /r "app\*.*"
  SetOutPath "$INSTDIR"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\YTStudio4K" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${APPVER}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\app\icon.ico"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
SectionEnd

Section "Start menu shortcut" SecStart
  SetOutPath "$INSTDIR\app"
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortCut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app\gui.py"' "$INSTDIR\app\icon.ico" 0 SW_SHOWNORMAL "" "4K video downloader and converter"
  CreateShortCut "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk" "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Desktop shortcut" SecDesk
  SetOutPath "$INSTDIR\app"
  CreateShortCut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app\gui.py"' "$INSTDIR\app\icon.ico" 0 SW_SHOWNORMAL "" "4K video downloader and converter"
SectionEnd

Section "Update tool (fixes broken downloads)" SecUpd
  FileOpen $0 "$INSTDIR\Update yt-dlp.bat" w
  FileWrite $0 '@echo off$\r$\necho Updating yt-dlp...$\r$\n"%~dp0runtime\python.exe" -m pip --version >nul 2>&1 || "%~dp0runtime\python.exe" -m ensurepip$\r$\n"%~dp0runtime\python.exe" -m pip install --upgrade "yt-dlp[default]"$\r$\npause$\r$\n'
  FileClose $0
SectionEnd

LangString DESC_Main ${LANG_ENGLISH} "The native application, Python, FFmpeg and JavaScript runtime."
LangString DESC_Start ${LANG_ENGLISH} "Add a Start menu entry."
LangString DESC_Desk ${LANG_ENGLISH} "Add an icon to the Desktop."
LangString DESC_Upd ${LANG_ENGLISH} "Adds an 'Update yt-dlp.bat' helper (needs internet when used)."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} $(DESC_Main)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecStart} $(DESC_Start)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesk} $(DESC_Desk)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecUpd} $(DESC_Upd)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  Call un.KillRunning
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Update yt-dlp.bat"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "Software\YTStudio4K"
SectionEnd
