; NSIS installer for jdupes-gui (Windows).
; Built by build-windows.sh with:
;   makensis -DSTAGE=<staged folder> -DVERSION=<x.y.z> -DOUTFILE=<setup.exe> installer.nsi

!ifndef STAGE
  !error "define STAGE, the staged application folder"
!endif
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!ifndef OUTFILE
  !define OUTFILE "jdupes-gui-setup.exe"
!endif

!define APPNAME "jdupes-gui"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"

Name "${APPNAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\${APPNAME}"
InstallDirRegKey HKLM "${UNINST_KEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "Install"
  SetOutPath "$INSTDIR"
  File /r "${STAGE}\*.*"

  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  ; Start the app with pythonw.exe so no console window opens.
  CreateShortCut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\pythonw.exe" '"$INSTDIR\jdupes-gui.pyw"' "$INSTDIR\python.exe" 0
  CreateShortCut "$SMPROGRAMS\${APPNAME}\Auto-dedupe manager.lnk" "$INSTDIR\pythonw.exe" '"$INSTDIR\jdupes-gui.pyw" autodedupe-manager' "$INSTDIR\python.exe" 0
  CreateShortCut "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk" "$INSTDIR\uninstall.exe"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKLM "${UNINST_KEY}" "Publisher" "jdupes-gui"
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\Auto-dedupe manager.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk"
  ; auto-dedupe's start-at-login entries for the user running the uninstaller
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "autodedupe-watcher"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "autodedupe-tray"
  RMDir "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKLM "${UNINST_KEY}"
SectionEnd
