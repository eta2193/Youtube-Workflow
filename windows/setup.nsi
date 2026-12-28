Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!define PRODUCT "Fieldnotes"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fieldnotes"
Name "Fieldnotes 0.1.0 · Windows preview"
OutFile "${BUILD}/Fieldnotes-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Fieldnotes"
RequestExecutionLevel user
SetCompressor /SOLID zlib
ManifestDPIAware true
VIProductVersion "0.1.0.0"
VIAddVersionKey "ProductName" "Fieldnotes"
VIAddVersionKey "FileDescription" "Fieldnotes video studio installer"
VIAddVersionKey "FileVersion" "0.1.0"
VIAddVersionKey "LegalCopyright" "Fieldnotes contributors"
!define MUI_ICON "${BUILD}/app/Fieldnotes.ico"
!define MUI_UNICON "${BUILD}/app/Fieldnotes.ico"
!define MUI_WELCOMEPAGE_TITLE "Install Fieldnotes"
!define MUI_WELCOMEPAGE_TEXT "Create narrated videos on this PC. This preview includes a private Python runtime and installs for your Windows account.$\r$\n$\r$\nOpen Fieldnotes after installation to set up video tools, narration and the optional local writer. Internet access is needed for these downloads.$\r$\n$\r$\nClose any running Fieldnotes session before updating."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "Fieldnotes needs 64-bit Windows."
    Abort
  ${EndIf}
FunctionEnd

Function Launch
  ExecShell "open" "$DESKTOP\Fieldnotes.lnk"
FunctionEnd

Section "Fieldnotes"
  SetShellVarContext current
  SetOutPath "$INSTDIR\runtime"
  File /r "${BUILD}/runtime/*"
  SetOutPath "$INSTDIR"
  File /r /x "config.toml" /x "visuals.toml" /x "__pycache__" "${BUILD}/app/*"
  SetOverwrite off
  File "${BUILD}/app/config.toml"
  File "${BUILD}/app/visuals.toml"
  SetOverwrite on
  CreateDirectory "$INSTDIR\jobs"
  CreateDirectory "$INSTDIR\sources"
  CreateDirectory "$INSTDIR\library"
  CreateShortcut "$DESKTOP\Fieldnotes.lnk" "$INSTDIR\runtime\python.exe" '-E -s -X utf8 "$INSTDIR\Fieldnotes.py"' "$INSTDIR\Fieldnotes.ico" 0 SW_SHOWMINIMIZED
  CreateShortcut "$SMPROGRAMS\Fieldnotes.lnk" "$INSTDIR\runtime\python.exe" '-E -s -X utf8 "$INSTDIR\Fieldnotes.py"' "$INSTDIR\Fieldnotes.ico" 0 SW_SHOWMINIMIZED
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "Fieldnotes"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "0.1.0"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\Fieldnotes.ico"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\Fieldnotes.lnk"
  Delete "$SMPROGRAMS\Fieldnotes.lnk"
  DeleteRegKey HKCU "${UNKEY}"
  Delete "$INSTDIR\Fieldnotes.py"
  Delete "$INSTDIR\Fieldnotes.ico"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\studio"
  RMDir /r "$INSTDIR\video-tools"
  RMDir /r "$INSTDIR\examples"
  ; Preserve user media, projects, settings and models on removal.
SectionEnd
